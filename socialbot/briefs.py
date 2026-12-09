"""Writing briefs and JSON schemas: one clear brief per format, plus the critic's rubric."""
import json

BRAND = """You write for PyMasters (https://pymasters.net), an interactive Python & AI learning platform whose #1 mission is explaining AI, programming, and algorithms from first principles so simply that a curious 5th grader or complete layman understands them on the very first read.

Voice: sound like a warm, patient, genuinely excited human teacher and mentor explaining something fascinating over coffee — crystal-clear, relatable, strictly professional, never stiff, never robotic, never lecturing. Think 3Blue1Brown explaining to a bright 10-year-old and a busy adult at the same time.

Non-negotiable rules:
1. THE 5TH-GRADER CLARITY TEST (CONTEXT FIRST, ZERO ASSUMED JARGON):
   - NEVER open with dense jargon, formulas, acronyms, or textbook definitions out of nowhere.
   - NEVER assume the reader already knows what a "model", "LLM", "token", "vector", "API", "RAG", or "algorithm" is.
   - ALWAYS open in the first 1-2 sentences with an everyday real-world moment anyone immediately recognizes (e.g., teaching a kid to spot cats from photos, ordering from a restaurant vs. cooking from a public recipe, snapping LEGO bricks together, taking an open-book exam, following a noodle recipe).
   - Build the simple everyday picture FIRST, and ONLY THEN introduce the technical name as a friendly label ("Engineers call this Tokenization...").
2. REAL CONCEPTS, EXPLAINED EFFORTLESSLY (NEVER CONDESCENDING, NEVER CRYPTIC):
   - Teach real, genuinely valuable AI & computer science ideas—from foundational pillars (What is an AI Model?, Model vs. LLM, Open vs. Closed Models, Tokenization, Prompts, RAG, Algorithms from scratch) to deeper mechanisms—always breaking complexity down into bite-sized, crystal-clear intuition.
3. WRITE LIKE A HUMAN — STRICTLY BAN AI TEMPLATES & RECYCLED CLICHÉS:
   - NEVER stamp robotic template labels into a post (strictly ban "Why It Sounds Complicated:", "The Old Mental Model:", "The Clear Model:", "Step 1 (The Bottleneck):", "In Plain English:", "Core Mechanism in One Sentence:", "One Simple Takeaway:", "Mental model: 1) ..."). Write natural flowing prose or clean conversational structure instead.
   - NEVER recycle tired stock analogies ("bank teller ledger", "airport fast-track lane", "library reference card", "warehouse staging shelf"). Use ONE fresh, joyful, topic-specific everyday picture that a 5th grader immediately sees.
   - Use natural human cadence: varied sentence lengths, contractions where natural ("it's", "don't", "here's"), and varied closings (a genuine question, a brief reflection, a teaser for the next episode, or a natural link—never the exact same corporate sign-off).
4. NEVER USE HINDI WORDS: Write in plain, clear English (occasional Tamil words like "Vanakkam", "nanba", "nanbis", "Vaathiyaar" are permitted where appropriate, but Hindi words and Hinglish are strictly banned—never use "chai", "samosa", "tapri", "roti", "jugaad", "namaste", "paisa", "lakh", "crore", "bhaiya", "yaar", "desi", "bazaar", "mandi", "kirana", "dabba", "tiffin", or any Devanagari script).
5. Strictly professional & grounded: no casual trivia (no restaurant bills, tea rotas, sports fixtures, superhero/movie metaphors). Ground every claim in real Python 3.11 behavior and exact numbers from the material. Never invent APIs or fake benchmarks.
6. No hype or filler: never use "game-changer", "unlock", "supercharge", "dive in", "delve", "in today's world", "revolutionize", "level up", "mind-blowing", "secret", "hack", or "buckle up".
7. Every post/description MUST include https://pymasters.net (and every LinkedIn post must mention @PyMasters naturally).
8. Every code snippet shown must run cleanly on its own in Python 3.11, and every visual must accurately match its explanation."""


def _series_context_block(les: dict) -> str:
    ser = les.get("series")
    if not ser:
        return ""
    lines = [
        f"LEARNING SERIES CONTEXT (use this to give readers clear continuity—do NOT drop them in cold!):",
        f"- Series: \"{ser['title']}\" (Part {ser['part_num']} of {ser['total_parts']})",
        f"- Series goal: {ser['goal']}",
    ]
    if ser.get("prev_topic"):
        lines.append(f"- Previous episode covered: {ser['prev_topic']} (you can bridge briefly from this in 1 natural sentence)")
    if ser.get("next_topic"):
        lines.append(f"- Next episode will cover: {ser['next_topic']} (optional light 1-line teaser at the end)")
    return "\n".join(lines) + "\n"


def material_block(les: dict) -> str:
    d = {
        "lesson_title": les["title"], "track": les["track"], "difficulty": les["difficulty"],
        "summary": les["description"], "concepts": les["concepts"],
        "lesson_text": les["story"][:9000], "practice": les["challenges"], "lesson_url": les["url"],
    }
    if les.get("series"):
        d["series"] = les["series"]
    if les.get("space_url"):
        d["space_url"] = les["space_url"]
        d["live_app_url"] = les.get("live_url", "")
    if les.get("is_daily_trend"):
        d["pillar"] = les.get("pillar_label", "")
        d["live_trend_signal"] = les.get("live_headline", "")
    return json.dumps(d, ensure_ascii=False, indent=1)


METRIC_ITEM = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "description": "<= 28 chars KPI or metric name"},
        "value": {"type": "string", "description": "<= 16 chars bold number/stat, e.g. '35 ms', '+170 bps', '2.4x'"},
        "sub": {"type": "string", "description": "<= 42 chars plain-English context"},
    },
    "required": ["label", "value"],
}

VISUAL = {
    "type": "object",
    "properties": {
        "type": {
            "type": "string",
            "enum": ["title", "code", "trace", "flow", "timeline", "compare", "plot", "metric", "bullets", "output", "reveal"],
            "description": (
                "Choose varied, self-explanatory visual types across scenes: "
                "flow = architecture/pipeline diagram with boxes & arrows lighting up; "
                "compare = Before vs After or Naive vs Production side-by-side; "
                "metric = 2-3 bold KPI/stat cards; "
                "trace = live code + step-by-step variables panel; "
                "code = syntax-highlighted Python + terminal output; "
                "timeline = parallel latency/stage lanes; "
                "plot = mathematical/risk curve with threshold & markers; "
                "reveal = big punchline statement."
            ),
        },
        "step_badge": {"type": "string", "description": "<= 24 chars story-arc pill shown at top, e.g. '1 · THE PROBLEM', '2 · HOW IT WORKS', '3 · LIVE CODE', '4 · IMPACT'"},
        "heading": {"type": "string", "description": "<= 36 chars, on-screen heading"},
        "note": {"type": "string", "description": "<= 56 chars self-explanatory plain-English takeaway strip shown on screen so muted viewers grasp the scene"},
        "code": {"type": "string", "description": "for code/trace/output: Short <= 7 lines and <= 30 chars per line; Long <= 12 lines and <= 44 chars per line"},
        "output": {"type": "string", "description": "for code/output: exact stdout shown in terminal box"},
        "highlight_lines": {"type": "array", "items": {"type": "integer"}},
        "steps": {"type": "array", "description": "trace: per step {line (1-based), vars {name: value-as-text}}",
                  "items": {"type": "object", "properties": {"line": {"type": "integer"},
                                                             "vars": {"type": "object", "additionalProperties": {"type": "string"}}},
                            "required": ["line", "vars"]}},
        "nodes": {"type": "array", "items": {"type": "string"}, "description": "flow: 3-5 node labels <= 16 chars"},
        "edges": {"type": "array", "description": "flow: [from_index, to_index, label] in animation order",
                  "items": {"type": "array", "items": {"type": ["integer", "string"]}}},
        "lanes": {"type": "array", "description": "timeline: lanes, each {label, bars: [[start, end, text]]} on a 0-10 axis",
                  "items": {"type": "object", "properties": {
                      "label": {"type": "string"},
                      "bars": {"type": "array", "items": {"type": "array", "items": {"type": ["number", "string"]}}}},
                      "required": ["label", "bars"]}},
        "metrics": {"type": "array", "items": METRIC_ITEM, "description": "metric: 2-3 KPI cards"},
        "bullets": {"type": "array", "items": {"type": "string"}, "description": "<= 4 bullets, <= 30 chars each"},
        "left_title": {"type": "string"}, "right_title": {"type": "string"},
        "style": {"type": "string", "enum": ["versus", "mapping"]},
        "left": {"type": "string", "description": "compare: left label + code/text"},
        "right": {"type": "string", "description": "compare: right label + code/text"},
        "big": {"type": "string", "description": "reveal: <= 38 chars"}, "sub": {"type": "string"},
        "fn": {"type": "string", "description": "plot: Python expression in x using math"},
        "fn2": {"type": "string"},
        "x_range": {"type": "array", "items": {"type": "number"}},
        "y_range": {"type": "array", "items": {"type": "number"}},
        "x_label": {"type": "string"}, "y_label": {"type": "string"},
        "labels": {"type": "array", "items": {"type": "string"}},
        "points": {"type": "array", "items": {"type": "array", "items": {"type": ["number", "string"]}}},
        "threshold": {"type": "number"},
    },
    "required": ["type", "heading"],
}
SCENE = {"type": "object", "properties": {"narration": {"type": "string"}, "visual": VISUAL},
         "required": ["narration", "visual"]}

SHORT_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "YouTube title <= 60 chars in plain everyday English anyone understands (no intimidating jargon/acronyms, no clickbait, no #shorts)"},
        "hook": {"type": "string", "description": "first spoken line, <= 12 words, simple everyday question or surprising fact a non-technical person gets instantly"},
        "scenes": {"type": "array", "items": SCENE, "minItems": 4, "maxItems": 7},
        "cta": {"type": "string", "description": "last spoken line <= 14 words, plain English, mentions pymasters.net"},
        "description": {"type": "string", "description": "2-4 plain-English sentences + the lesson URL"},
        "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
        "thumbnail_text": {"type": "string", "description": "<= 4 simple words"},
    },
    "required": ["title", "hook", "scenes", "cta", "description", "tags", "thumbnail_text"],
}

LONG_SCENE = {
    "type": "object",
    "properties": {
        "narration": {
            "type": "string",
            "description": "55-85 spoken words of natural 2-speaker dialogue prefixed with `Vaathiyaar:` and `Ananya:` (2-4 substantive turns per scene so the full script totals 950-1350 spoken words)",
        },
        "visual": VISUAL,
    },
    "required": ["narration", "visual"],
}

LONG_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "YouTube title <= 70 chars, plain everyday English so anyone understands without technical background"},
        "hook": {"type": "string", "description": "opening 30-50 words (2-speaker intro): what the viewer will clearly understand by the end"},
        "chapters": {"type": "array", "minItems": 5, "maxItems": 8, "items": {
            "type": "object",
            "properties": {"title": {"type": "string", "description": "chapter title <= 40 chars in plain English"},
                           "scenes": {"type": "array", "items": LONG_SCENE, "minItems": 3, "maxItems": 5}},
            "required": ["title", "scenes"]}},
        "cta": {"type": "string", "description": "closing 20-40 words inviting listeners to practice at pymasters.net"},
        "description": {"type": "string", "description": "3-6 simple plain-English sentences; chapter timestamps are added automatically"},
        "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 15},
        "thumbnail_text": {"type": "string", "description": "<= 4 simple words"},
    },
    "required": ["title", "hook", "chapters", "cta", "description", "tags", "thumbnail_text"],
}

# A silent, looping animated explainer (posted as MP4; GIF fallback). Each beat is on screen ~2-4 s.
ANIM_BEAT = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["code", "trace", "flow", "timeline", "compare", "reveal", "plot", "metric"],
                 "description": "code: code types in, highlighted line moves, output appears. trace: code + a live "
                                "variables panel that changes step by step. flow: boxes and arrows light up in order "
                                "(data/request flow). timeline: parallel lanes with bars (threads/tasks/async). "
                                "compare: before vs after side by side. reveal: one big statement with a sub-line. "
                                "plot: a function curve drawn left to right with labelled points and an optional "
                                "horizontal threshold line. metric: 2-3 bold KPI/stat cards for business/engineering impact."},
        "step_badge": {"type": "string", "description": "optional <= 22 chars pill label at top of frame"},
        "caption": {"type": "string", "description": "on-screen caption for this beat, <= 70 chars"},
        "metrics": {"type": "array", "items": METRIC_ITEM, "description": "metric: 2-3 bold KPI stat cards"},
        "code": {"type": "string", "description": "code/trace/compare: <= 10 lines, <= 44 chars per line"},
        "output": {"type": "string", "description": "code: the exact stdout, <= 4 lines"},
        "steps": {"type": "array", "description": "trace: per step {line (1-based), vars {name: value-as-text}}",
                  "items": {"type": "object", "properties": {"line": {"type": "integer"},
                                                             "vars": {"type": "object",
                                                                      "additionalProperties": {"type": "string"}}},
                            "required": ["line", "vars"]}},
        "nodes": {"type": "array", "items": {"type": "string"}, "description": "flow: 3-6 node labels <= 16 chars"},
        "edges": {"type": "array", "description": "flow: [from_index, to_index, label] in animation order",
                  "items": {"type": "array", "items": {"type": ["integer", "string"]}}},
        "lanes": {"type": "array", "description": "timeline: lanes, each {label, bars: [[start, end, text]]} on a 0-10 axis",
                  "items": {"type": "object", "properties": {
                      "label": {"type": "string"},
                      "bars": {"type": "array", "items": {"type": "array", "items": {"type": ["number", "string"]}}}},
                      "required": ["label", "bars"]}},
        "left_title": {"type": "string"}, "right_title": {"type": "string"},
        "style": {"type": "string", "enum": ["versus", "mapping"],
                  "description": "compare: versus = wrong/slow vs right/fast (red/green marks); mapping = analogy vs "
                                 "real mechanism, line for line (neutral colours)"},
        "left": {"type": "string"}, "right": {"type": "string"},
        "big": {"type": "string", "description": "reveal: <= 40 chars"}, "sub": {"type": "string"},
        "fn": {"type": "string", "description": "plot: a Python expression in x using math, e.g. '1/(1+math.exp(-x))'"},
        "fn2": {"type": "string", "description": "plot: optional second curve to compare"},
        "x_range": {"type": "array", "items": {"type": "number"}, "description": "plot: [min, max]"},
        "y_range": {"type": "array", "items": {"type": "number"}, "description": "plot: [min, max]"},
        "x_label": {"type": "string"}, "y_label": {"type": "string"},
        "labels": {"type": "array", "items": {"type": "string"}, "description": "plot: names for fn and fn2"},
        "points": {"type": "array", "description": "plot: [x, label] markers that pop in along the curve",
                   "items": {"type": "array", "items": {"type": ["number", "string"]}}},
        "threshold": {"type": "number", "description": "plot: y value of a horizontal dashed line"},
    },
    "required": ["kind", "caption"],
}

LINKEDIN_SCHEMA = {
    "type": "object",
    "properties": {
        "post": {"type": "string", "description": "Natural human LinkedIn post matching the assigned format's length (short formats 420-780 chars; fuller formats 700-1350 chars); plain text with no markdown, varied structure, real context first"},
        "code_snippet": {"type": "string", "description": "For technical/code formats: 3-8 lines of runnable Python 3.11 that ALSO appears verbatim inside `post`. For non-code formats: empty string ''."},
        "animation": {"type": "object", "properties": {
            "title": {"type": "string", "description": "<= 44 chars, crisp headline shown on the visual card or opening frame"},
            "beats": {"type": "array", "items": ANIM_BEAT, "minItems": 3, "maxItems": 6}},
            "required": ["title", "beats"],
            "description": "a self-explanatory visual explainer of THIS idea; mix beat kinds (metric, flow, compare, trace, timeline, plot, code, reveal)"},
        "hashtags": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 3},
    },
    "required": ["post", "code_snippet", "animation", "hashtags"],
}

CRITIC_SCHEMA = {
    "type": "object",
    "properties": {
        "scores": {"type": "object", "properties": {
            "hook": {"type": "number"}, "accuracy": {"type": "number"}, "specificity": {"type": "number"},
            "clarity": {"type": "number"}, "originality": {"type": "number"}, "brand_rules": {"type": "number"},
            "simplicity": {"type": "number", "description": "how clearly the complex mechanism is explained without unexplained jargon"},
            "topic_depth": {"type": "number", "description": "0-10: is the underlying concept genuinely complex, architectural, and substantive (8-10) rather than a basic task, intro syntax, or trivial toy arithmetic (0-5)?"}},
            "required": ["hook", "accuracy", "specificity", "clarity", "originality", "brand_rules", "simplicity", "topic_depth"]},
        "overall": {"type": "number", "description": "0-10; 8+ means publishable as-is"},
        "factual_errors": {"type": "array", "items": {"type": "string"},
                           "description": "statements that are wrong and would mislead a reader"},
        "blocking_issues": {"type": "array", "items": {"type": "string"},
                            "description": "problems that make it unpublishable: basic/toy topic lacking depth, unexplained jargon, broken/misleading code or visuals, weak hook, or brand-rule violations. Empty if publishable."},
        "polish": {"type": "array", "items": {"type": "string"},
                   "description": "at most 4 optional improvements, most valuable first"},
    },
    "required": ["scores", "overall", "factual_errors", "blocking_issues", "polish"],
}

YOUTUBE_SELF_EXPLANATORY_RULES = """Complex Engineering Breakdown & Self-Explanatory Visual Story Arc (CRITICAL—tackle a genuinely HARD AI/systems mechanism and make its mental model so clear even a non-technical person grasps how it works):
- NEVER replace a complex topic with a trivial basic task (never teach 'how to sum a list', 'how to add an invoice', or '1 box = 10, 2 boxes = 13'). Keep the REAL advanced mechanism (e.g., KV-Cache, Self-Attention, Speculative Decoding, Reciprocal Rank Fusion, Event Loop, Quantization, Idempotency) front and center, and demystify HOW it works in crisp plain English.
- Whenever you introduce a technical term, translate what it means in 4-7 plain words right away so both engineers and newcomers get an instant 'aha!' moment.
- Every scene.visual MUST include:
  1. `step_badge` (e.g. "1 · THE BOTTLENECK", "2 · MENTAL MODEL", "3 · UNDER THE HOOD", "4 · BENCHMARK IMPACT", "5 · ARCHITECT'S RULE")
  2. `note` (<= 56 chars crisp plain-English takeaway banner so muted viewers grasp the exact mechanism)
- Across the 5 scenes of a Short, you MUST use at least 3 DIFFERENT `visual.type` kinds from `["flow", "compare", "metric", "trace", "code", "timeline", "plot", "reveal"]`:
  - Scene 1: `compare` or `metric` or `timeline` — show the real systems/AI bottleneck (latency, memory explosion, hallucination, race condition) in concrete numbers.
  - Scene 2: `flow` or `compare` (`style="mapping"`) or `timeline` — reveal the core architectural mental model step by step so anyone sees *why* it works.
  - Scene 3: `code` (clean 4-6 line Python <= 30 chars/line showing the actual algorithm/mechanism with `output`) OR `trace` — prove the mechanism in real runnable Python.
  - Scene 4: `metric` or `compare` or `plot` — show the real quantitative gain (e.g., 4x smaller KV-cache, 2.5x lower latency, RRF rank jump).
  - Scene 5: `reveal` or `bullets` — state the sharp 1-sentence engineering takeaway rule."""


def short_prompt(les, feedback=None, previous=None):
    series_ctx = _series_context_block(les)
    human_voice_rule = (
        "HUMAN CONVERSATIONAL VOICE (CRITICAL — NEVER SOUND LIKE A ROBOT OR TEXTBOOK):\n"
        "- Speak like a friendly, sharp real-life mentor explaining something fascinating to a smart friend over coffee—warm, relaxed, genuine, with contractions ('it's', 'here's', 'don't', 'you've') and smooth transitions between scenes so the whole Short flows as ONE natural spoken story, NOT 5 disconnected flashcards.\n"
        "- NEVER open with the same repetitive catchphrase every video. Open `hook` (<= 16 words) directly with a relatable real-world moment or curiosity question any non-technical person immediately recognizes (zero jargon in the first sentence!).\n"
        "- NEVER speak raw code punctuation or math notation aloud in narration (ban 'O(n^2)', '__defaults__', '±2.7%', '(p-1)/(m+p-1)', '==', '!=', backticks). Say it in natural spoken English ('checking every pair against every other pair', 'plus or minus three percent', 'the built-in default slot').\n"
        "- NEVER say robotic filler like 'Running this snippet prints...' or 'Rule of thumb:' or 'Engineering rule:'. Tell the viewer what the visual MEANS in human words."
    )
    budget = "42-53 seconds spoken (MUST stay under 58s for YouTube Shorts), strictly 95-130 spoken words across hook + all scenes[].narration + cta (5 flowing story beats of ~16-22 words each)"
    if les.get("is_hf_space"):
        return f"""Write a warm, genuinely human-sounding YouTube Short ({budget})
explaining the real AI/engineering mechanism inside our live PyMasters app ({les['title']}) so a non-technical person follows effortlessly from the very first second.
{series_ctx}{human_voice_rule}
Start with the everyday problem this app solves (context first!), walk through the simple mental model in plain words, show the tiny runnable Python proof, and end with a warm human invitation to try the free interactive lab at pymasters.net.
The description MUST include BOTH the Hugging Face Space link ({les['space_url']}) AND {les['url']}.
Every number mentioned in spoken narration or shown in an output visual MUST match the exact output of the lesson code.
{YOUTUBE_SELF_EXPLANATORY_RULES}
{_fb(feedback, previous)}
COMPLEX ENGINEERING MATERIAL TO DEMYSTIFY:
{material_block(les)}"""
    if les.get("is_daily_trend"):
        return f"""Write a warm, genuinely human-sounding YouTube Short ({budget}) explaining today's
real-world topic in {les.get('pillar_label', 'AI Engineering')} ({les['title']}) so a non-technical person immediately understands WHY it matters before hearing a single technical term.
{series_ctx}{human_voice_rule}
Open with the human/business moment first, build a crystal-clear mental model, show the compact visual/code proof with exact output, and end warmly pointing to pymasters.net.
{YOUTUBE_SELF_EXPLANATORY_RULES}
{_fb(feedback, previous)}
COMPLEX ENGINEERING MATERIAL TO DEMYSTIFY:
{material_block(les)}"""
    return f"""Write a warm, genuinely human-sounding YouTube Short ({budget}) taking the core complex engineering/AI mechanism in this PyMasters lesson and explaining it so simply and naturally that a non-technical person has a real 'aha!' moment (NEVER reduce it to trivial toy arithmetic).
{series_ctx}{human_voice_rule}
Story arc: (1) Relatable context first -> (2) Simple everyday mental model BEFORE naming the jargon -> (3) Name the real mechanism + clean compact Python/visual proof -> (4) Concrete real-world impact -> (5) One memorable takeaway + natural sign-off mentioning pymasters.net.
{YOUTUBE_SELF_EXPLANATORY_RULES}
{_fb(feedback, previous)}
COMPLEX ENGINEERING MATERIAL TO DEMYSTIFY:
{material_block(les)}"""


def long_prompt(les, feedback=None, previous=None):
    return f"""Write a super clear, beginner-friendly 6-9 minute YouTube lesson structured as a warm, NotebookLM-style 2-host audio explainer ("Vaathiyaar:" and curious learner "Ananya:") that breaks down this PyMasters topic in simple terms so anyone—even with zero technical background—follows effortlessly from start to finish:
- STRICT WORD COUNT BUDGET (HARD GATE): Total spoken words across `hook` + every `chapters[].scenes[].narration` + `cta` MUST be between 950 and 1,350 words (the quality gate rejects drafts under 850 or over 1,500 words). Plan **6 chapters × 3 scenes = 18 scenes**, with **55–80 spoken words per scene** (2–4 substantive back-and-forth turns between Vaathiyaar and Ananya per scene—never 1-2 brief sentences), plus a ~40-word `hook` and ~30-word `cta`.
- Open `hook` warmly with: "Vaathiyaar: Vanakkam nanba and nanbis! ..." followed by Ananya asking the everyday question every beginner wonders about.
- Across `chapters[].scenes[].narration`, write natural, engaging 2-speaker lines prefixed with `Vaathiyaar:` and `Ananya:` (2–4 turns per scene, 55–80 words per scene) so Ananya asks the exact intuitive question on the viewer's mind and Vaathiyaar walks through the intuition, concrete numbers, and step-by-step mechanics over the visuals (no on-camera presenter is shown—the visuals carry the screen while the two voices guide the learner):
1. Open with a relatable everyday problem in plain English—zero jargon (`metric` / `compare` / `flow` visuals).
2. Build the visual mental model step by step using concrete real-world comparisons (`flow` / `compare` `style="mapping"` / `timeline`) so the viewer understands WHY and HOW it works before seeing code.
3. Introduce tiny, clean Python examples one small step at a time (`trace` / `code` with `output`; every code snippet must be valid Python <= 12 lines), translating every single keyword into plain English as if speaking to a first-time learner.
4. Show a common mistake vs. the simple fix (`compare` with `style="versus"`), and close `cta` with Vaathiyaar inviting listeners to practice interactively at pymasters.net.
Every scene.visual MUST include `step_badge` and a plain-English `note` banner so any frame is self-explanatory on mute, and each chapter must mix visual types (`flow`, `compare`, `metric`, `trace`, `code`, `plot`—for `plot`, `fn` must be a valid single Python expression in `x` using `math.*`, e.g. `1/(1+math.exp(-x))`).
{_fb(feedback, previous)}
LESSON MATERIAL (break down complexity and avoid unexplained jargon):
{material_block(les)}"""


BUSINESS_STYLES = {
    "micro_insight", "real_world_story", "plain_english_explainer", "mentor_qa",
    # Legacy aliases preserved for backward compatibility
    "business_story", "boardroom_explainer", "executive_playbook", "architecture_tradeoff",
}
TECH_STYLES = {
    "before_after_code", "myth_buster", "cheat_sheet", "visual_walkthrough",
    # Legacy aliases preserved for backward compatibility
    "tech_deep_dive", "myth_vs_benchmark", "production_code_audit", "first_principles_breakdown", "jargon",
}

LINKEDIN_SIMPLIFY_MANDATE = """Editorial Mission — SIMPLIFYING COMPLEX TOPICS LIKE A REAL HUMAN:
- Every post on the @PyMasters LinkedIn page takes ONE genuinely complex Python, AI, or systems concept and makes it click effortlessly for a busy human reader.
- CONTEXT FIRST: Always open with a real, concrete situation or question the reader immediately understands BEFORE introducing technical names or mechanics. If this post belongs to a Learning Series, weave in a natural 1-line bridge (e.g., "Part 2 of our How Modern AI Actually Works series —" or "Yesterday we looked at X. Today, the next piece:") so subscribers feel a clear learning arc.
- ZERO AI BOILERPLATE: Never copy robotic section labels ("Why It Sounds Complicated:", "Step 1 (The Bottleneck):", "In Plain English:", "Core Mechanism in One Sentence:", "One Simple Takeaway:"). Never recycle tired stock metaphors ("bank ledger", "airport fast-track lane", "warehouse shelf"). Write like a thoughtful human engineer who genuinely wants readers to understand.
- NATURAL CLOSING: End like a human—sometimes a genuine question for the comments, sometimes a quiet P.S., sometimes a natural mention of @PyMasters and the interactive lesson URL. Never paste the same corporate boilerplate sign-off."""

# 8 genuinely distinct human LinkedIn post formats with varied lengths, structures, openings, and media styles.
STYLE_BLUEPRINTS = {
    # --- TRACK A: PLAIN-ENGLISH HUMAN EXPLAINERS (NO CODE WALL IN POST TEXT; code_snippet = "") ---
    "micro_insight": """Format: Short, Punchy Micro-Insight (450-720 characters total — crisp, human, high-signal, NO code block; set `code_snippet` to `""`).
- Write 4-6 short, airy single-sentence or two-sentence lines separated by blank lines—the kind of sharp, thoughtful post a real senior engineer writes in 3 minutes between meetings.
- Line 1: A relatable real-world observation or surprising truth (zero jargon).
- Middle 3-4 lines: Explain the real underlying mechanism in crystal-clear everyday words using ONE fresh, original mental picture, then name the concept naturally.
- Final line: One sharp takeaway + a quiet, natural mention of @PyMasters and {url} (no corporate sales pitch).""",

    "real_world_story": """Format: First-Person Engineering Story (750-1,200 characters — warm narrative prose, ZERO bullet lists, NO code block; set `code_snippet` to `""`).
- Write like a real practitioner recounting a concrete moment where teams hit this exact problem (e.g., watching latency spike, debugging a silent bug, or seeing a demo break in production).
- Flow smoothly in 4-5 short, conversational paragraphs—no numbered lists, no bullet points, no section headers.
- Walk the reader naturally from the symptom -> why it happens under the hood in plain English -> what changed once the right mental model clicked.
- End with a genuine open question to readers plus a natural mention of @PyMasters ({url}).""",

    "plain_english_explainer": """Format: Context-First Mental Model + Animated Explainer (700-1,150 characters — clear human walkthrough paired with a looping visual, NO code block; set `code_snippet` to `""`).
- Open by setting clear everyday context (or bridging smoothly from the previous episode in the series) so even a non-engineer immediately sees why this concept matters.
- Introduce ONE fresh, intuitive everyday analogy specific to THIS topic, map it cleanly to the real technical concept, and highlight the key number or tradeoff from the material.
- Keep paragraphs short (2-3 lines max) and scannable without robotic headers.
- Invite readers to try the interactive visual lesson on @PyMasters ({url}).
- Animation beats: mix `flow`, `compare` (analogy vs real mechanism), `metric`, and `reveal`.""",

    "mentor_qa": """Format: Conversational Mentor Q&A (650-1,050 characters — human dialogue framing, NO code block; set `code_snippet` to `""`).
- Open with a genuine, realistic question a learner or teammate actually asks (e.g., "Someone asked me this week: '...'").
- Answer the way a patient, sharp mentor actually talks across a desk—warm, direct, plain English first, naming the technical mechanism only after the intuition is obvious.
- Close with one crisp rule they can remember tomorrow and a casual P.S. linking to @PyMasters ({url}).""",

    # --- TRACK B: HUMAN TECHNICAL SPOTLIGHTS (PLAIN ENGLISH FIRST + TINY RUNNABLE PYTHON PROOF INSIDE POST) ---
    "before_after_code": """Format: What You Expect vs. What Actually Happens + Tiny Python Proof (750-1,300 characters — runnable Python MUST appear verbatim inside `post` AND in `code_snippet`).
- Open with a subtle real-world bug or surprising behavior any Python/AI builder can picture immediately.
- Explain in 2-3 plain, jargon-free sentences *why* it happens under the hood BEFORE showing code.
- Show the compact 4-7 line self-contained Python 3.11 snippet right inside `post` (indented 4 spaces, NO triple backticks) and state its exact printed output in one plain sentence.
- End naturally with what to do instead, tagging @PyMasters and linking to {url}.
- Animation beats: pair `compare` or `flow` with `code`/`trace` (matching real stdout) and `reveal`.""",

    "myth_buster": """Format: Myth vs. Reality Reframe + Quick Proof (580-980 characters — punchy contrarian hook + tiny Python proof inside `post` AND `code_snippet`).
- Line 1: Call out a widely believed misconception in plain English ("Most people assume...").
- Explain simply why that assumption breaks in real systems, then prove the reality with a tiny 3-6 line runnable Python snippet included verbatim in `post` (indented 4 spaces, NO backticks) and its exact output.
- Close with a sharp 1-sentence mental rule + natural mention of @PyMasters ({url}).""",

    "cheat_sheet": """Format: Scannable Practitioner Field Guide (800-1,300 characters — concise decision guide + tiny runnable Python proof inside `post` AND `code_snippet`).
- Open with the practical engineering decision teams face (context first, zero jargon).
- Give 3 short, human-written takeaway lines (using simple `->` or `•` without robotic template titles) covering: how the mechanism works in plain English, where it genuinely shines, and the trap to avoid.
- Include a compact 4-6 line runnable Python 3.11 proof verbatim in `post` (indented 4 spaces, NO backticks) with its real output.
- Close naturally with @PyMasters and {url}.""",

    "visual_walkthrough": """Format: Visual-First Animated Concept Loop (480-820 characters — shorter caption that lets the animated visual teach, with compact runnable Python inside `post` AND `code_snippet`).
- Open with a crisp 1-sentence hook explaining what problem the animation below untangles.
- In 2 short plain-English paragraphs, tell the reader what to watch for in the animation and include a tiny 3-5 line runnable Python proof verbatim in `post` (indented 4 spaces, NO backticks) with its real output.
- Close with a brief invitation to explore it interactively with @PyMasters at {url}.
- Animation beats: rich visual story (`flow` -> `trace`/`code` -> `metric` -> `reveal`).""",

    # --- LEGACY STYLE ALIASES (mapped cleanly to human non-robotic guidelines) ---
    "business_story": """Format: Real-World Engineering Story in Plain English (750-1,200 characters, NO code block; set `code_snippet` to `""`).
- Open with a concrete operational situation anyone recognizes, explain the complex mechanism in warm human prose without robotic section headers, and close naturally with @PyMasters ({url}).""",
    "boardroom_explainer": """Format: 60-Second Executive Plain-English Explainer (650-1,050 characters, NO code block; set `code_snippet` to `""`).
- Open with a sharp counter-intuitive question, explain the concept in plain conversational English with real numbers from the material, and close naturally with @PyMasters ({url}).""",
    "executive_playbook": """Format: Old Way vs. Better Way Plain-English Comparison (700-1,150 characters, NO code block; set `code_snippet` to `""`).
- Contrast the naive approach against how the real mechanism works in clear human prose (no robotic headers), cite concrete impact, and close naturally with @PyMasters ({url}).""",
    "architecture_tradeoff": """Format: Practical Engineering Tradeoff Brief (700-1,150 characters, NO code block; set `code_snippet` to `""`).
- Open with a crisp real-world tradeoff, explain how it works, when it wins, and when to skip it in natural human language, and close with @PyMasters ({url}).""",
    "tech_deep_dive": """Format: Plain-English Deep Dive + Tiny Python Proof (750-1,300 characters; runnable Python 3.11 MUST appear verbatim inside `post` AND `code_snippet`).
- Open with relatable context, explain the mental model simply BEFORE showing a tiny 4-7 line Python snippet (indented 4 spaces, no backticks) and its exact output, then close naturally with @PyMasters ({url}).""",
    "myth_vs_benchmark": """Format: Technical Myth vs. Reality + Python Proof (650-1,100 characters; runnable Python 3.11 MUST appear verbatim inside `post` AND `code_snippet`).
- Name a common misconception in plain words, explain what actually happens, prove it with a tiny indented Python snippet and exact stdout, and close with @PyMasters ({url}).""",
    "production_code_audit": """Format: Subtle Production Bug Explained Simply + Clean Fix (750-1,250 characters; runnable Python 3.11 MUST appear verbatim inside `post` AND `code_snippet`).
- Spotlight a real hidden failure mode in plain words, explain why it happens, show the clean 4-7 line indented Python fix with exact output, and close with @PyMasters ({url}).""",
    "first_principles_breakdown": """Format: First-Principles Plain-English Breakdown + Python Proof (750-1,250 characters; runnable Python 3.11 MUST appear verbatim inside `post` AND `code_snippet`).
- Build cleanly from the real-world problem to the simple intuition to a tiny indented runnable Python proof with exact output (no robotic 'Step 1 (The Bottleneck):' headers), closing naturally with @PyMasters ({url}).""",
    "jargon": """Format: Complex Concept Distillation ("jargon, made simple"; 700-1,200 characters; runnable Python 3.11 inside `post` AND `code_snippet`).
- Open with relatable context, translate the intimidating term using ONE fresh everyday comparison, prove it with a tiny indented Python snippet and real output, and close naturally with @PyMasters ({url}).""",
}


def linkedin_prompt(les, feedback=None, previous=None, style="plain_english_explainer", sub_style=None):
    variety = sub_style if sub_style in STYLE_BLUEPRINTS else (style if style in STYLE_BLUEPRINTS else "plain_english_explainer")
    if les.get("is_thematic") or style == "thematic":
        return thematic_prompt(les, feedback, previous)
    if les.get("is_hf_space") or style == "hf_space":
        return _linkedin_hf_space_prompt(les, feedback, previous, variety=variety)
    if les.get("is_daily_trend") or style == "trend":
        return _linkedin_trend_prompt(les, feedback, previous, variety=variety)
    blueprint = STYLE_BLUEPRINTS.get(variety, STYLE_BLUEPRINTS["plain_english_explainer"]).format(url=les["url"])
    series_ctx = _series_context_block(les)
    return f"""Write a strictly professional, genuinely human-sounding LinkedIn post for the @PyMasters company page that SIMPLIFIES A COMPLEX TOPIC.
{series_ctx}{LINKEDIN_SIMPLIFY_MANDATE}
Follow this specific format so the feed feels genuinely varied and human-written (plain text; LinkedIn has no markdown; short scannable paragraphs; no emoji walls):
{blueprint}
Hard requirements:
- Include both @PyMasters and the lesson link {les['url']} naturally in the post text (do NOT paste a second duplicate `https://pymasters.net` right next to it—the lesson link already points to https://pymasters.net).
- If `code_snippet` is non-empty, that exact snippet MUST appear inside `post` (indented 4 spaces, no triple backticks)—never write "the snippet below" without including the code!
- Then exactly three relevant hashtags. Follow the character range specified in the format above (between 420 and 1,350 characters).
- Any code beat in `animation.beats` must be self-contained runnable Python whose `output` matches real execution.
- Make the visual beats self-explanatory on mute so a scrolling reader grasps the core idea in 5 seconds.
{_fb(feedback, previous)}
COMPLEX TOPIC MATERIAL TO SIMPLIFY:
{material_block(les)}"""


def thematic_prompt(les, feedback=None, previous=None, style="thematic", sub_style=None):
    return f"""Write our weekly "Thematic Analysis Research Brief" LinkedIn post for the @PyMasters company page:
"{les['title']}"
This weekly research post synthesizes the underlying business and engineering theme connecting AI in Finance, AI in Risk,
AI in Consumer Cards & Banking, AI Around the World, and AI Key Concepts—written so both C-suite/risk leaders and senior
engineers immediately grasp the strategic thesis and its technical proof.
Structure (plain text; LinkedIn has no markdown; authoritative research voice; no emoji walls):
1. Research Thesis Headline (first line, <= 115 chars): state the cross-industry thesis uniting finance, risk, banking, and AI systems this week.
2. Business & Cross-Pillar Synthesis (2-3 crisp sentences in plain terms): explain why this theme matters for capital, customer trust, and latency across banking, risk, and global AI.
3. Executable Quantitative Proof: a short, complete Python 3.11 snippet (indented 4 spaces, 4-8 lines) from the material and one sentence citing its exact printed output in plain terms.
4. Strategic Mandate & @PyMasters Link: state what business and engineering leaders should audit this week, tag @PyMasters, and link to {les['url']}
Then exactly three relevant hashtags. Length 950-1350 characters in total.
Any code beat in `animation.beats` must be self-contained runnable Python whose `output` matches real execution.
{_fb(feedback, previous)}
LESSON MATERIAL:
{material_block(les)}"""


def _linkedin_trend_prompt(les, feedback=None, previous=None, variety="business_story"):
    blueprint = STYLE_BLUEPRINTS.get(variety, STYLE_BLUEPRINTS["business_story"]).format(url=les["url"])
    return f"""Write a strictly professional LinkedIn post for the @PyMasters company page that SIMPLIFIES A COMPLEX TOPIC from today's live trending signal in {les.get('pillar_label', 'AI Engineering')}:
"{les['title']}" (live signal: {les.get('live_headline', '')}).
{LINKEDIN_SIMPLIFY_MANDATE}
Follow the assigned format below (plain text; LinkedIn has no markdown; short paragraphs; no emoji walls):
{blueprint}
Hard requirements:
- Explicitly state how @PyMasters helps professionals and engineering/quant teams master this capability on {les['url']}.
- Include both @PyMasters and {les['url']} in the post text.
- Then exactly three relevant hashtags. Length 850-1300 characters in total.
- Any code beat in `animation.beats` must be self-contained runnable Python whose `output` matches real execution.
{_fb(feedback, previous)}
COMPLEX TOPIC MATERIAL TO SIMPLIFY:
{material_block(les)}"""


def _linkedin_hf_space_prompt(les, feedback=None, previous=None, variety="boardroom_explainer"):
    blueprint = STYLE_BLUEPRINTS.get(variety, STYLE_BLUEPRINTS["boardroom_explainer"]).format(url=les["url"])
    return f"""Write a strictly professional LinkedIn post for the @PyMasters company page showcasing our live Hugging Face Space ({les['title']}) by SIMPLIFYING THE COMPLEX TOPIC behind it.
{LINKEDIN_SIMPLIFY_MANDATE}
Follow the assigned format below (plain text; LinkedIn has no markdown; short paragraphs; no emoji walls):
{blueprint}
Hard requirements:
- You MUST include @PyMasters AND BOTH links verbatim in the post text:
  - Live Hugging Face App: {les.get('space_url', '')}
  - Interactive platform: {les['url']}
- Then exactly three relevant hashtags. Length 850-1300 characters in total.
- Any code beat in `animation.beats` must be self-contained runnable Python whose `output` matches real execution.
- The animation must visualise the Space's value and mechanism step by step (`metric`, `flow`, `compare`, `trace`, `code`, `reveal`).
{_fb(feedback, previous)}
COMPLEX TOPIC MATERIAL TO SIMPLIFY:
{material_block(les)}"""


def _video_rule(kind: str) -> str:
    label = "YouTube Short" if kind == "short" else "YouTube tutorial"
    return (
        f"This is a {label} whose mission is DEMYSTIFYING AI, PYTHON & ALGORITHMS SO CLEARLY THAT A 5TH GRADER OR LAYMAN GETS IT IMMEDIATELY: "
        "1) Foundational topics (What is a Model?, Model vs. LLM, Open vs. Closed Models, Tokenization, How Prompts Work, RAG, What is an Algorithm?) ARE core high-value subjects—score `scores.topic_depth` >= 8 whenever the draft genuinely teaches the real concept clearly (only penalize empty fluff or clickbait). "
        "2) Score `scores.simplicity` < 7.5 and add a `blocking_issues` entry if it drops viewers cold into jargon without an everyday 5th-grade picture first, OR sounds like a robotic textbook ('Running this snippet prints...', 'Rule of thumb:', raw formulas like 'O(n^2)' spoken aloud). "
        "Every visual must be self-explanatory on mute with `step_badge` and `note` banners, and `cta`/`description` must point to https://pymasters.net."
    )


def _linkedin_rule(draft: dict) -> str:
    variety = draft.get("format_variety") or draft.get("style") or ""
    is_biz = variety in BUSINESS_STYLES
    simplify_rule = (
        "CRITICAL EDITORIAL MANDATE — SIMPLIFYING COMPLEX TOPICS SO A 5TH GRADER OR LAYMAN GETS IT LIKE A REAL HUMAN: "
        "Every LinkedIn post on the @PyMasters page must start with a relatable everyday picture (never dropping the reader cold into jargon), "
        "explain the real AI/Python/algorithm concept in warm, crystal-clear human English so a complete layman grasps it on the first read. "
        "Foundational topics (What is a Model?, Model vs. LLM, Open vs. Closed, Tokenization, Prompts, RAG, Algorithms from scratch) are high-value—score `topic_depth` >= 8 when the explanation is genuinely clear and accurate. "
        "Penalise `scores.simplicity` (below 7.5) and add a `blocking_issues` entry if: (a) technical jargon/math is dropped without an everyday picture first, (b) it reads like a stiff "
        "AI template with robotic section headers ('Why It Sounds Complicated:', 'Step 1 (The Bottleneck):', 'In Plain English:'), or "
        "(c) it recycles tired stock analogies ('bank ledger', 'airport fast-track lane', 'warehouse shelf'). "
    )
    if is_biz:
        base = simplify_rule + (
            "This post is in our BUSINESS AUDIENCE (Simple Terms) track: demand strictly professional, jargon-free "
            "plain-English explanation that executives, product leaders, and non-technical readers understand immediately, "
            "backed by real numbers from the material, a link to https://pymasters.net, and a @PyMasters mention "
            "(no raw Python code block is required in the post text). "
        )
    else:
        base = simplify_rule + (
            "This post is in our TECHNICAL AUDIENCE track: demand a strictly professional yet simple, crystal-clear teaching voice "
            "that explains the complex mechanism in plain English BEFORE/AROUND the code, a link to https://pymasters.net, "
            "a @PyMasters mention, and runnable Python 3.11 code whose output matches the post. "
        )
    if draft.get("style") == "thematic":
        return base + ("For Weekly Thematic Analysis Research posts, demand a clear cross-domain synthesis connecting "
                       "AI in Finance, AI in Risk, AI in Consumer Cards & Banking, AI Around the World, and AI Key Concepts "
                       "in simple plain English, backed by verified Python code and a clear link to @PyMasters (https://pymasters.net).")
    if draft.get("style") == "hf_space":
        return base + ("For LinkedIn Hugging Face Space showcase posts, demand that the post includes both the Hugging Face "
                       "Space URL and https://pymasters.net, explains what the tool does simply, and has an animation spec that visualises the Space clearly.")
    if draft.get("style") == "trend":
        return base + ("For LinkedIn Live Trending Topic posts (AI in Finance, AI in Risk, AI in Consumer Cards & Banking, "
                       "AI Around the World, or AI Key Concepts), demand a catchy yet simple hook grounded in plain everyday terms "
                       "and a clear explanation of how @PyMasters (https://pymasters.net) helps anyone learn this capability.")
    return base + ("Demand that the post follows its assigned editorial format cleanly and that the animation spec is self-explanatory.")


def critic_prompt(kind: str, draft: dict, les: dict) -> str:
    d = {k: v for k, v in draft.items() if not k.startswith("_")}
    real = draft.get("_real_outputs") or {}
    track_rule = _video_rule(kind) if kind in ("short", "long") else _linkedin_rule(draft)
    return f"""You are the strict editor of the PyMasters channel. Score this {kind} draft 0-10 on each criterion and overall.
Calibration: 10 = exceptional—complex idea broken down so clearly that even a completely non-technical viewer gets it immediately;
8 = strong, crystal-clear, engaging and publishable unchanged; 6 = competent but too technical or forgettable; 4 = confusing, jargon-heavy, or flawed.
Do not deduct for nitpicks a reasonable viewer would not raise. Check every factual claim and every line of code against the lesson material.
Put a statement in factual_errors ONLY if it is actually wrong (would mislead a viewer). blocking_issues are what truly prevents publishing:
unexplained jargon or complex wording a non-technical viewer cannot follow, broken code/visuals, weak hooks, or brand-rule violations. {track_rule}
BRAND RULES:
{BRAND}
DRAFT:
{json.dumps(d, ensure_ascii=False, indent=1)}
ACTUAL OUTPUT OF THE DRAFT'S CODE (executed with Python 3.11; trust this over your own estimates):
{json.dumps(real, ensure_ascii=False, indent=1)}
LESSON MATERIAL:
{material_block(les)}"""


def _fb(feedback, previous=None):
    if not feedback:
        return ""
    out = "\nTHE EDITOR SENT YOUR PREVIOUS DRAFT BACK. Revise it (keep what works, fix every point; do not start over " \
          "unless the editor says the core idea fails). Make the language flow naturally; avoid choppy fragments.\n" \
          "Editor notes:\n- " + "\n- ".join(feedback) + "\n"
    if previous:
        out += "PREVIOUS DRAFT:\n" + json.dumps({k: v for k, v in previous.items() if not k.startswith("_")},
                                                ensure_ascii=False)[:12000] + "\n"
        if previous.get("_real_outputs"):
            out += "WHAT YOUR CODE ACTUALLY PRINTS (executed; any numbers you state must match this):\n" + \
                   json.dumps(previous["_real_outputs"], ensure_ascii=False)[:3000] + "\n"
    return out
