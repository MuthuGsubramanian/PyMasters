"""Tests for resilient multi-provider LLM fallback, LinkedIn draft sanitization, and failure-storm prevention."""
import json
import subprocess
from unittest.mock import MagicMock

from socialbot import llm, pipeline, quality, scheduler, store


def test_ollama_cooldown_distinguishes_session_vs_weekly():
    assert llm._ollama_cooldown_seconds('{"error":{"message":"reached your session usage limit"}}') == 25 * 60
    assert llm._ollama_cooldown_seconds('{"error":{"message":"reached your weekly usage limit"}}') == 3 * 3600
    assert llm._ollama_cooldown_seconds('{"error":{"message":"too many requests"}}') == 45 * 60


def test_ollama_model_order_prefers_critic_model_for_low_effort(monkeypatch):
    monkeypatch.setattr(llm, "OLLAMA_MODELS", ["gpt-oss:120b", "gemma4:31b", "gpt-oss:20b"])
    monkeypatch.setattr(llm, "OLLAMA_CRITIC_MODEL", "gemma4:31b")
    assert llm._ollama_model_order("medium") == ["gpt-oss:120b", "gemma4:31b", "gpt-oss:20b"]
    assert llm._ollama_model_order("low") == ["gemma4:31b", "gpt-oss:120b", "gpt-oss:20b"]


def test_ask_json_fails_over_from_ollama_429_to_agy_and_cleans_conversation(monkeypatch, tmp_path):
    cooldowns = {}
    monkeypatch.setattr(llm, "PROVIDERS", ["ollama", "agy"])
    monkeypatch.setenv("OLLAMA_API_KEY", "test-key")
    monkeypatch.setattr(llm, "_in_cooldown", lambda name: name in cooldowns)
    monkeypatch.setattr(llm, "_set_cooldown", lambda name, seconds=0: cooldowns.__setitem__(name, seconds))
    monkeypatch.setattr(llm, "_find_agy_bin", lambda: "/usr/local/bin/agy")

    resp_429 = MagicMock(status_code=429, ok=False, text='{"error":{"message":"reached your session usage limit"}}')
    monkeypatch.setattr(llm.requests, "post", lambda *a, **kw: resp_429)

    cleaned = []
    def fake_run(cmd, **kw):
        if "conversations" in cmd:
            cleaned.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        payload = {
            "conversation_id": "conv-123",
            "status": "SUCCESS",
            "structured_output": {"ok": True, "title": "Speculative Decoding"},
        }
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(llm.subprocess, "run", fake_run)
    schema = {"type": "object", "required": ["ok", "title"], "properties": {"ok": {"type": "boolean"}, "title": {"type": "string"}}}
    out = llm.ask_json("write", schema, system="sys", effort="medium")
    assert out["ok"] is True
    assert out["title"] == "Speculative Decoding"
    assert out["_cost_usd"] == 0.0
    assert cooldowns["ollama"] == 25 * 60
    assert any("conv-123" in c for c in cleaned)


def test_sanitize_linkedin_draft_strips_markdown_and_passes_hard_checks():
    raw_post = (
        "# Why KV-Cache Memory Explodes\n\n"
        "**Attention** caches every past key and value tensor across every transformer layer. "
        + ("In long-context serving, memory bandwidth dominates latency far earlier than raw FLOPs. " * 10)
        + "\n```python\ncache_gb = 2 * layers * seq_len * dim * 2 / 1e9\n```"
    )
    draft = {
        "style": "tech_deep_dive",
        "format_variety": "tech_deep_dive",
        "post": raw_post,
        "code_snippet": "layers, seq, dim = 32, 8192, 4096\nprint(round(2 * layers * seq * dim * 2 / 1e9, 2))",
        "hashtags": ["#AI", "#LLM", "#Python", "#ExtraTag"],
        "animation": {"title": "KV Cache Scaling", "beats": [{"kind": "reveal", "caption": "Memory bound", "big": "4.29 GB", "sub": "Per 8K sequence"}]},
    }
    pipeline._sanitize_linkedin_draft(draft, {"title": "KV Cache"})
    assert "**" not in draft["post"]
    assert "```" not in draft["post"]
    assert not draft["post"].startswith("# ")
    assert "https://pymasters.net" in draft["post"]
    assert "@PyMasters" in draft["post"]
    assert len(draft["hashtags"]) == 3
    assert quality.hard_checks("linkedin", draft) == []


def test_produce_ahead_stops_immediately_on_llm_outage(monkeypatch):
    monkeypatch.setattr(llm, "any_provider_available", lambda: True)
    monkeypatch.setattr(scheduler, "assign_slots", lambda: None)
    monkeypatch.setattr(scheduler, "upcoming_slots", lambda kind, days=14: [
        "2026-12-08T06:30:00+00:00",
        "2026-12-08T07:30:00+00:00",
        "2026-12-08T08:30:00+00:00",
    ])
    monkeypatch.setattr(store, "items", lambda **kw: [])

    calls = []
    def fake_produce(kind):
        calls.append(kind)
        return 999

    monkeypatch.setattr(pipeline, "produce", fake_produce)
    monkeypatch.setattr(store, "get_item", lambda item_id: {
        "id": item_id,
        "status": "failed",
        "error": "ollama: 429; agy: quota",
    })

    scheduler.produce_ahead(ahead=3, kinds=("linkedin", "short"))
    assert calls == ["linkedin"]


def test_produce_ahead_skips_completely_when_no_provider_available(monkeypatch):
    monkeypatch.setattr(llm, "any_provider_available", lambda: False)
    monkeypatch.setattr(scheduler, "assign_slots", lambda: None)
    calls = []
    monkeypatch.setattr(pipeline, "produce", lambda kind: calls.append(kind) or 1)
    scheduler.produce_ahead(ahead=3, kinds=("linkedin",))
    assert calls == []
