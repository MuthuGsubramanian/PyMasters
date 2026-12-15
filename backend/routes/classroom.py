"""
classroom.py — FastAPI APIRouter for the AI classroom experience.

Prefix: /api/classroom
"""

import ast
import hashlib
import hmac
import json
from collections import OrderedDict
from ratelimit import limit_ai_chat, limit_grading, SlidingWindowRateLimiter
import re
import os
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Header, Depends
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from auth import get_current_user_id, optional_user_id

from vaathiyaar.engine import (
    call_vaathiyaar, evaluate_code, get_ollama_client, OLLAMA_MODEL,
    stream as vaathiyaar_stream, VaathiyaarUnavailable, FRIENDLY_UNAVAILABLE,
    complete as vaathiyaar_complete,
)
from vaathiyaar.modelfile import build_system_prompt
from vaathiyaar.profiler import get_student_profile, record_signal, update_mastery
from vaathiyaar.training_data import (
    record_training_pair, set_training_quality, build_training_jsonl, get_training_stats,
)
from modules.trigger_engine import check_triggers
from paths.adapter import adapt_path

router = APIRouter(prefix="/api/classroom", tags=["classroom"])

# Directory where lesson JSON files live (created by Task 5)
LESSONS_DIR = Path(__file__).parent.parent / "lessons"

# Speed multiplier map keyed on skill_level
SPEED_MULTIPLIER = {
    "beginner": 1.5,
    "intermediate": 1.0,
    "advanced": 0.7,
}

# Pre-built diagnostic challenges
DIAGNOSTIC_CHALLENGES = {
    "loops_beginner": {
        "id": "loops_beginner",
        "topic": "loops",
        "difficulty": "beginner",
        "description": "Print numbers 1 to 5 using a for loop.",
        "expected_output": "1\n2\n3\n4\n5",
    },
    "list_comprehension_intermediate": {
        "id": "list_comprehension_intermediate",
        "topic": "list_comprehension",
        "difficulty": "intermediate",
        "description": "Use a list comprehension to create a list of squares for numbers 1-5.",
        "expected_output": "[1, 4, 9, 16, 25]",
    },
    "recursion_advanced": {
        "id": "recursion_advanced",
        "topic": "recursion",
        "difficulty": "advanced",
        "description": "Write a recursive function to compute factorial(5) and print the result.",
        "expected_output": "120",
    },
}


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class ChatRequest(BaseModel):
    user_id: str
    message: str
    lesson_context: Optional[dict] = None
    phase: Optional[str] = None
    language: Optional[str] = "en"
    username: Optional[str] = None
    history: Optional[list] = None
    voice: Optional[bool] = False  # spoken conversation → reply concisely, no markdown/code
    # Client-supplied part-of-day from the learner's LOCAL clock. The server runs
    # in UTC, so it can't reliably infer this; passing it makes the opening
    # greeting match the learner's real time of day. Optional → omitted is a no-op.
    time_of_day: Optional[str] = None


class EvaluateRequest(BaseModel):
    user_id: str
    code: str
    expected_output: Optional[str] = ""
    lesson_id: Optional[str] = None
    topic: Optional[str] = None
    attempt_count: Optional[int] = 0
    challenge_index: Optional[int] = 0   # which of the lesson's practice_challenges is being attempted


class DiagnosticRequest(BaseModel):
    user_id: str
    code: str
    challenge_id: str


class FeedbackRequest(BaseModel):
    pair_id: str
    helpful: bool  # 👍 = True, 👎 = False
    # One-tap reason behind a 👎 (too_long | too_hard | wrong | off_topic | other).
    # Stored as a learning signal so the nightly insights distiller can see WHY
    # a turn failed, not just that it did.
    reason: Optional[str] = None


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _get_db_path() -> str:
    return os.getenv("DB_PATH", os.path.abspath("pymasters.db"))


_translation_inflight = set()
_translation_lock = threading.Lock()


def _warm_translation(db_path: str, lesson_id: str, lang: str, field: str,
                      en_text: str, key) -> None:
    """Background worker: translate + cache one lesson field, then clear the
    in-flight marker. Runs off the request path so lesson loads never block on
    the (slow) translation provider."""
    try:
        from vaathiyaar.translator import translate_and_cache
        translate_and_cache(db_path, lesson_id, lang, field, en_text)
    except Exception:
        pass
    finally:
        with _translation_lock:
            _translation_inflight.discard(key)


def _ondemand_translate(db_path: str, lesson_id: str, lang: str, field: str, en_text: str):
    """Serve a cached translation if present; otherwise return None (caller falls
    back to English) and warm the cache in the BACKGROUND so the next view of
    this (lesson, lang, field) is translated. Lesson loads therefore never wait
    on the LLM. Guarded by LESSON_TRANSLATION_ONDEMAND (default on) so the whole
    feature can be killed via env without a deploy. Never raises."""
    if os.getenv("LESSON_TRANSLATION_ONDEMAND", "1") != "1":
        return None
    try:
        from vaathiyaar.translator import get_cached_translation
        cached = get_cached_translation(db_path, lesson_id, lang, field, en_text)
        if cached is not None:
            return cached
        key = (lesson_id, lang, field)
        with _translation_lock:
            if key not in _translation_inflight:
                _translation_inflight.add(key)
                threading.Thread(
                    target=_warm_translation,
                    args=(db_path, lesson_id, lang, field, en_text, key),
                    daemon=True,
                ).start()
        return None
    except Exception:
        return None


def _require_self(user_id: str, caller: str) -> None:
    """Refuse cross-user access: the acting user is derived from the verified JWT
    (`caller`), never from the client-supplied body `user_id`. Mirrors the guard
    already applied to routes/classroom.py::evaluate and every routes/playground.py
    chat handler. str-normalized compare because legacy `users.id` rows are INTEGER
    while the JWT `sub` is a string. 403 on mismatch (401 for absent/invalid token
    comes from the get_current_user_id dependency)."""
    if str(user_id) != str(caller):
        raise HTTPException(status_code=403, detail="Forbidden")


def _load_lesson_from_dir(lesson_id: str, lessons_dir: str = None) -> dict | None:
    """Load a lesson by ID, searching across all track subdirectories."""
    base = Path(lessons_dir) if lessons_dir else LESSONS_DIR
    # File lookups only for plain ids: a body lesson_id like "../../x" must not open arbitrary files
    # (security fix 2026-11-02). Generated-lesson ids (DB lookup below) are unaffected.
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,120}", str(lesson_id or "")):
        base = None
    # Search track subdirectories
    for track_dir in (sorted(base.iterdir()) if base else []):
        if track_dir.is_dir():
            lesson_file = track_dir / f"{lesson_id}.json"
            if lesson_file.exists():
                with open(lesson_file, "r", encoding="utf-8") as f:
                    return json.load(f)
    # Fallback: check root directory (backward compat)
    root_file = base / f"{lesson_id}.json" if base else None
    if root_file is not None and root_file.exists():
        with open(root_file, "r", encoding="utf-8") as f:
            return json.load(f)

    # Check generated lessons in database
    try:
        conn = sqlite3.connect(_get_db_path())
        row = conn.execute(
            "SELECT lesson_data FROM generated_lessons WHERE id = ?", [lesson_id]
        ).fetchone()
        conn.close()
        if row:
            return json.loads(row[0])
    except Exception:
        pass

    # Check seeded school concept-study lessons
    try:
        from school_provisioning import get_school_lesson
        school_lesson = get_school_lesson(_get_db_path(), lesson_id)
        if school_lesson is not None:
            return school_lesson
    except Exception:
        pass
    return None


# Canonical module sequence per track. Lesson `order` is only unique WITHIN a
# module, so sorting by order alone interleaved modules — live QA (2026-07-02)
# found "Decorators" (advanced, order 1) shown as lesson #1 of Python
# Fundamentals. Tracks not listed fall back to the foundations-first heuristic.
_MODULE_ORDER = {
    "python_fundamentals": [
        "variables_and_types", "control_flow", "data_structures", "functions",
        "oop", "file_io", "error_handling", "testing", "packaging", "advanced",
    ],
    "python_intermediate": [
        "object_oriented_programming", "decorators_and_closures", "iterators_and_generators",
        "resource_management", "data_processing", "text_processing", "standard_library",
        "code_quality", "error_handling", "async_programming", "concurrency",
    ],
    "python_modern": [
        "python314_features", "concurrency_modern", "developer_tools",
    ],
    "python_internals": [
        "memory_model", "execution_model", "object_model",
    ],
    "ai_agents": [
        "foundations", "frameworks", "orchestration", "protocols", "advanced", "from_scratch",
    ],
    "ai_engineering": [
        "llm_patterns", "data_processing", "trending_ai",
    ],
    "trending_ai": [
        "trending_ai",
    ],
    "ai_fundamentals": [
        "ai_foundations", "prompt_engineering", "api_integration", "langchain",
        "rag", "ai_applications", "ai_responsibility", "ai_advanced",
    ],
    "ai_ml_foundations": [
        "numpy", "pandas", "visualization", "sklearn", "prompt_engineering",
    ],
    "deep_learning": [
        "nn_basics", "backpropagation", "pytorch", "cnn", "rnn", "transformers",
    ],
    "deep_learning_complete": [
        "neural_network_foundations", "training_fundamentals", "pytorch_mastery",
        "convolutional_networks", "recurrent_networks", "attention_and_transformers",
        "generative_models", "deployment",
    ],
    "transformers_scratch": [
        "attention", "architecture", "training",
    ],
    "dsa": [
        "complexity_analysis", "linear_structures", "hash_structures",
        "tree_structures", "graph_structures", "sorting_searching",
        "recursion_dp", "algorithm_strategies",
    ],
    "testing_devops": [
        "testing_foundations", "ci_cd", "containers", "packaging",
        "version_control", "observability",
    ],
    "testing_quality": [
        "testing_foundations", "ci_cd", "containers", "packaging",
        "version_control", "observability",
    ],
    "async_concurrency": [
        "foundations", "practice",
    ],
    "debugging_mastery": [
        "foundations", "technique",
    ],
    "error_handling": [
        "foundations", "patterns",
    ],
    "functional_python": [
        "foundations", "tools",
    ],
    "performance_optimization": [
        "foundations", "practice",
    ],
    "regex_mastery": [
        "foundations", "patterns",
    ],
    "vibe_coding": [
        "foundations", "practices", "antipatterns", "mastery",
    ],
    "working_with_data": [
        "foundations", "formats",
    ],
    "fun_automation": [
        "automation_basics", "fun_projects", "automation_intermediate",
    ],
    "machine_learning": [
        "ml_foundations", "data_preparation", "supervised_learning",
        "unsupervised_learning", "evaluation", "neural_networks", "production",
    ],
    "web_development": [
        "web_foundations", "frontend_foundations", "flask_framework",
        "fastapi_framework", "django_framework", "advanced_web", "devops_foundations",
    ],
    # Enterprise cloud curriculum (org/enterprise-gated; see access.ENTERPRISE_TRACKS)
    "azure_enterprise": [
        "foundations", "compute_storage", "networking_security", "data_ai", "enterprise_patterns",
    ],
    "azure_ai_foundry": [
        "foundations", "development", "evaluation_safety", "integration", "production",
    ],
    "aws_enterprise": [
        "foundations", "serverless_containers", "networking_security", "data_ai", "enterprise_patterns",
    ],
    "gcp_vertex_ai": [
        "foundations", "serverless_data", "vertex_ai", "mlops", "enterprise_patterns",
    ],
    "cross_cloud_architecture": [
        "strategy", "architecture", "operations", "security_compliance", "ai_workloads",
    ],
    "frontier_ai_platforms": [
        "landscape", "claude", "openai_chatgpt", "gemini", "enterprise_adoption",
    ],
}

_FIRST_MODULES = ("foundations", "basics")
_LAST_MODULES = ("advanced", "mastery", "production", "deployment", "practice")


def _module_rank(track: str, module: str) -> tuple:
    """Sortable rank for a module inside its track."""
    module = module or ""
    explicit = _MODULE_ORDER.get(track or "")
    if explicit and module in explicit:
        return (0, explicit.index(module), "")
    # Heuristic: foundations-style modules first, advanced-style last,
    # everything else alphabetical in between.
    low = module.lower()
    if any(k in low for k in _FIRST_MODULES):
        return (1, 0, low)
    if any(k in low for k in _LAST_MODULES):
        return (3, 0, low)
    return (2, 0, low)


# Cache of the parsed static lesson catalogue, keyed by directory. The ~437
# lesson JSON files (~8 MB) only change on deploy — a new deploy is a new process,
# so a per-process cache is always fresh. Invalidated within a process if a file
# is added/removed (the directory tree's max mtime changes). This turns the
# classroom-home endpoint from "reparse 8 MB every request" into a dict lookup.
_static_lessons_cache: dict = {}


# Cache the static lessons directory signature for a short TTL in non-prod (or permanently
# in production where lessons are baked into the immutable Docker image) so every catalog
# request does not execute ~560 stat() syscalls against the e2-micro disk.
_sig_cache: dict = {}  # str(base) -> (checked_at_monotonic, sig)


def _lessons_signature(base: Path) -> float:
    """Cheap change-signature: newest mtime across track dirs + their json files.
    Detects added/removed/edited lesson files without reparsing them."""
    import time as _time
    key = str(base)
    is_prod_default = (
        os.getenv("PYMASTERS_ENV", "").strip().lower() == "production"
        and base.resolve() == LESSONS_DIR.resolve()
    )
    cached = _sig_cache.get(key)
    if cached is not None:
        checked_at, sig = cached
        if is_prod_default:
            return sig
        # In tests/dev, keep instant invalidation when a custom dir is passed, or 2s TTL on default dir.
        if base == LESSONS_DIR and (_time.monotonic() - checked_at) < 2.0:
            return sig
    newest = 0.0
    try:
        for track_dir in base.iterdir():
            if track_dir.is_dir() and track_dir.name != "__pycache__":
                newest = max(newest, track_dir.stat().st_mtime)
                for f in track_dir.glob("*.json"):
                    m = f.stat().st_mtime
                    if m > newest:
                        newest = m
    except OSError:
        pass
    _sig_cache[key] = (_time.monotonic(), newest)
    return newest


def _list_static_lessons(base: Path) -> list[dict]:
    """Parsed static (on-disk) lessons, cached per-process and mtime-invalidated."""
    key = str(base)
    sig = _lessons_signature(base)
    cached = _static_lessons_cache.get(key)
    if cached is not None and cached[0] == sig:
        return cached[1]

    lessons = []
    for track_dir in sorted(base.iterdir()):
        if track_dir.is_dir() and track_dir.name != "__pycache__":
            track_lessons = []
            for lesson_file in sorted(track_dir.glob("*.json")):
                if lesson_file.name == "schema.json":
                    continue
                try:
                    with open(lesson_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        track_lessons.append({
                            "id": data.get("id", lesson_file.stem),
                            "title": data.get("title", {}),
                            "description": data.get("description", {}),
                            "xp_reward": data.get("xp_reward"),
                            "topic": data.get("topic"),
                            "track": data.get("track"),
                            "module": data.get("module"),
                            "order": data.get("order", 9999),
                        })
                except Exception as e:
                    print(f"Warning: Failed to load lesson {lesson_file}: {e}")
                    continue
            # Order lessons pedagogically: module sequence first (order is only
            # unique within a module), then curriculum 'order', then id.
            track_lessons.sort(key=lambda L: (
                _module_rank(L.get("track") or track_dir.name, L.get("module") or ""),
                L.get("order", 9999),
                L.get("id") or "",
            ))
            lessons.extend(track_lessons)
    _static_lessons_cache[key] = (sig, lessons)
    return lessons


def _list_all_lessons(lessons_dir: str = None, user_id: str = None) -> list[dict]:
    """List all lessons across all track subdirectories, plus a user's generated
    lessons. The static portion is cached (see _list_static_lessons); we copy it
    so callers/generated-lesson appends never mutate the shared cache."""
    base = Path(lessons_dir) if lessons_dir else LESSONS_DIR
    lessons = list(_list_static_lessons(base))

    # "Fresh lessons" (2026-10-28): the nightly content job (jobs/content_job.py)
    # QA-gates generated lessons and flags the passing ones published_to='platform'.
    # Those are shown to EVERY learner — unconditionally, unlike the per-owner
    # "generated" block below — as track "fresh", regardless of who owns the row.
    try:
        conn = sqlite3.connect(_get_db_path())
        conn.row_factory = sqlite3.Row
        fresh_rows = conn.execute(
            "SELECT lesson_data FROM generated_lessons WHERE published_to = 'platform'"
        ).fetchall()
        conn.close()
        seen_ids = {l.get("id") for l in lessons}
        for row in fresh_rows:
            data = json.loads(row["lesson_data"])
            if data.get("id") in seen_ids:
                continue
            seen_ids.add(data.get("id"))
            lessons.append({
                "id": data.get("id"),
                "title": data.get("title", {}),
                "description": data.get("description", {}),
                "xp_reward": data.get("xp_reward", 50),
                "topic": data.get("topic"),
                "track": "fresh",
                "module": data.get("module"),
                "order": 0,
                "generated": True,
            })
    except Exception:
        pass

    # Generated lessons from database
    if user_id:
        try:
            conn = sqlite3.connect(_get_db_path())
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT lesson_data FROM generated_lessons WHERE user_id = ?", [user_id]
            ).fetchall()
            conn.close()
            for row in rows:
                data = json.loads(row["lesson_data"])
                lessons.append({
                    "id": data.get("id"),
                    "title": data.get("title", {}),
                    "description": data.get("description", {}),
                    "xp_reward": data.get("xp_reward", 50),
                    "topic": data.get("topic"),
                    "track": "generated",
                    "module": data.get("module"),
                    "order": 0,
                    "generated": True,
                })
        except Exception:
            pass

        # Org-assigned curriculum: lessons an org/school admin generated and
        # PUBLISHED to this member's cohort (whole-org or their group). Surfaced
        # as track="assigned" so the classroom can badge them. Deduped against
        # ids already present (the creating admin also owns them as "generated").
        try:
            from routes.org_curriculum import published_lessons_for_user
            seen_ids = {l.get("id") for l in lessons}
            for lesson_data, set_title in published_lessons_for_user(_get_db_path(), user_id):
                data = json.loads(lesson_data)
                if data.get("id") in seen_ids:
                    continue
                seen_ids.add(data.get("id"))
                lessons.append({
                    "id": data.get("id"),
                    "title": data.get("title", {}),
                    "description": data.get("description", {}),
                    "xp_reward": data.get("xp_reward", 50),
                    "topic": data.get("topic"),
                    "track": "assigned",
                    "module": data.get("module"),
                    "order": 0,
                    "generated": True,
                    "assigned": True,
                    "assigned_set": set_title,
                })
        except Exception:
            pass

        # Curriculum Studio cohort delta assignments (versioned enterprise curricula)
        try:
            from routes.curriculum_studio import studio_assigned_lesson_ids_for_user
            assigned_map = dict(studio_assigned_lesson_ids_for_user(_get_db_path(), user_id))
            if assigned_map:
                seen_ids = {l.get("id") for l in lessons}
                for l in lessons:
                    if l.get("id") in assigned_map:
                        l["assigned"] = True
                        l["assigned_set"] = assigned_map[l["id"]]
                missing_ids = [lid for lid in assigned_map if lid and lid not in seen_ids and not lid.startswith("pending:")]
                if missing_ids:
                    conn = sqlite3.connect(_get_db_path())
                    conn.row_factory = sqlite3.Row
                    try:
                        ph = ",".join("?" * len(missing_ids))
                        for grow in conn.execute(
                            f"SELECT lesson_data FROM generated_lessons WHERE id IN ({ph})",
                            missing_ids,
                        ).fetchall():
                            gdata = json.loads(grow["lesson_data"])
                            gid = gdata.get("id")
                            if gid and gid not in seen_ids:
                                seen_ids.add(gid)
                                lessons.append({
                                    "id": gid,
                                    "title": gdata.get("title", {}),
                                    "description": gdata.get("description", {}),
                                    "xp_reward": gdata.get("xp_reward", 50),
                                    "topic": gdata.get("topic"),
                                    "track": "assigned",
                                    "module": gdata.get("module"),
                                    "order": 0,
                                    "generated": True,
                                    "assigned": True,
                                    "assigned_set": assigned_map[gid],
                                })
                    finally:
                        conn.close()
        except Exception:
            pass

    return lessons


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

def _ai_unavailable_payload(friendly: str = FRIENDLY_UNAVAILABLE) -> dict:
    """A Vaathiyaar-shaped response carrying a calm, learner-facing message so the
    UI degrades gracefully when every AI provider is down (e.g. Ollama weekly cap)."""
    return {
        "message": friendly,
        "phase": "chat",
        "animation": None,
        "practice_challenge": None,
        "profile_update": {
            "topic_practiced": None,
            "struggle_detected": False,
            "mastery_delta": None,
            "emotion_signal": "neutral",
        },
        "ai_unavailable": True,
    }


@router.post("/chat")
def chat(request: ChatRequest, caller: str = Depends(get_current_user_id)):
    """
    Send a message to Vaathiyaar within a lesson context.
    Auto-records profile_update signal if the AI response includes one.
    """
    # IDOR / paywall-bypass guard (2026-07-03, same class as evaluate above and
    # every playground.py chat handler): this endpoint checks the paywall
    # (assert_learning_access) AND writes learning signals / training pairs for
    # the body-supplied user_id. Unauthenticated, an attacker could forge an
    # entitled user's id to (a) get free Vaathiyaar AI chat by bypassing their
    # own paywall and (b) pollute the victim's mastery signals / training data.
    # Derive the acting user from the verified JWT and refuse cross-user calls.
    # The real client (Classroom.jsx handleChat via /chat/stream, VoiceTutor.jsx
    # via classroomChat) always sends the session user's own id with a Bearer
    # token, so legitimate traffic is unaffected.
    _require_self(request.user_id, caller)
    limit_ai_chat(caller)
    db_path = _get_db_path()
    from access import assert_learning_access
    assert_learning_access(db_path, request.user_id)  # 402 when trial lapsed
    profile = get_student_profile(db_path, request.user_id)
    if request.username and profile is not None:
        profile["username"] = request.username

    lesson_context = request.lesson_context or {}
    if request.phase:
        lesson_context["phase"] = request.phase
    if request.language:
        lesson_context["language"] = request.language

    history_context = ""
    if request.history:
        recent = request.history[-5:]
        history_context = "\n".join(
            f"{'Student' if m.get('role') == 'user' else 'Vaathiyaar'}: {m.get('content', '')}"
            for m in recent
        ) + "\n\n"

    # Voice mode: spoken answers must be short and natural (no markdown/code/lists).
    voice_directive = ""
    if request.voice:
        lesson_context["voice"] = True
        voice_directive = (
            "[Voice conversation: reply in a warm, spoken, conversational tone — "
            "2 to 4 short sentences. No markdown, no code blocks, no bullet lists. "
            "If code is essential, describe it in words and offer to show it on screen.]\n\n"
        )

    try:
        response = call_vaathiyaar(
            user_message=voice_directive + history_context + request.message,
            student_profile=profile,
            lesson_context=lesson_context,
        )
    except VaathiyaarUnavailable as exc:
        print(f"[classroom.chat] AI unavailable: {str(exc.detail)[:200]}")
        return _ai_unavailable_payload(exc.friendly)
    except Exception as exc:
        # Never leak a raw vendor error to a learner — degrade gracefully.
        print(f"[classroom.chat] unexpected AI error: {str(exc)[:200]}")
        return _ai_unavailable_payload()

    # Record interaction for future fine-tuning; expose pair_id so the client
    # can attach a 👍/👎 quality signal to this exact response.
    try:
        pair_id = record_training_pair(
            db_path=db_path,
            user_message=request.message,
            vaathiyaar_response=response,
            student_profile=profile,
            lesson_context=lesson_context,
        )
        response["_pair_id"] = pair_id
    except Exception:
        pass  # Best-effort; don't fail the request

    # Auto-record profile_update signal if present and non-trivial
    profile_update = response.get("profile_update")
    if profile_update and profile_update.get("topic_practiced"):
        topic_practiced = profile_update["topic_practiced"]
        try:
            record_signal(
                db_path,
                user_id=request.user_id,
                signal_type="profile_update",
                topic=topic_practiced,
                value=profile_update,
            )
        except Exception:
            pass  # Best-effort; don't fail the request

        # Interest detection: repeated chat engagement on the same topic can
        # trigger AI-inferred module generation (modules/trigger_engine.py),
        # mirroring the code_evaluation trigger check in /evaluate below.
        try:
            record_signal(
                db_path,
                user_id=request.user_id,
                signal_type="chat_question",
                topic=topic_practiced,
                value={"message": request.message},
            )
            check_triggers(
                user_id=request.user_id,
                signal_type="chat_question",
                topic=topic_practiced,
                value={"message": request.message},
            )
        except Exception:
            pass  # Trigger check should never block the chat response

    return response


@router.post("/chat/stream")
def chat_stream(request: ChatRequest, caller: str = Depends(get_current_user_id)):
    """Stream Vaathiyaar's response token by token using SSE."""
    # Same IDOR / paywall-bypass guard as /chat (this is the primary UI chat
    # path). Fail closed before the paywall check or any per-user write.
    _require_self(request.user_id, caller)
    limit_ai_chat(caller)
    db_path = _get_db_path()
    from access import assert_learning_access
    assert_learning_access(db_path, request.user_id)  # 402 when trial lapsed
    profile = get_student_profile(db_path, request.user_id)
    if request.username and profile is not None:
        profile["username"] = request.username

    lesson_context = request.lesson_context or {}
    if request.phase:
        lesson_context["phase"] = request.phase
    if request.language:
        lesson_context["language"] = request.language

    system_prompt = build_system_prompt(profile, lesson_context, time_of_day=request.time_of_day)

    def generate():
        full_response = ""
        try:
            msgs = [
                {"role": "system", "content": system_prompt},
                *([{"role": m.get("role", "user"), "content": m.get("content", "")} for m in (request.history or [])[-5:]]),
                {"role": "user", "content": request.message},
            ]
            opts = {"temperature": 0.7, "num_predict": 1500}
            # Route through the provider fallback chain; raises VaathiyaarUnavailable
            # if every provider is down so we can emit a calm `done` (never `error`).
            for token in vaathiyaar_stream(msgs, opts):
                if token:
                    full_response += token
                    yield f"data: {json.dumps({'token': token})}\n\n"

            # Parse the full response — extract just the message field
            # Vaathiyaar returns JSON with message, phase, animation, etc.
            clean_message = full_response
            parsed_response = None
            try:
                # Strip markdown code fences if present
                cleaned = full_response.strip()
                if cleaned.startswith("```json"):
                    cleaned = cleaned[7:]
                elif cleaned.startswith("```"):
                    cleaned = cleaned[3:]
                if cleaned.endswith("```"):
                    cleaned = cleaned[:-3]
                cleaned = cleaned.strip()

                parsed_response = json.loads(cleaned)
                if isinstance(parsed_response, dict) and "message" in parsed_response:
                    clean_message = parsed_response["message"]
            except (json.JSONDecodeError, KeyError):
                # If not valid JSON, use the raw text as the message
                clean_message = full_response

            # Envelope-leak guard (same class as the playground.py fix,
            # 2026-07-02): when the response is NOT a single clean JSON
            # envelope (parse above failed), the model may have emitted
            # prose followed by a re-emitted/truncated {"message": ...}
            # envelope — previously that raw JSON leaked into the chat
            # bubble and history. Reuse the shared extractor from
            # playground.py; it returns shape-1/2 inputs unchanged, so
            # every previously-working path is identical. Guarded so any
            # import/runtime failure falls back to today's behavior.
            if parsed_response is None:
                try:
                    from routes.playground import _extract_clean_message
                    clean_message = _extract_clean_message(full_response)
                except Exception:
                    pass

            # Record training data (best effort) BEFORE the done event so the
            # client gets a pair_id to attach 👍/👎 feedback to this response.
            pair_id = None
            try:
                pair_id = record_training_pair(
                    db_path=db_path,
                    user_message=request.message,
                    vaathiyaar_response=parsed_response or {"message": full_response},
                    student_profile=profile,
                    lesson_context=lesson_context,
                )
            except Exception:
                pass

            # Same signal recording as /chat (previously missing here entirely,
            # even though this is the primary UI chat path — see /chat above
            # for why both profile_update and chat_question are recorded).
            profile_update = (parsed_response or {}).get("profile_update")
            if profile_update and profile_update.get("topic_practiced"):
                topic_practiced = profile_update["topic_practiced"]
                try:
                    record_signal(
                        db_path,
                        user_id=request.user_id,
                        signal_type="profile_update",
                        topic=topic_practiced,
                        value=profile_update,
                    )
                except Exception:
                    pass
                try:
                    record_signal(
                        db_path,
                        user_id=request.user_id,
                        signal_type="chat_question",
                        topic=topic_practiced,
                        value={"message": request.message},
                    )
                    check_triggers(
                        user_id=request.user_id,
                        signal_type="chat_question",
                        topic=topic_practiced,
                        value={"message": request.message},
                    )
                except Exception:
                    pass

            yield f"data: {json.dumps({'done': True, 'message': clean_message, 'phase': parsed_response.get('phase') if parsed_response else 'chat', 'full_response': full_response, 'pair_id': pair_id})}\n\n"
        except VaathiyaarUnavailable as exc:
            print(f"[classroom.chat_stream] AI unavailable: {str(exc.detail)[:200]}")
            yield f"data: {json.dumps({'done': True, 'message': exc.friendly, 'phase': 'chat', 'ai_unavailable': True})}\n\n"
        except Exception as exc:
            # Degrade gracefully — emit a calm `done`, never a raw `error` to a learner.
            print(f"[classroom.chat_stream] unexpected AI error: {str(exc)[:200]}")
            yield f"data: {json.dumps({'done': True, 'message': FRIENDLY_UNAVAILABLE, 'phase': 'chat', 'ai_unavailable': True})}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


@router.get("/lessons")
def list_lessons(response: Response, user_id: str = None, lang: str = None, authorization: str = Header(None)):
    """
    List all available lessons, personalized to the user's onboarding profile.

    NB: a plain `def` (not async) so FastAPI runs it in the threadpool — it does
    blocking file/DB IO (lesson catalogue + profile lookups), which on a single
    Cloud Run instance would otherwise stall the event loop for every concurrent
    request. The catalogue itself is cached (see _list_static_lessons).

    Routing logic based on motivation & goal:
    - hobby / automation / games  → fun_automation track first, then python_fundamentals
    - ai_ml / data_science        → ai_ml_foundations + deep_learning tracks prioritized
    - career_switch / work        → python_fundamentals first (solid foundation)
    - student                     → python_fundamentals first, all tracks visible

    Skill level further refines visibility:
    - beginner    → only beginner-friendly tracks shown as recommended
    - intermediate → most tracks visible
    - advanced    → everything visible
    """
    if not LESSONS_DIR.exists():
        return {"lessons": []}

    try:
        # Resolve JWT-verified identity FIRST so school/org students authenticating via
        # Bearer token always receive their cohort-published AI lessons (org_lesson_sets)
        # and Curriculum Studio delta modules even when ?user_id= is omitted.
        from auth import optional_user_id
        from access import ENTERPRISE_TRACKS, has_enterprise_access
        verified_user_id = optional_user_id(authorization)
        effective_user_id = verified_user_id or user_id

        lessons = _list_all_lessons(user_id=effective_user_id)

        # Enterprise-only tracks (Azure/AWS/GCP/Foundry/cross-cloud) are hidden
        # from individual accounts — org members, org accounts, enterprise-plan
        # users and super admins see them. Fails closed for anonymous callers.
        if not has_enterprise_access(_get_db_path(), verified_user_id):
            lessons = [l for l in lessons if l.get("track") not in ENTERPRISE_TRACKS]

        # Multi-tenant school cohort scoping: add school concept lessons, tag
        # pedagogy_mode / subject / term metadata, and optionally hide unrelated
        # public tracks when the school admin enabled strict syllabus focus.
        school_scope = None
        try:
            from school_provisioning import get_school_lesson, get_user_school_scope
            school_scope = get_user_school_scope(_get_db_path(), verified_user_id)
            if school_scope:
                existing_ids = {l.get("id") for l in lessons}
                meta_map = school_scope.get("lesson_meta", {})
                for lid in school_scope.get("lesson_ids", []):
                    if lid not in existing_ids:
                        s_les = get_school_lesson(_get_db_path(), lid)
                        if s_les:
                            lessons.append({
                                "id": s_les.get("id"),
                                "title": s_les.get("title", {}),
                                "description": s_les.get("description", {}),
                                "xp_reward": s_les.get("xp_reward", 50),
                                "topic": s_les.get("topic"),
                                "track": s_les.get("track") or f"school_{s_les.get('subject_code', 'study')}",
                                "module": s_les.get("module"),
                                "order": s_les.get("order", 1),
                                "pedagogy_mode": s_les.get("pedagogy_mode", "concept_study"),
                                "school_seeded": True,
                            })
                            existing_ids.add(lid)
                allowed_ids = set(school_scope.get("lesson_ids", []))
                enriched = []
                for l in lessons:
                    lid = l.get("id")
                    meta = meta_map.get(lid)
                    if school_scope.get("hide_public_tracks") and lid not in allowed_ids and not l.get("assigned"):
                        continue
                    if meta:
                        enriched.append({**l, **meta})
                    else:
                        enriched.append({**l, "pedagogy_mode": l.get("pedagogy_mode") or "coding_ide"})
                lessons = enriched
        except Exception:
            school_scope = None

        # ?lang= (2026-11-02): keep only that language + English in title/description. The catalogue
        # is the biggest response on a slow India -> us-central1 path (-33% gzip for English).
        # Copies, never mutating the cached lesson dicts.
        if lang and re.fullmatch(r"[a-z]{2}(-[A-Za-z]{2,4})?", lang):
            keep = {lang, "en"}
            lessons = [{**l, **{k: {c: t for c, t in l[k].items() if c in keep} or l[k]
                                for k in ("title", "description") if isinstance(l.get(k), dict)}}
                       for l in lessons]

        # Cache anonymous public catalog responses at browser & Cloudflare edge (5m)
        # to save e2-micro CPU and keep outbound traffic inside GCP's 1 GB/month free tier.
        if not effective_user_id and not authorization:
            response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=600"
            response.headers["Vary"] = "Authorization"

        if effective_user_id:
            try:
                conn = sqlite3.connect(_get_db_path())
                conn.row_factory = sqlite3.Row
                profile = conn.execute(
                    "SELECT skill_level, goal, motivation, user_type FROM user_profiles WHERE user_id = ?",
                    [effective_user_id],
                ).fetchone()
                conn.close()

                if profile:
                    skill_level = profile["skill_level"] or "beginner"
                    goal = profile["goal"] or ""
                    motivation = profile["motivation"] or ""
                    user_type = (profile["user_type"] or "").strip()

                    # Parse comma-separated multi-select values
                    goals = set(g.strip() for g in goal.split(",") if g.strip())
                    motivations = set(m.strip() for m in motivation.split(",") if m.strip())

                    # ── Determine primary track order based on user_type + motivation + goal ──

                    is_school = user_type == "high_school_student" or "school_academics" in goals
                    is_college_dsa = user_type == "college_student" or "dsa_interviews" in goals
                    is_pro_eng = user_type in ("junior_developer", "senior_developer") or "devops_cloud" in goals

                    # Check if user is hobby/fun/automation oriented
                    is_hobby = bool(
                        motivations & {"hobby"}
                        or goals & {"automation", "games"}
                    )
                    # Check if user is AI/ML/Data Science oriented
                    is_ai_ml = bool(
                        motivations & {"ai_ml", "data_science", "data"}
                        or goals & {"ai_ml", "data_science", "data"}
                    )
                    # Check if user is career/work oriented
                    is_career = bool(
                        motivations & {"career_switch", "work"}
                        or goals & {"web"}
                    )

                    # Build prioritized track list based on profile
                    if is_school:
                        primary_tracks = ["python_fundamentals", "fun_automation", "python_intermediate", "working_with_data", "vibe_coding"]
                        secondary_tracks = ["trending_ai", "ai_ml_foundations", "ai_fundamentals", "web_development", "dsa", "python_modern",
                                            "error_handling", "debugging_mastery", "machine_learning", "deep_learning", "ai_engineering"]
                    elif is_hobby:
                        # Fun/automation users see fun_automation first, then fundamentals + trending_ai
                        primary_tracks = ["fun_automation", "python_fundamentals", "vibe_coding", "python_modern", "trending_ai"]
                        secondary_tracks = ["python_intermediate", "ai_ml_foundations", "deep_learning",
                                            "web_development", "dsa", "ai_fundamentals",
                                            "machine_learning", "deep_learning_complete", "testing_devops",
                                            "ai_agents", "ai_engineering"]
                    elif is_ai_ml:
                        # AI/ML/data users see fundamentals → AI Agents → AI Engineering → Trending AI → Deep Learning
                        primary_tracks = ["python_fundamentals", "vibe_coding", "ai_agents", "ai_engineering", "trending_ai",
                                          "ai_ml_foundations", "ai_fundamentals",
                                          "machine_learning", "deep_learning", "deep_learning_complete"]
                        secondary_tracks = ["python_intermediate", "python_modern", "fun_automation",
                                            "web_development", "dsa", "testing_devops"]
                    elif is_college_dsa:
                        primary_tracks = ["python_fundamentals", "dsa", "python_intermediate", "web_development", "vibe_coding", "ai_ml_foundations"]
                        secondary_tracks = ["trending_ai", "python_modern", "testing_devops", "ai_agents", "ai_engineering", "machine_learning", "deep_learning"]
                    elif is_pro_eng:
                        primary_tracks = ["python_modern", "vibe_coding", "async_concurrency", "testing_devops", "ai_engineering", "trending_ai", "ai_agents", "python_internals"]
                        secondary_tracks = ["performance_optimization", "debugging_mastery", "functional_python", "web_development", "dsa", "transformers_scratch"]
                    elif is_career:
                        # Career-focused: solid fundamentals first, then modern Python + AI
                        primary_tracks = ["python_fundamentals", "python_intermediate",
                                          "vibe_coding", "python_modern", "web_development"]
                        secondary_tracks = ["trending_ai", "ai_agents", "ai_engineering", "fun_automation",
                                            "ai_ml_foundations", "deep_learning",
                                            "dsa", "ai_fundamentals", "machine_learning",
                                            "deep_learning_complete", "testing_devops"]
                    else:
                        # Student / unknown: balanced view — fundamentals first, new tracks visible
                        primary_tracks = ["python_fundamentals", "vibe_coding", "python_intermediate",
                                          "python_modern", "fun_automation"]
                        secondary_tracks = ["trending_ai", "ai_agents", "ai_engineering", "ai_ml_foundations",
                                            "deep_learning", "web_development",
                                            "dsa", "ai_fundamentals", "machine_learning",
                                            "deep_learning_complete", "testing_devops"]

                    # ── Apply skill level visibility filter ──

                    skill_visible = {
                        "beginner": {"python_fundamentals", "fun_automation", "vibe_coding", "trending_ai"},
                        "intermediate": {"python_fundamentals", "fun_automation", "python_intermediate",
                                         "ai_ml_foundations", "ai_engineering", "trending_ai", "web_development", "dsa", "testing_devops",
                                         "python_modern", "vibe_coding", "python_internals", "async_concurrency",
                                         "performance_optimization", "debugging_mastery", "regex_mastery", "error_handling", "functional_python", "working_with_data"},
                        "advanced": {"python_fundamentals", "fun_automation", "python_intermediate",
                                     "ai_ml_foundations", "deep_learning", "web_development", "dsa",
                                     "ai_fundamentals", "machine_learning", "deep_learning_complete",
                                     "testing_devops", "ai_agents", "python_modern", "ai_engineering", "trending_ai",
                                     "vibe_coding", "python_internals", "transformers_scratch", "async_concurrency",
                                     "performance_optimization", "debugging_mastery", "regex_mastery", "error_handling", "functional_python", "working_with_data"},
                    }
                    visible_tracks = set(skill_visible.get(skill_level, {"python_fundamentals", "fun_automation", "trending_ai"}))

                    # Always add primary tracks to visible (so hobby beginners see fun_automation)
                    for t in primary_tracks:
                        visible_tracks.add(t)

                    # ── Mark recommended / locked ──
                    # Note: lessons in backend/lessons/trending_ai/ carry module == 'trending_ai'
                    # and track == 'ai_engineering' (or 'trending_ai'), so check both!
                    for lesson in lessons:
                        track = lesson.get("track", "")
                        module = lesson.get("module", "")
                        if (
                            track in visible_tracks
                            or (module == "trending_ai" and "trending_ai" in visible_tracks)
                            or track in ("generated", "assigned")
                            or lesson.get("assigned")
                            or lesson.get("school_seeded")
                            or bool(school_scope)
                        ):
                            lesson["recommended"] = True
                        else:
                            lesson["recommended"] = False

                    # Guarantee at least 3 recommended lessons
                    MIN_RECOMMENDED = 3
                    recommended_count = sum(1 for l in lessons if l.get("recommended"))
                    if recommended_count < MIN_RECOMMENDED:
                        all_tracks_fallback = primary_tracks + secondary_tracks
                        for fallback_track in all_tracks_fallback:
                            if recommended_count >= MIN_RECOMMENDED:
                                break
                            for lesson in lessons:
                                if recommended_count >= MIN_RECOMMENDED:
                                    break
                                if lesson.get("track") == fallback_track and not lesson.get("recommended"):
                                    lesson["recommended"] = True
                                    recommended_count += 1

                    # ── Sort: recommended first, primary tracks first, module order, then lesson order ──

                    all_ordered_tracks = primary_tracks + secondary_tracks + ["generated"]
                    track_priority = {t: i for i, t in enumerate(all_ordered_tracks)}

                    def _effective_track_rank(item: dict) -> int:
                        trk = item.get("track", "")
                        mod = item.get("module", "")
                        ranks = []
                        if trk in track_priority:
                            ranks.append(track_priority[trk])
                        if mod == "trending_ai" and "trending_ai" in track_priority:
                            ranks.append(track_priority["trending_ai"])
                        return min(ranks) if ranks else 99

                    lessons.sort(key=lambda l: (
                        0 if l.get("recommended") else 1,
                        _effective_track_rank(l),
                        _module_rank(l.get("track") or "", l.get("module") or ""),
                        l.get("order", 0),
                    ))

                    # ── Add profile_hint for frontend personalization ──
                    profile_hint = "general"
                    if is_school:
                        profile_hint = "school"
                    elif is_hobby:
                        profile_hint = "hobby"
                    elif is_ai_ml:
                        profile_hint = "ai_ml"
                    elif is_college_dsa:
                        profile_hint = "college"
                    elif is_pro_eng:
                        profile_hint = "pro"
                    elif is_career:
                        profile_hint = "career"

                    # ── Fetch active learning path info ──
                    path_info = {}
                    try:
                        path_conn = sqlite3.connect(_get_db_path())
                        path_conn.row_factory = sqlite3.Row
                        active_path_row = path_conn.execute(
                            """SELECT ulp.path_id, ulp.current_position, ulp.adapted_sequence,
                                      lp.lesson_sequence, lp.name as path_name
                               FROM user_learning_paths ulp
                               JOIN learning_paths lp ON ulp.path_id = lp.id
                               WHERE ulp.user_id = ? AND ulp.status = 'active'
                               ORDER BY ulp.last_activity DESC LIMIT 1""",
                            [effective_user_id],
                        ).fetchone()
                        if active_path_row:
                            seq = json.loads(active_path_row["adapted_sequence"]) if active_path_row["adapted_sequence"] else json.loads(active_path_row["lesson_sequence"])
                            pos = active_path_row["current_position"] or 0
                            next_lesson = seq[pos] if pos < len(seq) else None
                            # Count completed lessons in path
                            if seq:
                                placeholders = ",".join("?" * len(seq))
                                done_count = path_conn.execute(
                                    f"SELECT COUNT(*) as cnt FROM lesson_completions WHERE user_id = ? AND lesson_id IN ({placeholders})",
                                    [effective_user_id] + seq,
                                ).fetchone()["cnt"]
                            else:
                                done_count = 0
                            path_info = {
                                "active_path": active_path_row["path_id"],
                                "active_path_name": active_path_row["path_name"],
                                "next_in_path": next_lesson,
                                "path_progress": {
                                    "current_position": pos,
                                    "total": len(seq),
                                    "completed": done_count,
                                    "pct": round(done_count / len(seq) * 100, 1) if seq else 0,
                                },
                            }
                        path_conn.close()
                    except Exception:
                        pass

                    return {
                        "lessons": lessons,
                        "profile_hint": profile_hint,
                        "primary_tracks": primary_tracks,
                        **({"school_scope": school_scope} if school_scope else {}),
                        **path_info,
                    }
            except Exception as e:
                print(f"Profile lookup failed: {e}")

        return {"lessons": lessons, **({"school_scope": school_scope} if school_scope else {})}
    except Exception:
        return {"lessons": []}


@router.get("/catalog-stats")
def catalog_stats():
    """Public lesson/track totals for the landing page, counted exactly as an anonymous visitor's catalogue
    (enterprise-only tracks excluded), so the marketing numbers can't drift from what a learner gets.
    The underlying catalogue is cached; this only counts it."""
    lessons = list_lessons(user_id=None, lang="en", authorization=None).get("lessons", [])
    return {"lessons": len(lessons), "tracks": len({l.get("track") for l in lessons if l.get("track")})}


_UTH_CACHE_MAX = 512
_UTH_CACHE_BYTES = 32 * 1024 * 1024                       # total JSON bytes kept; one trace can be ~1.5 MB
# (lesson_id, sha256(code)) -> serialized JSON bytes; LRU bounded by count AND bytes (a 1 GB VM). Bytes, not dicts:
# a dict costs several times its JSON size, and a hit then needs no re-encoding.
_uth_cache: "OrderedDict[tuple, bytes]" = OrderedDict()
_uth_cache_bytes = 0
_uth_lock = threading.Lock()
_uth_inflight: dict = {}                                  # key -> [lock, waiters]; single-flight per cache key
_uth_limiter = SlidingWindowRateLimiter(max_calls=30, window_seconds=60)   # cache MISSES only, per user
# errors that are a property of the code itself (cacheable); anything else (RunError, timeouts, busy) is transient
_UTH_DETERMINISTIC_ERRORS = {"SyntaxError", "NameError", "StepLimit", "ImportError", "ModuleNotFoundError",
                             "TooLong", "IndentationError"}


def _uth_get(key):
    with _uth_lock:
        hit = _uth_cache.get(key)
        if hit is not None:
            _uth_cache.move_to_end(key)
        return hit


def _uth_put(key, body: bytes):
    global _uth_cache_bytes
    if len(body) > _UTH_CACHE_BYTES:
        return                                   # too big to keep; served once, re-traced next time
    with _uth_lock:
        old = _uth_cache.pop(key, None)
        if old is not None:
            _uth_cache_bytes -= len(old)
        _uth_cache[key] = body
        _uth_cache_bytes += len(body)
        while len(_uth_cache) > _UTH_CACHE_MAX or _uth_cache_bytes > _UTH_CACHE_BYTES:
            _, evicted = _uth_cache.popitem(last=False)
            _uth_cache_bytes -= len(evicted)


def _uth_response(body: bytes) -> Response:
    return Response(content=body, media_type="application/json")


@router.get("/lesson/{lesson_id}/under-the-hood")
def lesson_under_the_hood(lesson_id: str, caller: str = Depends(get_current_user_id)):
    """Heap trace (names, objects, frames, events per step) of the lesson's example code, for the
    "Under the hood" view. Same auth + learning-access gates as /lesson/{id}; 404 without example code.
    Cache hits are free; a miss runs one sandboxed trace (single-flight per key) and counts against a per-user limit."""
    from access import assert_learning_access, ENTERPRISE_TRACKS, has_enterprise_access
    from vaathiyaar.lesson_code import example_code
    from vaathiyaar.tracer import trace_code
    assert_learning_access(_get_db_path(), caller)
    lesson = _load_lesson_from_dir(lesson_id)
    if lesson is None:
        raise HTTPException(status_code=404, detail=f"Lesson '{lesson_id}' not found.")
    if lesson.get("track") in ENTERPRISE_TRACKS and not has_enterprise_access(_get_db_path(), caller):
        raise HTTPException(
            status_code=403,
            detail="This lesson is part of the enterprise curriculum, available on organization plans.",
        )
    code = example_code(lesson)
    if not code:
        raise HTTPException(status_code=404, detail="This lesson has no example code to look inside.")
    key = (lesson_id, hashlib.sha256(code.encode("utf-8")).hexdigest())
    hit = _uth_get(key)
    if hit is not None:
        return _uth_response(hit)
    with _uth_lock:
        entry = _uth_inflight.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1
    try:
        with entry[0]:
            hit = _uth_get(key)          # another request may have filled it while we waited
            if hit is not None:
                return _uth_response(hit)
            if not _uth_limiter.allow(caller):
                wait = _uth_limiter.retry_after(caller)
                raise HTTPException(status_code=429, detail=f"Rate limit reached. Try again in {wait}s.")
            result = {**trace_code(code, mode="heap"), "code": code}
            body = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            err_type = (result.get("error") or {}).get("type")
            if err_type is None or err_type in _UTH_DETERMINISTIC_ERRORS:
                _uth_put(key, body)
            return _uth_response(body)
    finally:
        with _uth_lock:
            entry[1] -= 1
            if entry[1] == 0:
                _uth_inflight.pop(key, None)


@router.get("/lesson/{lesson_id}")
def get_lesson(
    lesson_id: str,
    response: Response,
    user_id: Optional[str] = Query(default=None),
    authorization: str = Header(None),
):
    """
    Load a lesson by ID.
    If user_id is provided, adapt the lesson to the student's profile:
    - swap story_variants to preferred language
    - set active_title
    - set speed_multiplier based on skill level
    - check adaptation_points against mastery
    """
    lesson = _load_lesson_from_dir(lesson_id)
    if lesson is None:
        raise HTTPException(status_code=404, detail=f"Lesson '{lesson_id}' not found.")

    # Enterprise-only tracks: same gate as the catalog listing. 403 (not 404)
    # so org admins debugging a member's access see an explicit signal.
    #
    # IDOR guard (2026-07-08): key the gate off the JWT-verified identity, not the
    # client-supplied user_id query param — trusting the param let an anonymous
    # caller pass ?user_id=<org user's id> and open any paid enterprise lesson.
    from auth import optional_user_id
    from access import ENTERPRISE_TRACKS, has_enterprise_access
    verified_user_id = optional_user_id(authorization)
    if lesson.get("track") in ENTERPRISE_TRACKS and not has_enterprise_access(_get_db_path(), verified_user_id):
        raise HTTPException(
            status_code=403,
            detail="This lesson is part of the enterprise curriculum, available on organization plans.",
        )

    # Cheap check (no code runs) so the intro can offer "Under the hood"; the trace itself runs on click.
    # The popup has a "How it works" tab (the authored `under_the_hood` topic explainer, shipped in this
    # payload) and a "Python's view" tab (the heap trace of the example code, `has_uth_trace`).
    from vaathiyaar.lesson_code import example_code
    lesson["has_uth_trace"] = example_code(lesson) is not None
    lesson["has_under_the_hood"] = lesson["has_uth_trace"] or isinstance(lesson.get("under_the_hood"), dict)

    # Personalise only for the VERIFIED caller (security fix 2026-11-02): the ?user_id= param used to load
    # any user's profile (language, skill, mastery) and trigger translations on their behalf.
    if not user_id or not verified_user_id or str(user_id) != str(verified_user_id):
        if not authorization and lesson.get("track") not in ENTERPRISE_TRACKS:
            response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=600"
            response.headers["Vary"] = "Authorization"
        return lesson
    user_id = verified_user_id

    db_path = _get_db_path()
    profile = get_student_profile(db_path, user_id)

    if not profile:
        return lesson

    preferred_lang = profile.get("preferred_language") or "en"
    skill_level = profile.get("skill_level") or "beginner"
    mastery_map = profile.get("mastery", {})

    # Swap story_variants to preferred language. Precedence:
    #   1. Pre-authored static variant (fast, ships in the lesson JSON).
    #   2. On-demand translation of the English source, cached in
    #      lesson_translations so only the first view per (lesson, lang) pays
    #      the LLM cost (2026-07-08). Best-effort: any failure falls back to
    #      English, exactly as before, so lesson loading never breaks.
    story_variants = lesson.get("story_variants", {})
    en_story = story_variants.get("en") if isinstance(story_variants, dict) else None
    # Track which language the learner is ACTUALLY served so the UI can tell them
    # when a lesson isn't available in their language yet (F5 — no silent fallback).
    served_lang = "en"
    if story_variants and preferred_lang in story_variants:
        lesson["active_story"] = story_variants[preferred_lang]
        served_lang = preferred_lang
    elif preferred_lang != "en" and en_story:
        translated = _ondemand_translate(db_path, lesson_id, preferred_lang, "story", en_story)
        if translated is not None:
            lesson["active_story"] = translated
            served_lang = preferred_lang  # on-demand translation succeeded
        else:
            lesson["active_story"] = en_story
            served_lang = "en"            # translation unavailable → English fallback
    elif en_story:
        lesson["active_story"] = en_story
        served_lang = "en"
    # Signals for the client. story_is_fallback is True only when the learner asked
    # for a non-English language but is being shown English.
    lesson["requested_language"] = preferred_lang
    lesson["story_language"] = served_lang
    lesson["story_is_fallback"] = bool(preferred_lang != "en" and served_lang == "en" and en_story)

    # Set active_title if title is a dict of variants (same cache-first path).
    title = lesson.get("title", "")
    if isinstance(title, dict):
        if title.get(preferred_lang):
            lesson["active_title"] = title[preferred_lang]
        elif preferred_lang != "en" and title.get("en"):
            t = _ondemand_translate(db_path, lesson_id, preferred_lang, "title", title["en"])
            lesson["active_title"] = t if t is not None else title.get("en", "")
        else:
            lesson["active_title"] = title.get("en", "")
    else:
        lesson["active_title"] = title

    # Set speed_multiplier based on skill level
    lesson["speed_multiplier"] = SPEED_MULTIPLIER.get(skill_level, 1.0)

    # Check adaptation_points against mastery
    adaptation_points = lesson.get("adaptation_points", [])
    adapted = []
    for point in adaptation_points:
        topic = point.get("topic")
        threshold = point.get("mastery_threshold", 0.0)
        current_mastery = mastery_map.get(topic, 0.0)
        adapted.append({
            **point,
            "current_mastery": current_mastery,
            "unlocked": current_mastery >= threshold,
        })
    if adapted:
        lesson["adaptation_points"] = adapted

    return lesson


@router.post("/evaluate")
def evaluate(request: EvaluateRequest, caller: str = Depends(get_current_user_id)):
    """
    Evaluate student code against expected output.
    Records a learning signal and updates mastery.
    """
    # IDOR/write guard (2026-07-02, same class as the routes/paths.py fix): this
    # endpoint AWARDS XP, advances the daily streak, and writes mastery/signals
    # for the body-supplied user_id. Without auth, an anonymous caller could
    # forge {"user_id": "<victim>"} to inflate any user's XP and fabricate
    # streaks — directly corrupting the leaderboard. Derive the acting user from
    # the verified JWT and refuse cross-user writes. The real client (api.js
    # axios interceptor / Classroom.jsx handleRun) always sends the session
    # user's own id with a Bearer token, so legitimate traffic is unaffected.
    if request.user_id != caller:
        raise HTTPException(status_code=403, detail="Forbidden")
    limit_grading(caller)
    db_path = _get_db_path()
    from access import assert_learning_access
    assert_learning_access(db_path, request.user_id)  # 402 when trial lapsed
    profile = get_student_profile(db_path, request.user_id)

    lesson_context = {"lesson_id": request.lesson_id, "topic": request.topic}

    # Load the lesson once (reused below for xp_reward). Some lessons — e.g. the
    # numpy/pandas/sklearn set in ai_ml_foundations — carry NO usable
    # expected_output and instead ship a `test_code` assertion harness that grades
    # by inspecting the student's variables. For those the server passes the
    # (trusted, server-authoritative) harness to the grader; we deliberately load
    # it from the lesson JSON and NEVER trust a client-supplied harness. Gated on
    # an EMPTY expected_output so the 397 stdout-graded lessons are unaffected.
    lesson_obj = _load_lesson_from_dir(request.lesson_id) if request.lesson_id else None
    test_code = None
    sandbox_files = None
    lesson_code = ""
    _pc = {}
    if lesson_obj:
        # The challenge the learner is on (2026-11-03): 149 lessons ship more than one, and the grader used
        # to look only at [0], so the later ones could never be passed.
        _pcs = lesson_obj.get("practice_challenges") or [{}]
        _idx = request.challenge_index or 0
        if _idx < 0 or _idx >= len(_pcs):
            raise HTTPException(status_code=422, detail="This lesson has no such practice challenge.")
        _pc = _pcs[_idx] or {}
        # Server-authored starter + harness: what they use, the learner may use (execution.check_lesson_safety).
        lesson_code = "\n".join(c for c in (_pc.get("starter_code"), _pc.get("test_code")) if isinstance(c, str))
        _tc = _pc.get("test_code")
        if isinstance(_tc, str) and _tc.strip():
            # Always forward the server-authored harness; vaathiyaar.grading
            # grades with it unless it passes with no learner code at all
            # (2026-11-04), in which case expected_output decides.
            test_code = _tc
        # sandbox_files (2026-07-02): optional, server-authored fixture files a
        # file-I/O lesson seeds into the sandbox cwd; their names double as the
        # whitelist of literal filenames the student may open(). Loaded ONLY from
        # the lesson JSON on disk — never from the client. Absent (all other
        # lessons) → grading behaviour is byte-identical to before.
        _sf = lesson_obj.get("sandbox_files")
        if isinstance(_sf, dict):
            _clean = {
                k: v for k, v in _sf.items()
                if isinstance(k, str) and isinstance(v, str)
                and os.path.basename(k) == k and k != "main.py" and len(v) <= 65536
            }
            sandbox_files = _clean or None

    # Server-authoritative expected output (security fix 2026-11-02): for a real lesson the client's
    # expected_output is ignored - it let a script "pass" with print(1)/"1" and farm XP. The server grades
    # against the requested challenge of the lesson on disk.
    if lesson_obj:
        _exp = _pc.get("expected_output")
        expected_for_grading = _exp if isinstance(_exp, str) else ""
    else:
        expected_for_grading = request.expected_output or ""

    result = evaluate_code(
        student_code=request.code,
        expected_output=expected_for_grading,
        student_profile=profile,
        lesson_context=lesson_context,
        attempt_count=request.attempt_count or 0,
        test_code=test_code,
        sandbox_files=sandbox_files,
        lesson_code=lesson_code,
    )

    # Record the evaluation as a learning signal
    try:
        record_signal(
            db_path,
            user_id=request.user_id,
            signal_type="code_evaluation",
            topic=request.topic,
            value={
                "success": result["success"],
                "lesson_id": request.lesson_id,
                "error": result.get("error", ""),
            },
        )
    except Exception:
        pass

    # Record Vaathiyaar's feedback as a training pair, scored by the real outcome
    # (did the student's code pass?) — an implicit quality signal for fine-tuning.
    try:
        fb = result.get("feedback")
        fb_resp = fb if isinstance(fb, dict) else {"message": str(fb)}
        record_training_pair(
            db_path=db_path,
            user_message=(
                f"My code for '{request.topic}':\n```python\n{request.code}\n```\n"
                f"Output: {result.get('output', '')}\n"
                f"Did it pass? {'yes' if result.get('success') else 'no'}"
            ),
            vaathiyaar_response=fb_resp,
            student_profile=profile,
            lesson_context=lesson_context,
            quality_score=0.85 if result.get("success") else 0.4,
        )
    except Exception:
        pass

    # Award XP when student completes a challenge successfully
    unlocked = []
    # XP only for real lessons (security fix 2026-11-02): random lesson_id/topic values used to mint a
    # fresh "completion" - and XP - on every request.
    if result["success"] and lesson_obj:
        lesson = lesson_obj  # already loaded above (avoids a second disk read)
        xp_reward = lesson.get("xp_reward", 25)

        lesson_id_for_completion = lesson.get("id") or request.lesson_id

        try:
            conn = sqlite3.connect(db_path)
            try:
                # Check if already completed — only award XP once per lesson
                existing = conn.execute(
                    "SELECT 1 FROM lesson_completions WHERE user_id = ? AND lesson_id = ?",
                    [request.user_id, lesson_id_for_completion],
                ).fetchone()

                if not existing:
                    conn.execute("UPDATE users SET points = points + ? WHERE id = ?", [xp_reward, request.user_id])
                    conn.execute(
                        "INSERT INTO lesson_completions (user_id, lesson_id, xp_awarded) VALUES (?, ?, ?)",
                        [request.user_id, lesson_id_for_completion, xp_reward],
                    )
                    xp_earned = xp_reward
                else:
                    xp_earned = 0

                # Passing a challenge is daily learning activity — advance the streak
                # (idempotent per day; counts retakes too). Never breaks XP/commit.
                from streaks import touch_streak
                touch_streak(conn, request.user_id)

                conn.commit()
                # Arcade unlocks (games/boards earned by this completion); bookkeeping only.
                if not existing:
                    try:
                        from arcade.unlocks import evaluate as _arcade_evaluate
                        unlocked = _arcade_evaluate(conn, request.user_id)
                    except Exception as _exc:  # noqa: BLE001
                        print(f"[arcade] unlock evaluation failed: {_exc}")
            finally:
                conn.close()
        except Exception:
            xp_earned = 0

        result["xp_earned"] = xp_earned
    result["unlocked"] = unlocked

    # Update mastery based on success
    mastery_delta = 0.1 if result["success"] else -0.05
    try:
        existing_mastery = profile.get("mastery", {}).get(request.topic, 0.0) if profile else 0.0
        new_mastery = max(0.0, min(1.0, existing_mastery + mastery_delta))
        update_mastery(db_path, request.user_id, request.topic, new_mastery)
    except Exception:
        pass

    # Check triggers for AI-inferred module generation
    try:
        check_triggers(
            user_id=request.user_id,
            signal_type="code_evaluation",
            topic=request.topic,
            value={"success": result.get("success", False)},
        )
    except Exception:
        pass  # Trigger check should never block evaluation

    # Adapt learning path after lesson completion
    lesson_id_for_adapt = request.lesson_id or request.topic
    if lesson_id_for_adapt:
        try:
            adaptation = adapt_path(request.user_id, lesson_id_for_adapt)
            if adaptation and adaptation.get("changes"):
                result["path_adaptation"] = adaptation
        except Exception:
            pass  # Path adaptation should never block evaluation

    return result


# ---------------------------------------------------------------------------
# Vaathiyaar self-improvement: feedback signal + training-data export
# ---------------------------------------------------------------------------

@router.post("/feedback")
def vaathiyaar_feedback(request: FeedbackRequest, caller: str | None = Depends(optional_user_id)):
    """Student rates a Vaathiyaar response (👍/👎). Sets the pair's quality score
    so good answers become high-quality fine-tuning data and bad ones are dropped."""
    score = 1.0 if request.helpful else 0.0
    db_path = _get_db_path()
    updated = set_training_quality(db_path, request.pair_id, score)
    reason = (request.reason or "").strip().lower()[:40]
    if reason and caller:
        try:
            record_signal(db_path, user_id=caller, signal_type="tutor_feedback", topic=reason,
                          value={"pair_id": request.pair_id, "helpful": request.helpful, "reason": reason})
        except Exception:
            pass
    return {"ok": updated, "quality_score": score, "reason_recorded": bool(reason and caller)}


# ── On-demand "Explain this visually" generation (per-lesson Explain button) ──
class ExplainRequest(BaseModel):
    user_id: str
    lesson_id: Optional[str] = None
    focus: Optional[str] = None


def _resolve_en(v) -> str:
    if isinstance(v, dict):
        return v.get("en") or next((str(x) for x in v.values() if x), "")
    return str(v or "")


def _extract_json_object(text: str) -> str:
    """First balanced {...} block from a chatty LLM reply (brace-depth scan)."""
    start = text.find("{")
    if start < 0:
        return ""
    depth = 0
    for i in range(start, len(text)):
        c = text[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return text[start:]


def _sanitize_explain(data: dict, concept: str) -> dict:
    """Coerce the LLM's JSON into a strict, render-safe shape — TEXT ONLY, length-capped,
    so a malformed or hostile response can never inject anything (it is rendered as
    markdown text by a generic visual, never executed)."""
    def s(x, limit):
        return str(x or "").strip()[:limit]
    steps_in = data.get("steps") if isinstance(data.get("steps"), list) else []
    steps = []
    for st in steps_in[:8]:
        if isinstance(st, dict):
            title, body = s(st.get("title"), 120), s(st.get("body") or st.get("text"), 900)
        else:
            title, body = "", s(st, 900)
        if body:
            steps.append({"title": title, "body": body})
    if not steps:
        raise ValueError("no usable steps")
    return {
        "title": s(data.get("title"), 120) or f"Explaining {concept}",
        "subtitle": s(data.get("subtitle"), 400),
        "steps": steps,
        "takeaway": s(data.get("takeaway"), 700),
    }


@router.post("/explain")
def generate_explain(request: ExplainRequest, caller: str = Depends(get_current_user_id)):
    """Generate a data-driven visual 'Explains' essay on demand for a lesson. The
    LLM returns only TEXT (title/steps/takeaway); the frontend renders it with the
    generic Explains visual. Never generates or runs code."""
    _require_self(request.user_id, caller)
    limit_ai_chat(caller)
    db_path = _get_db_path()
    from access import assert_learning_access
    assert_learning_access(db_path, request.user_id)  # 402 when trial lapsed

    lesson = _load_lesson_from_dir(request.lesson_id) if request.lesson_id else None
    concept = (request.focus or "").strip() or (_resolve_en(lesson.get("title")) if lesson else "this concept")
    context = _resolve_en(lesson.get("story_variants"))[:1500] if lesson else ""

    prompt = (
        "You are Vaathiyaar, a patient teacher. Produce a short, vivid VISUAL EXPLAINER "
        f"about: {concept}.\n"
        + (f"\nLesson context:\n{context}\n" if context else "")
        + "\nReturn ONLY a JSON object (no prose, no code fences) with this exact shape:\n"
        '{"title": str, "subtitle": str (1-2 sentences), '
        '"steps": [{"title": str, "body": str (2-4 sentences, plain language)}], '
        '"takeaway": str (2-3 sentences)}\n'
        "Give 5 to 7 steps that build intuition from scratch."
    )
    try:
        raw = vaathiyaar_complete([{"role": "user", "content": prompt}], {"temperature": 0.5})
    except VaathiyaarUnavailable as exc:
        raise HTTPException(status_code=503, detail=getattr(exc, "friendly", FRIENDLY_UNAVAILABLE))
    except Exception as exc:
        print(f"[classroom.explain] LLM error: {str(exc)[:200]}")
        raise HTTPException(status_code=503, detail=FRIENDLY_UNAVAILABLE)

    try:
        data = _sanitize_explain(json.loads(_extract_json_object(raw)), concept)
    except Exception as exc:
        print(f"[classroom.explain] parse error: {str(exc)[:200]}")
        raise HTTPException(status_code=502, detail="That explanation came back malformed — please try again.")

    explain_id = uuid.uuid4().hex[:12]
    try:
        conn = sqlite3.connect(db_path)
        conn.execute(
            "INSERT INTO generated_explains (id, user_id, lesson_id, focus, title, data) VALUES (?,?,?,?,?,?)",
            [explain_id, request.user_id, request.lesson_id, request.focus, data["title"], json.dumps(data)],
        )
        conn.commit()
        conn.close()
    except Exception as exc:
        print(f"[classroom.explain] store error: {str(exc)[:200]}")  # non-fatal; still return the essay
    return {"id": explain_id, **data}


@router.get("/explain/{explain_id}")
def get_explain(explain_id: str, caller: str = Depends(get_current_user_id)):
    """Fetch a previously generated Explains essay by id (its owner or a super admin; 404 for anyone else)."""
    from access import owner_or_super_admin
    conn = sqlite3.connect(_get_db_path())
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT user_id, data FROM generated_explains WHERE id = ?", [explain_id]).fetchone()
    conn.close()
    if not row or not owner_or_super_admin(_get_db_path(), row["user_id"], caller):
        raise HTTPException(status_code=404, detail="Explanation not found")
    return {"id": explain_id, **json.loads(row["data"])}


EXPORT_TOKEN = os.getenv("EXPORT_TOKEN", "")


def _require_export_access(x_export_token: str = Header(None), authorization: str = Header(None)):
    """Allow training-data export only via the export token OR a super-admin session."""
    if EXPORT_TOKEN and x_export_token and hmac.compare_digest(x_export_token.encode(), EXPORT_TOKEN.encode()):
        return True
    from auth import optional_user_id
    uid = optional_user_id(authorization)
    if uid:
        try:
            from routes.admin import require_super_admin
            require_super_admin(uid)
            return True
        except HTTPException:
            pass
    raise HTTPException(status_code=401, detail="Export requires a valid export token or super-admin session.")


@router.get("/training/stats")
def training_stats():
    """Aggregate counts only (no raw data) — used to monitor the loop / decide when to fine-tune."""
    return get_training_stats(_get_db_path())


@router.get("/training/export")
def training_export(min_quality: float = Query(0.7, ge=0.0, le=1.0), _auth=Depends(_require_export_access)):
    """Export high-quality interaction pairs as fine-tuning JSONL (chat format).
    Gated: requires the export token (X-Export-Token) or a super-admin session.
    Defaults to quality >= 0.7 so only 👍'd chats and successful-feedback pairs ship."""
    jsonl, count = build_training_jsonl(_get_db_path(), min_quality=min_quality)
    headers = {
        "Content-Disposition": 'attachment; filename="vaathiyaar_training.jsonl"',
        "X-Pair-Count": str(count),
    }
    return StreamingResponse(iter([jsonl]), media_type="application/x-ndjson", headers=headers)


@router.post("/diagnostic")
def diagnostic(request: DiagnosticRequest, caller: str = Depends(get_current_user_id)):
    """
    Run a pre-built diagnostic challenge.
    Evaluates code and records the result as a learning signal.
    """
    # Same IDOR guard: /diagnostic writes a learning signal keyed on the
    # body-supplied user_id. Derive the acting user from the JWT and refuse
    # cross-user writes (no anonymous signal forgery).
    _require_self(request.user_id, caller)
    limit_grading(caller)
    challenge = DIAGNOSTIC_CHALLENGES.get(request.challenge_id)
    if not challenge:
        raise HTTPException(
            status_code=404,
            detail=f"Challenge '{request.challenge_id}' not found. "
                   f"Available: {list(DIAGNOSTIC_CHALLENGES.keys())}",
        )

    db_path = _get_db_path()
    profile = get_student_profile(db_path, request.user_id)

    lesson_context = {
        "challenge_id": request.challenge_id,
        "topic": challenge["topic"],
        "difficulty": challenge["difficulty"],
    }

    result = evaluate_code(
        student_code=request.code,
        expected_output=challenge["expected_output"],
        student_profile=profile,
        lesson_context=lesson_context,
    )

    # Record diagnostic signal
    try:
        record_signal(
            db_path,
            user_id=request.user_id,
            signal_type="diagnostic",
            topic=challenge["topic"],
            value={
                "challenge_id": request.challenge_id,
                "difficulty": challenge["difficulty"],
                "success": result["success"],
            },
        )
    except Exception:
        pass

    return {
        "challenge": challenge,
        "result": result,
    }


# ---------------------------------------------------------------------------
# Vaathiyaar Active Learning: Principal AST Code Review & Protégé Teach-Back
# ---------------------------------------------------------------------------

class CodeReviewRequest(BaseModel):
    lesson_id: str = ""
    code: str = Field(..., max_length=20000)
    challenge_prompt: str = ""


class TeachBackRequest(BaseModel):
    concept: str
    explanation: str
    lesson_id: str = ""


_NESTING_NODES = (ast.For, ast.AsyncFor, ast.While, ast.If, ast.Try, ast.With, ast.AsyncWith, ast.Match)


def _max_nesting_depth(node: ast.AST, current: int = 0) -> int:
    best = current
    for child in ast.iter_child_nodes(node):
        nxt = current + 1 if isinstance(child, _NESTING_NODES) else current
        best = max(best, _max_nesting_depth(child, nxt))
    return best


def _is_range_len_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "range"
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Call)
        and isinstance(node.args[0].func, ast.Name)
        and node.args[0].func.id == "len"
    )


def _is_mutable_default(node: Optional[ast.AST]) -> bool:
    if node is None:
        return False
    if isinstance(node, (ast.List, ast.Dict, ast.Set)):
        return True
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"list", "dict", "set"}
    )


def _is_append_stmt(stmt: ast.stmt) -> bool:
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and isinstance(stmt.value.func, ast.Attribute)
        and stmt.value.func.attr == "append"
        and len(stmt.value.args) == 1
        and not stmt.value.keywords
    )


def _is_simple_append_loop(node: ast.For) -> bool:
    if node.orelse or len(node.body) != 1:
        return False
    stmt = node.body[0]
    if _is_append_stmt(stmt):
        return True
    return (
        isinstance(stmt, ast.If)
        and not stmt.orelse
        and len(stmt.body) == 1
        and _is_append_stmt(stmt.body[0])
    )


def _ast_principal_review(code: str) -> dict:
    """Deterministic, sub-millisecond Python AST Principal Code Reviewer."""
    raw_lines = code.splitlines()
    code_lines = [ln for ln in raw_lines if ln.strip() and not ln.lstrip().startswith("#")]
    line_count = len(code_lines)

    try:
        tree = ast.parse(code)
    except SyntaxError as syn:
        lineno = syn.lineno or 1
        return {
            "score": 70,
            "headline": f"Fix the syntax issue on line {lineno} so Vaathiyaar can review full structure.",
            "strengths": [
                f"Submitted {max(1, line_count)} line(s) of code for review — catching syntax errors early saves debugging time."
            ],
            "suggestions": [
                f"SyntaxError on line {lineno}: {syn.msg}. Check matching brackets, quotes, colons after def/if/for, and 4-space indentation."
            ],
            "pythonic_tip": "Read Python SyntaxErrors right-to-left: an unclosed parenthesis on the previous line often triggers the error on the line below.",
        }

    fn_nodes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    fn_count = len(fn_nodes)
    max_depth = _max_nesting_depth(tree, 0)

    has_docstrings = bool(ast.get_docstring(tree)) or any(bool(ast.get_docstring(fn)) for fn in fn_nodes)
    has_type_hints = any(
        isinstance(n, ast.AnnAssign)
        or (
            isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and (
                n.returns is not None
                or any(a.annotation is not None for a in n.args.posonlyargs + n.args.args + n.args.kwonlyargs)
            )
        )
        for n in ast.walk(tree)
    )
    has_comprehensions = any(
        isinstance(n, (ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp))
        for n in ast.walk(tree)
    )
    with_nodes = [n for n in ast.walk(tree) if isinstance(n, (ast.With, ast.AsyncWith))]
    has_fstrings = any(isinstance(n, ast.JoinedStr) for n in ast.walk(tree))

    # Track open() calls directly managed by a with statement
    managed_open_calls = set()
    for wn in with_nodes:
        for item in wn.items:
            ctx = item.context_expr
            if isinstance(ctx, ast.Call) and isinstance(ctx.func, ast.Name) and ctx.func.id == "open":
                managed_open_calls.add(id(ctx))

    # Track string-typed variables for loop += detection
    str_vars = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            val = n.value
            if (isinstance(val, ast.Constant) and isinstance(val.value, str)) or isinstance(val, ast.JoinedStr):
                str_vars.add(n.targets[0].id)

    suggestions: list[str] = []
    anti_patterns = 0
    tips_pool: list[str] = []

    # 1. range(len(...))
    if any(isinstance(n, ast.For) and _is_range_len_call(n.iter) for n in ast.walk(tree)):
        anti_patterns += 1
        suggestions.append(
            "Replace `for i in range(len(seq)):` with `for i, item in enumerate(seq):` (or `zip()` for parallel sequences) to avoid manual index lookups."
        )
        tips_pool.append("Use `enumerate(items, start=0)` whenever you need both index and value in a loop.")

    # 2. open(...) outside a with context manager
    unmanaged_open = any(
        isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "open"
        and id(n) not in managed_open_calls
        for n in ast.walk(tree)
    )
    if unmanaged_open:
        anti_patterns += 1
        suggestions.append(
            "Wrap `open(...)` in a `with open(...) as f:` context manager so the file descriptor closes deterministically even if an exception is raised."
        )
        tips_pool.append("Context managers (`with open(..., encoding='utf-8') as f:`) guarantee cleanup without manual `.close()` calls.")

    # 3. Bare except: or except Exception: pass
    broad_silent_except = False
    for n in ast.walk(tree):
        if isinstance(n, ast.ExceptHandler):
            if n.type is None:
                broad_silent_except = True
                break
            if (
                isinstance(n.type, ast.Name)
                and n.type.id in {"Exception", "BaseException"}
                and len(n.body) == 1
                and isinstance(n.body[0], ast.Pass)
            ):
                broad_silent_except = True
                break
    if broad_silent_except:
        anti_patterns += 1
        suggestions.append(
            "Avoid bare `except:` or silent `except Exception: pass` — catch specific exceptions (such as `ValueError` or `KeyError`) so real bugs and `KeyboardInterrupt` are never hidden."
        )
        tips_pool.append("Catch the narrowest exception you expect and handle or log context explicitly.")

    # 4. Mutable default arguments
    mutable_def_fns = [
        fn.name
        for fn in fn_nodes
        if any(_is_mutable_default(d) for d in list(fn.args.defaults) + list(fn.args.kw_defaults))
    ]
    if mutable_def_fns:
        anti_patterns += 1
        suggestions.append(
            f"Mutable default argument in `{mutable_def_fns[0]}(...)` is shared across every call — default to `None` and initialize inside the function (`items = [] if items is None else items`)."
        )
        tips_pool.append("Python evaluates default argument expressions once at `def` time, not on each function call.")

    # 5. == None / != None / == True / == False
    none_eq = False
    bool_eq = False
    for n in ast.walk(tree):
        if isinstance(n, ast.Compare):
            for op, comp in zip(n.ops, n.comparators):
                if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(comp, ast.Constant):
                    if comp.value is None:
                        none_eq = True
                    elif comp.value is True or comp.value is False:
                        bool_eq = True
    if none_eq:
        anti_patterns += 1
        suggestions.append(
            "Use `is None` / `is not None` instead of `== None` / `!= None` — `None` is a singleton and custom `__eq__` methods can override equality."
        )
        tips_pool.append("PEP 8 rule of thumb: always test singletons like `None` by identity (`is` / `is not`).")
    if bool_eq:
        anti_patterns += 1
        suggestions.append(
            "Prefer truthiness checks (`if flag:` / `if not flag:`) instead of `== True` or `== False` for cleaner conditional expressions."
        )
        tips_pool.append("Direct truthiness (`if items:` / `if is_ready:`) reads like plain English in Python.")

    # 6. Repeated string += inside loops
    str_concat_in_loop = False
    for loop in (n for n in ast.walk(tree) if isinstance(n, (ast.For, ast.AsyncFor, ast.While))):
        for sub in ast.walk(loop):
            if isinstance(sub, ast.AugAssign) and isinstance(sub.op, ast.Add):
                is_str_rhs = (isinstance(sub.value, ast.Constant) and isinstance(sub.value.value, str)) or isinstance(sub.value, ast.JoinedStr)
                is_str_lhs = isinstance(sub.target, ast.Name) and sub.target.id in str_vars
                if is_str_rhs or is_str_lhs:
                    str_concat_in_loop = True
                    break
        if str_concat_in_loop:
            break
    if str_concat_in_loop:
        anti_patterns += 1
        suggestions.append(
            "Repeated `+=` string concatenation inside a loop reallocates new strings on each step — collect chunks in a list and join once with `\"\".join(parts)`."
        )
        tips_pool.append("`\"\".join(parts)` allocates the output buffer once in O(n) total time and memory.")

    # 7. Simple append-only for loop
    if any(isinstance(n, ast.For) and _is_simple_append_loop(n) for n in ast.walk(tree)):
        suggestions.append(
            "This single-statement `.append(...)` loop could be expressed as a list comprehension `[expr for x in iterable]` — compare both and keep whichever reads clearer."
        )
        tips_pool.append("List comprehensions shine for one-step transforms + filters; keep regular `for` loops when side effects or complex branches are involved.")

    # 8. Deep nesting
    if max_depth >= 4:
        anti_patterns += 1
        suggestions.append(
            f"Control-flow nesting reaches depth {max_depth} — use guard clauses (`if not valid: return` / `continue`) or extract a helper function to flatten indentation."
        )
        tips_pool.append("Flat is better than nested: guard clauses handle edge cases up front so the happy path stays unindented.")

    # Concrete strengths
    strengths: list[str] = []
    if anti_patterns == 0:
        strengths.append("Zero Pythonic anti-patterns flagged across AST inspection.")
    if fn_count >= 1:
        strengths.append(f"Clean modular structure with {fn_count} well-scoped function{'s' if fn_count != 1 else ''}.")
    if has_comprehensions:
        strengths.append("Idiomatic comprehension expression used cleanly for data transformation.")
    if with_nodes and not unmanaged_open:
        strengths.append("Deterministic resource management via `with` context manager.")
    if has_type_hints:
        strengths.append("Explicit type annotations clarify inputs and return contracts.")
    if has_docstrings:
        strengths.append("Clear docstring documentation explains intent right at the definition.")
    if has_fstrings:
        strengths.append("Readable string interpolation using modern f-strings.")
    if max_depth <= 2 and line_count <= 35:
        strengths.append(f"Concise, low-nesting control flow ({line_count} code line{'s' if line_count != 1 else ''}, max nesting depth {max_depth}).")
    if not strengths:
        strengths.append(f"Valid, parseable Python implementation across {line_count} line{'s' if line_count != 1 else ''}.")

    if not suggestions:
        if fn_count >= 1 and not has_type_hints:
            suggestions.append("Consider adding parameter and return type annotations (e.g., `def solve(items: list[int]) -> int:`) to document contracts.")
        elif fn_count >= 1 and not has_docstrings:
            suggestions.append("Add a concise one-line docstring summarizing preconditions and return value.")
        else:
            suggestions.append("Test boundary inputs (empty collections, single-element inputs, negative/zero values) to harden edge-case behavior.")

    # Score in [70, 100]
    raw_score = 94 - (anti_patterns * 6) - (2 if len(suggestions) > anti_patterns and anti_patterns > 0 else 0)
    if has_type_hints:
        raw_score += 2
    if has_comprehensions or (with_nodes and not unmanaged_open):
        raw_score += 2
    if has_docstrings:
        raw_score += 1
    if anti_patterns > 0:
        raw_score = min(raw_score, 90)
    score = max(70, min(100, raw_score))

    if score >= 92:
        headline = "Clean, Pythonic craft — crisp structure with strong idiomatic habits."
    elif score >= 82:
        headline = "Solid working code with clear opportunities to make it more Pythonic."
    else:
        headline = "Good foundation — tightening a few Python idioms will boost clarity and safety."

    pythonic_tip = (
        tips_pool[0]
        if tips_pool
        else "Favor small pure functions, `enumerate`/`zip` over manual indexing, and `with` blocks for external resources."
    )

    return {
        "score": int(score),
        "headline": headline,
        "strengths": strengths[:4],
        "suggestions": suggestions[:5],
        "pythonic_tip": pythonic_tip,
    }


@router.post("/code-review")
def code_review(request: CodeReviewRequest, caller: str = Depends(get_current_user_id)):
    """Run Vaathiyaar's deterministic Python AST Principal Code Reviewer (<50ms)."""
    if not request.code or not request.code.strip():
        raise HTTPException(status_code=422, detail="Code must not be empty.")
    if len(request.code) > 20000:
        raise HTTPException(status_code=422, detail="Code exceeds 20,000 characters.")

    review = _ast_principal_review(request.code)

    # Optional fast LLM enrichment when explicitly opted in via VAATHIYAAR_ACTIVE_LLM=1;
    # deterministic AST review guarantees sub-50ms responses offline and in CI.
    if os.getenv("VAATHIYAAR_ACTIVE_LLM", "0") == "1":
        try:
            prompt = (
                "Refine ONLY the headline and pythonic_tip (1 sentence each) for this Python code review JSON:\n"
                f"Lesson: {request.lesson_id}\nPrompt: {request.challenge_prompt[:300]}\n"
                f"Code:\n{request.code[:1500]}\nBase review: {json.dumps(review)}\n"
                'Return JSON {"headline": "...", "pythonic_tip": "..."}'
            )
            raw = vaathiyaar_complete([{"role": "user", "content": prompt}], {"temperature": 0.3, "num_predict": 180})
            parsed = json.loads(_extract_json_object(raw))
            if isinstance(parsed.get("headline"), str) and parsed["headline"].strip():
                review["headline"] = parsed["headline"].strip()[:200]
            if isinstance(parsed.get("pythonic_tip"), str) and parsed["pythonic_tip"].strip():
                review["pythonic_tip"] = parsed["pythonic_tip"].strip()[:280]
        except Exception:
            pass

    try:
        record_signal(
            _get_db_path(),
            user_id=caller,
            signal_type="code_review",
            topic=request.lesson_id or "code_review",
            value={"score": review["score"], "suggestions_count": len(review["suggestions"])},
        )
    except Exception:
        pass

    return review


_CAUSAL_MARKERS = (
    "because", "when", "since", "so that", "instead", "therefore", "returns",
    "stores", "memory", "reference", "mutat", "iterat", "calls", "passes",
    "raises", "yields", "maps", "lookup", "time", "step", "prevent", "allow",
)
_EXAMPLE_MARKERS = (
    "`", "for example", "e.g.", "such as", "suppose", "imagine", "def ",
    "for ", "while ", "return ", "->", "==", "[", "{",
)
_teach_back_awarded_mem: set[tuple[str, str]] = set()
_teach_back_lock = threading.Lock()


def _evaluate_teach_back_rubric(concept: str, explanation: str, lesson: Optional[dict] = None) -> dict:
    text = explanation.strip()
    low = text.lower()
    words = re.findall(r"[A-Za-z0-9_']+", low)
    word_count = len(words)
    distinct_words = len(set(words))
    sentences = [s.strip() for s in re.split(r"[.!?;\n]+", text) if s.strip()]

    concept_tokens = [
        tok for tok in re.split(r"[^a-z0-9]+", concept.lower())
        if len(tok) >= 3 and tok not in {"the", "and", "for", "with", "how", "python"}
    ]
    if lesson:
        title_en = _resolve_en(lesson.get("title")).lower()
        for tok in re.split(r"[^a-z0-9]+", title_en):
            if len(tok) >= 4 and tok not in concept_tokens and len(concept_tokens) < 8:
                concept_tokens.append(tok)

    aligned_tokens = [t for t in concept_tokens if t[:4] in low]
    has_alignment = bool(aligned_tokens) or not concept_tokens
    causal_hits = [m for m in _CAUSAL_MARKERS if m in low]
    has_example = any(m in low for m in _EXAMPLE_MARKERS)

    # Guard against repetitive / filler input
    if distinct_words < 5 or (word_count > 0 and distinct_words / word_count < 0.28):
        score = 1
    else:
        score = 2
        if word_count >= 12 and (has_alignment or len(sentences) >= 2):
            score = 3
        if word_count >= 18 and has_alignment and (causal_hits or has_example):
            score = 4
        if word_count >= 24 and has_alignment and causal_hits and has_example and len(sentences) >= 2:
            score = 5

    if score >= 5:
        verdict = "mastered"
    elif score >= 3:
        verdict = "solid"
    else:
        verdict = "needs_detail"

    clean_concept = concept.strip()
    is_concept_study = bool(lesson and lesson.get("pedagogy_mode") == "concept_study")
    if score >= 5:
        what_landed = (
            f"You nailed both the 'why' ({causal_hits[0]}) and a concrete illustration of {clean_concept} — "
            "that combination proves genuine mental-model mastery."
        )
        follow_up = (
            f"Stretch question: how would this principle of {clean_concept} change if one key condition in your real-world example were reversed?"
            if is_concept_study
            else f"Stretch question: what subtle edge case or performance trade-off would bite a teammate misusing {clean_concept} in production?"
        )
    elif score == 4:
        if has_example:
            what_landed = f"Your concrete example grounded {clean_concept} clearly and made the mechanics easy to follow."
            follow_up = (
                f"What happens step by step in your example if we double or remove the main driving factor in {clean_concept}?"
                if is_concept_study
                else f"Under the hood, WHY does Python behave that way when {clean_concept} runs, and what happens on an empty or invalid input?"
            )
        else:
            what_landed = f"You explained the core mechanism behind {clean_concept} clearly using cause-and-effect reasoning."
            follow_up = (
                f"Give one everyday scenario from home, nature, or daily life where {clean_concept} shows up clearly."
                if is_concept_study
                else f"Can you sketch a 2-line Python snippet showing {clean_concept} in action on a real value?"
            )
    elif score == 3:
        what_landed = f"You captured the high-level purpose of {clean_concept} in your own words."
        follow_up = f"Walk me one level deeper: what goes in, what happens step by step, and what concrete example shows {clean_concept}?"
    else:
        what_landed = f"Good start naming {clean_concept} — let's flesh out how it actually works."
        follow_up = (
            f"In 2–3 sentences, explain HOW {clean_concept} works, WHY it happens, and share one everyday example."
            if is_concept_study
            else f"In 2–3 sentences, explain WHEN you would use {clean_concept}, WHY it helps, and give one tiny code example."
        )

    return {
        "clarity_score": int(score),
        "verdict": verdict,
        "what_landed": what_landed,
        "follow_up_question": follow_up,
    }


def _record_teach_back_and_award_xp(db_path: str, user_id: str, concept: str, lesson_id: str, eval_data: dict) -> int:
    """Record `teach_back` signal in `learning_signals` (if present) and award 15 XP at most once per (user_id, concept.lower())."""
    concept_key = concept.strip().lower()
    mem_key = (f"{db_path}|{user_id}", concept_key)
    xp_awarded = 0

    conn = sqlite3.connect(db_path, timeout=10.0)
    try:
        conn.execute("PRAGMA busy_timeout = 10000")
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }

        already_awarded = False
        with _teach_back_lock:
            if mem_key in _teach_back_awarded_mem:
                already_awarded = True

        if not already_awarded and "learning_signals" in tables:
            prior = conn.execute(
                """SELECT value FROM learning_signals
                   WHERE user_id = ? AND signal_type = 'teach_back' AND lower(topic) = ?""",
                [str(user_id), concept_key],
            ).fetchall()
            for (val_raw,) in prior:
                try:
                    parsed = json.loads(val_raw or "{}")
                    if isinstance(parsed, dict) and int(parsed.get("xp_awarded") or 0) > 0:
                        already_awarded = True
                        break
                except Exception:
                    continue

        if not already_awarded:
            # Ensure xp_awards ledger exists so uniqueness is enforced cleanly in SQLite
            conn.execute(
                "CREATE TABLE IF NOT EXISTS xp_awards ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " user_id TEXT NOT NULL, source TEXT NOT NULL, ref TEXT NOT NULL,"
                " amount INTEGER NOT NULL,"
                " created_at TEXT DEFAULT CURRENT_TIMESTAMP,"
                " UNIQUE(user_id, source, ref))"
            )
            cur = conn.execute(
                "INSERT OR IGNORE INTO xp_awards (user_id, source, ref, amount) VALUES (?, 'teach_back', ?, 15)",
                [str(user_id), concept_key],
            )
            if cur.rowcount == 1:
                xp_awarded = 15
                if "users" in tables:
                    conn.execute(
                        "UPDATE users SET points = COALESCE(points, 0) + 15 WHERE id = ?",
                        [user_id],
                    )
                with _teach_back_lock:
                    _teach_back_awarded_mem.add(mem_key)

        if "learning_signals" in tables:
            signal_payload = {
                "concept": concept.strip(),
                "lesson_id": lesson_id or "",
                "clarity_score": eval_data["clarity_score"],
                "verdict": eval_data["verdict"],
                "xp_awarded": xp_awarded,
            }
            conn.execute(
                "INSERT INTO learning_signals (id, user_id, signal_type, topic, value, session_id) VALUES (?, ?, 'teach_back', ?, ?, NULL)",
                [str(uuid.uuid4()), str(user_id), concept_key, json.dumps(signal_payload)],
            )

        conn.commit()
    except Exception as exc:
        print(f"[classroom.teach_back] signal/xp error: {exc}")
    finally:
        conn.close()

    return xp_awarded


@router.post("/teach-back")
def teach_back(request: TeachBackRequest, caller: str = Depends(get_current_user_id)):
    """Evaluate a learner's explanation in Protégé Mode and award 15 XP once per (user_id, concept.lower())."""
    concept = (request.concept or "").strip()
    if not concept or len(concept) > 200:
        raise HTTPException(status_code=422, detail="A non-empty concept (max 200 chars) is required.")

    explanation = (request.explanation or "").strip()
    if len(explanation) < 10 or len(explanation) > 4000:
        raise HTTPException(
            status_code=422,
            detail="Explanation must be between 10 and 4,000 characters.",
        )

    lesson = _load_lesson_from_dir(request.lesson_id) if request.lesson_id else None
    result = _evaluate_teach_back_rubric(concept, explanation, lesson=lesson)

    if os.getenv("VAATHIYAAR_ACTIVE_LLM", "0") == "1":
        try:
            prompt = (
                f"Student taught back '{concept}':\n\"\"\"{explanation[:1200]}\"\"\"\n"
                f"Base score: {result['clarity_score']}/5 ({result['verdict']}).\n"
                'Return JSON {"what_landed": "1 encouraging sentence", "follow_up_question": "1 Socratic question"}'
            )
            raw = vaathiyaar_complete([{"role": "user", "content": prompt}], {"temperature": 0.4, "num_predict": 180})
            parsed = json.loads(_extract_json_object(raw))
            if isinstance(parsed.get("what_landed"), str) and parsed["what_landed"].strip():
                result["what_landed"] = parsed["what_landed"].strip()[:320]
            if isinstance(parsed.get("follow_up_question"), str) and parsed["follow_up_question"].strip():
                result["follow_up_question"] = parsed["follow_up_question"].strip()[:320]
        except Exception:
            pass

    xp_awarded = _record_teach_back_and_award_xp(
        _get_db_path(), caller, concept, request.lesson_id, result
    )
    return {
        **result,
        "xp_awarded": xp_awarded,
    }


class ConceptCheckRequest(BaseModel):
    lesson_id: str = Field(..., min_length=1, max_length=160)
    check_id: str = Field(default="", max_length=120)
    selected_index: Optional[int] = None
    answer_text: str = Field(default="", max_length=1000)


@router.post("/concept-check")
def evaluate_concept_check(
    request: ConceptCheckRequest,
    caller: str = Depends(get_current_user_id),
):
    """Evaluate a non-coding (`concept_study`) interactive check without invoking any Python sandbox."""
    db_path = _get_db_path()
    lesson = _load_lesson_from_dir(request.lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail=f"Lesson '{request.lesson_id}' not found.")

    checks = lesson.get("concept_checks") or lesson.get("quiz") or []
    if not checks:
        raise HTTPException(status_code=422, detail="This lesson does not define concept checks.")

    target_check = checks[0]
    if request.check_id:
        matched = next((ch for ch in checks if ch.get("id") == request.check_id), None)
        if matched is None:
            raise HTTPException(status_code=422, detail=f"Unknown check_id '{request.check_id}' for lesson.")
        target_check = matched

    correct = False
    explanation = target_check.get("explanation") or ""
    if "correct_index" in target_check and request.selected_index is not None:
        correct = int(request.selected_index) == int(target_check["correct_index"])
    elif "correct_answer" in target_check and request.answer_text.strip():
        expected = str(target_check["correct_answer"]).strip().lower()
        actual = request.answer_text.strip().lower()
        correct = actual == expected
    else:
        raise HTTPException(status_code=422, detail="Provide a valid selection or answer.")

    topic = lesson.get("topic") or lesson.get("subject_code") or request.lesson_id
    xp_awarded = 0
    if correct:
        reward = int(lesson.get("xp_reward") or 50)
        from progress import award_xp, ensure_tables
        ensure_tables(db_path)
        conn = sqlite3.connect(db_path, timeout=10.0)
        try:
            conn.execute("PRAGMA busy_timeout = 10000")
            xp_awarded = award_xp(conn, caller, reward, "lesson", request.lesson_id)
            conn.execute(
                """
                INSERT OR IGNORE INTO lesson_completions (user_id, lesson_id, xp_awarded)
                VALUES (?, ?, ?)
                """,
                [caller, request.lesson_id, xp_awarded],
            )
            conn.commit()
        finally:
            conn.close()
        try:
            from streaks import record_activity
            record_activity(db_path, caller)
        except Exception:
            pass

    try:
        from vaathiyaar.profiler import get_mastery_map
        cur_mastery = float(get_mastery_map(db_path, caller).get(topic, 0.0))
        next_mastery = max(0.0, min(1.0, cur_mastery + (0.15 if correct else -0.05)))
        update_mastery(db_path, caller, topic, next_mastery)
        record_signal(
            db_path,
            caller,
            "concept_check_pass" if correct else "concept_check_miss",
            topic,
            {
                "lesson_id": request.lesson_id,
                "check_id": target_check.get("id") or "",
                "correct": correct,
            },
        )
    except Exception:
        pass

    return {
        "check_id": target_check.get("id") or "",
        "passed": correct,
        "explanation": explanation,
        "xp_earned": xp_awarded,
        "total_checks": len(checks),
        "pedagogy_mode": lesson.get("pedagogy_mode", "concept_study"),
    }
