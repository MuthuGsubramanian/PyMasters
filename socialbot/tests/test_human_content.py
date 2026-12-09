"""Tests for progressive learning series, human-like writing rules, LinkedIn format/media variance, and natural TTS."""
from pathlib import Path

from socialbot import briefs, config, pipeline, quality, sources, tts
from socialbot.publish import linkedin
from socialbot.render import video


class _MemStore:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def items(self, status=None, kind=None, limit=100):
        out = [r for r in self.rows if (status is None or r.get("status") == status) and (kind is None or r.get("kind") == kind)]
        return out[:limit]

    def recently_used_sources(self, days=18, rejected_days=14):
        return {(r["source_key"], r["kind"]) for r in self.rows if r.get("status") not in ("failed",)}

    def recent_topics(self, limit=60):
        return [r["topic"] for r in self.rows if r.get("status") not in ("rejected", "failed")][:limit]


def test_sources_pick_advances_sequentially_through_learning_series(monkeypatch):
    mem = _MemStore()
    monkeypatch.setattr(sources, "store", mem)
    picks = sources.pick("linkedin", n=4)
    assert len(picks) == 4
    # Starts from first-principles layman AI basics: What is a Model -> Model vs LLM -> Open vs Closed -> Tokenization
    assert [p["key"] for p in picks] == [
        "foundation:what_is_an_ai_model",
        "foundation:model_vs_llm",
        "foundation:open_vs_closed_models",
        "foundation:tokenization_for_kids",
    ]
    s0, s1, s2, s3 = (p["series"] for p in picks)
    assert s0["id"] == s1["id"] == s2["id"] == s3["id"] == "ai_from_zero"
    assert (s0["part_num"], s1["part_num"], s2["part_num"], s3["part_num"]) == (1, 2, 3, 4)
    assert s1["prev_topic"] == picks[0]["title"]
    assert s2["prev_topic"] == picks[1]["title"]


def test_all_foundational_topics_have_runnable_python_code():
    cands = sources.foundational_candidates()
    assert len(cands) == 28
    for c in cands:
        assert c["is_foundational"] is True
        assert c["code_blocks"], f"missing code block in {c['key']}"
        for code in c["code_blocks"]:
            ok, out, err = quality.run_snippet(code)
            assert ok, f"{c['key']} failed: {err}"
            assert out.strip()


def test_quality_rejects_robotic_ai_boilerplate_headers_and_stock_cliches():
    for bad_phrase in (
        "Why It Sounds Complicated (The Old Mental Model):",
        "Step 1 (The Bottleneck):",
        "Core Mechanism in One Sentence:",
        "like an airport fast-track lane",
        "like a bank teller ledger",
    ):
        draft = {
            "style": "plain_english_explainer",
            "format_variety": "plain_english_explainer",
            "post": f"Here is context. {bad_phrase} " + ("Plain explanation about how caching avoids recomputing earlier tokens. " * 10) + " @PyMasters https://pymasters.net",
            "code_snippet": "",
            "hashtags": ["#AI", "#Python", "#Learning"],
            "animation": {"title": "Clear Caching", "beats": [{"kind": "reveal", "caption": "ok", "big": "Cache", "sub": "Fast"}]},
        }
        errs = quality.hard_checks("linkedin", draft)
        assert errs, f"expected robotic boilerplate to be rejected: {bad_phrase}"


def test_sanitize_linkedin_draft_inserts_missing_code_snippet_into_post():
    draft = {
        "style": "before_after_code",
        "format_variety": "before_after_code",
        "post": (
            "You call a helper function twice expecting two clean lists, and somehow the second call still carries items from the first.\n\n"
            "This catches almost every Python developer at least once. When Python defines a function, it evaluates default argument values "
            "once at definition time—not on every call. So a default empty list lives inside the function object itself and gets reused every time.\n\n"
            "The snippet below shows how both calls end up mutating the exact same list, and why defaulting to None avoids the trap completely.\n\n"
            "Try the interactive walkthrough with @PyMasters at https://pymasters.net/dashboard/classroom/mutability_and_aliasing"
        ),
        "code_snippet": "def add(x, buf=[]):\n    buf.append(x)\n    return buf\nprint(add(1), add(2))",
        "hashtags": ["#Python", "#CleanCode", "#Engineering"],
        "animation": {"title": "Mutable Defaults", "beats": [{"kind": "reveal", "caption": "Shared state", "big": "Use None", "sub": "Fresh list each call"}]},
    }
    pipeline._sanitize_linkedin_draft(draft, {"url": "https://pymasters.net/dashboard/classroom/mutability_and_aliasing"})
    assert "def add(x, buf=[]):" in draft["post"]
    assert not quality.hard_checks("linkedin", draft)


def test_linkedin_supports_text_only_static_card_and_gif_media_variance(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(linkedin, "_upload_image", lambda path: calls.append(("upload_image", path)) or "urn:li:image:99")
    monkeypatch.setattr(linkedin, "_post", lambda text, urn, title="": calls.append(("post", urn)) or "urn:li:share:99")
    monkeypatch.setattr(linkedin, "active_profile", lambda: "org")

    base_draft = {
        "post": "Short human insight on @PyMasters https://pymasters.net",
        "hashtags": ["#Python", "#AI", "#PyMasters"],
        "animation": {
            "title": "Embeddings Simply",
            "beats": [{"kind": "metric", "caption": "Meaning as coordinates", "metrics": [{"label": "DIMS", "value": "384"}]}],
        },
    }

    # 1. Text-only human post
    res_txt = linkedin.publish({"topic": "Embeddings", "draft": {**base_draft, "media_mode": "text_only"}, "media": {"media_mode": "text_only"}})
    assert res_txt["media"] == "text_only"
    assert ("post", None) in calls

    # 2. Static infographic PNG card
    card_media = video.render_static_card(base_draft["animation"], tmp_path, domain_label="How Modern AI Actually Works · Part 1/6")
    assert card_media["media_mode"] == "static_card"
    assert Path(card_media["image"]).is_file()
    res_img = linkedin.publish({"topic": "Embeddings", "draft": {**base_draft, "media_mode": "static_card"}, "media": card_media})
    assert res_img["media"] == "image"
    assert ("upload_image", card_media["image"]) in calls


def test_speakable_eliminates_robotic_math_and_code_symbols():
    raw = "Naive search runs in O(n²) with ±2.7% error, checking __defaults__ via a == b and 5× faster KV-Cache on 10-K filings -> pymasters.net"
    spoken = tts.speakable(raw)
    assert "O(n" not in spoken
    assert "±" not in spoken
    assert "__" not in spoken
    assert "==" not in spoken
    assert "->" not in spoken
    assert "quadratic time" in spoken
    assert "plus or minus" in spoken
    assert "K V cache" in spoken
    assert "pymasters dot net" in spoken


def test_sanitize_preserves_python_exponentiation_operator_in_indented_code():
    draft = {
        "style": "before_after_code",
        "format_variety": "before_after_code",
        "post": (
            "Here is **bold** prose explaining Euclidean distance in plain English so readers understand how K-Nearest Neighbors "
            "measures closeness between data points without guessing.\n\n"
            "    d = lambda p: (p[0] - 1.5)**2 + (p[1] - 1.5)**2\n"
            "    print(round(d((0, 0)), 2))\n\n"
            "Running this snippet prints 4.5, showing the squared distance cleanly. "
            + ("Understanding distance scaling keeps your neighbor search honest even as feature ranges shift. " * 4)
            + "Explore @PyMasters at https://pymasters.net/dashboard/classroom/knn"
        ),
        "code_snippet": "d = lambda p: (p[0] - 1.5)**2 + (p[1] - 1.5)**2\nprint(round(d((0, 0)), 2))",
        "hashtags": ["#Python", "#ML", "#PyMasters"],
        "animation": {"title": "KNN Distance", "beats": [{"kind": "reveal", "caption": "ok", "big": "4.5", "sub": "Squared distance"}]},
    }
    pipeline._sanitize_linkedin_draft(draft, {"url": "https://pymasters.net/dashboard/classroom/knn"})
    assert "**bold**" not in draft["post"]
    assert "(p[0] - 1.5)**2 + (p[1] - 1.5)**2" in draft["post"]
    assert quality.hard_checks("linkedin", draft) == []


def test_linkedin_styles_cover_all_three_media_modes_and_short_default_is_human_voice():
    modes = {config.LINKEDIN_STYLE_MEDIA[s] for s in config.LINKEDIN_STYLES}
    assert modes == {"text_only", "static_card", "gif"}
    # Varied lengths: micro_insight allows crisp 450-char human posts
    short_post = {
        "style": "micro_insight",
        "format_variety": "micro_insight",
        "post": "A" * 440 + " @PyMasters https://pymasters.net",
        "code_snippet": "",
        "hashtags": ["#AI", "#Python", "#Learning"],
        "animation": {"title": "Simple Idea", "beats": [{"kind": "reveal", "caption": "ok", "big": "Simple", "sub": "Clear"}]},
    }
    assert quality.hard_checks("linkedin", short_post) == []
    assert config.SHORT_LIVE_INFLUENCER is False
    # All default YouTube Short & Long neural voices use Indian English (en-IN) accent
    assert all(v.startswith("en-IN-") for v in config.EDGE_SHORT_VOICES)
    assert all(v.startswith("en-IN-") for _, v in config.EDGE_LONG_SPEAKERS)


def test_linkedin_tags_muthu_subramanian_and_supports_member_auto_like(monkeypatch, tmp_path):
    txt = linkedin.little_text("Simple AI insight on @PyMasters https://pymasters.net", ["#AI", "#Python", "#Learning"])
    assert "@[PyMasters](urn:li:organization:113061910)" in txt
    assert "@[Muthu Subramanian](urn:li:person:GaJJdjkj-1)" in txt

    # When Muthu Subramanian is already mentioned in text, it converts in-place without duplicating
    txt2 = linkedin.little_text("Shared with @Muthu Subramanian and @PyMasters https://pymasters.net", ["#AI"])
    assert txt2.count("urn:li:person:GaJJdjkj-1") == 1

    # Member auto-like sends POST /rest/reactions with reactionType=LIKE when member token exists
    fake_tok = tmp_path / "linkedin_member_token.json"
    fake_tok.write_text('{"access_token":"tok","expires_at":9999999999,"person_urn":"urn:li:person:GaJJdjkj-1"}')
    monkeypatch.setitem(linkedin.PROFILES["member"], "token", fake_tok)

    seen = []
    class FakeResp:
        status_code = 201
        text = ""
    monkeypatch.setattr(linkedin.requests, "post", lambda url, headers=None, json=None, timeout=30: seen.append((url, json)) or FakeResp())
    assert linkedin.like_as_member("urn:li:share:12345") is True
    assert seen and seen[0][0].endswith("/reactions")
    assert seen[0][1] == {"actor": "urn:li:person:GaJJdjkj-1", "object": "urn:li:share:12345", "reactionType": "LIKE"}
