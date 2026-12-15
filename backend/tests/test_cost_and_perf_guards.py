"""Regression tests for cost-effectiveness, caching, and zero-write idle scheduler."""

import os
import sqlite3
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_litestream_configs_match_checkpoint_and_sync_intervals():
    """Litestream's default 1m checkpoint creates ~30 WAL files per 30m sync (~43k GCS Class A ops/mo)."""
    for rel in ("litestream.yml", "infra/gce/litestream.yml"):
        txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "checkpoint-interval: 30m" in txt, f"{rel} missing checkpoint-interval: 30m"
        assert "sync-interval: 30m" in txt, f"{rel} missing sync-interval: 30m"
        assert "retention-check-interval: 720h" in txt, f"{rel} missing retention-check-interval: 720h"


def test_gce_compose_prefers_free_ollama_before_paid_gemini():
    txt = (REPO_ROOT / "infra/gce/docker-compose.yml").read_text(encoding="utf-8")
    assert "VAATHIYAAR_PROVIDERS: ollama+gemini" in txt


def test_scheduler_idle_tick_performs_zero_sqlite_writes(tmp_path, monkeypatch):
    from jobs import scheduler

    db = tmp_path / "sched.db"
    calls = []
    monkeypatch.setattr(
        scheduler,
        "JOBS",
        {"demo": {"every": "daily", "at_utc": "00:00", "run": lambda p: calls.append(p) or {"ok": True}}},
    )
    now = datetime(2026, 12, 16, 1, 0)
    assert scheduler.tick(str(db), now=now) == ["demo"]
    assert len(calls) == 1

    # Record SQLite's persistent file change counter (bytes 24..28 in header)
    conn = sqlite3.connect(str(db))
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    before_bytes = db.read_bytes()[24:28]

    # Second tick in same window must be purely read-only (no INSERT OR IGNORE write txn)
    assert scheduler.tick(str(db), now=now) == []
    assert len(calls) == 1
    after_bytes = db.read_bytes()[24:28]
    assert before_bytes == after_bytes


def test_semantic_query_embedding_is_cached():
    from semantic.store import SemanticIndex

    idx = SemanticIndex()
    embed_calls = []

    class _CountingEmbedder:
        def embed(self, texts):
            import numpy as np
            embed_calls.extend(texts)
            return np.ones((len(texts), 4), dtype=np.float32)

    idx._embedder = _CountingEmbedder()
    v1 = idx._embed_query("For Loops")
    v2 = idx._embed_query("  for   loops ")
    assert len(embed_calls) == 1
    assert (v1 == v2).all()


def test_public_classroom_endpoints_emit_edge_cache_headers(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "cache_test.db"))
    from main import app
    client = TestClient(app)

    r_list = client.get("/api/classroom/lessons")
    assert r_list.status_code == 200
    assert "public" in r_list.headers.get("cache-control", "")
    assert "Authorization" in r_list.headers.get("vary", "")

    r_one = client.get("/api/classroom/lesson/variables_intro")
    assert r_one.status_code == 200
    assert "public" in r_one.headers.get("cache-control", "")
    assert "Authorization" in r_one.headers.get("vary", "")

    # Authenticated requests must NOT be marked public-cacheable
    r_auth = client.get("/api/classroom/lessons", headers={"Authorization": "Bearer fake-token"})
    assert "public" not in r_auth.headers.get("cache-control", "")
