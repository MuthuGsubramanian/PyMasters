"""Source material: real PyMasters lessons (explanations, tables, runnable code, practice tasks).

The old pipeline fed the writer one trending item a day whose 'description' was often just a tag
list, so scripts had nothing concrete to explain. Every piece of content here is built from a full
lesson, and links back to it."""
import glob
import json
import random
import re
from datetime import date

from socialbot import config, store

# Unified editorial mission across YouTube Shorts, YouTube Longs, and LinkedIn:
# ALWAYS select genuinely complex, substantive AI, ML, Python internals, concurrency, distributed systems,
# and algorithmic architecture topics — NEVER elementary syntax or basic intro tasks — and break them down clearly.
COMPLEX_TOPIC_TRACK_WEIGHT = {
    "transformers_scratch": 4.8, "ai_engineering": 4.6, "python_internals": 4.5,
    "async_concurrency": 4.4, "performance_optimization": 4.2, "deep_learning_complete": 4.0,
    "ai_agents": 4.0, "deep_learning": 3.8, "frontier_ai_platforms": 3.6,
    "cross_cloud_architecture": 3.4, "machine_learning": 3.4, "dsa": 3.2,
    "gcp_vertex_ai": 3.0, "aws_enterprise": 3.0, "azure_ai_foundry": 3.0,
    "azure_enterprise": 2.8, "trending_ai": 3.2, "debugging_mastery": 2.6,
    "functional_python": 2.6, "python_modern": 2.4, "testing_devops": 2.2,
    "ai_ml_foundations": 1.8, "python_intermediate": 1.8, "regex_mastery": 1.8,
    "error_handling": 1.2, "web_development": 1.2, "working_with_data": 0.6,
    "ai_fundamentals": 0.4, "vibe_coding": 0.15, "fun_automation": 0.10,
    "python_fundamentals": 0.05,
}
TRACK_WEIGHT = COMPLEX_TOPIC_TRACK_WEIGHT
LINKEDIN_COMPLEX_TRACK_WEIGHT = COMPLEX_TOPIC_TRACK_WEIGHT
COMPLEX_DIFFICULTY_MULTIPLIER = {
    "advanced": 2.6,
    "intermediate": 1.8,
    "": 1.2,
    "beginner": 0.04,
}
LINKEDIN_DIFFICULTY_MULTIPLIER = COMPLEX_DIFFICULTY_MULTIPLIER
BASIC_INTRO_TRACKS = {"python_fundamentals", "fun_automation", "vibe_coding"}

DOMAIN_LABELS = {
    "python": "Python Architecture & Internals",
    "ai": "AI Engineering & Agent Systems",
    "data_science": "Data Science & Statistical Systems",
    "machine_learning": "Machine Learning & Predictive Modeling",
    "deep_learning": "Deep Learning & Neural Architectures",
    "algorithms": "Algorithms & Optimization",
    "data_structures": "Data Structures & Memory Indexing",
    "fintech": "FinTech, Quant Risk & Payment Systems",
}

_FINTECH_RE = re.compile(
    r"\b(fintech|finance|financial|portfolio|volatility|sharpe|drawdown|credit\s*risk|pd|lgd|ead|cvar|"
    r"fraud|payment|card|banking|ledger|idempoten|settlement|treasury|reconcil|basel|arbitrage|pricing)\b",
    re.I,
)
_DS_STRUCT_RE = re.compile(
    r"\b(heap|priority\s*queue|trie|b-?tree|binary\s*tree|bst|avl|graph\s*adj|hash\s*table|hash\s*map|dict\s*internals|"
    r"linked\s*list|stack|deque|ring\s*buffer|bloom\s*filter|lru|disjoint\s*set|union-?find|segment\s*tree|hnsw|vector\s*index)\b",
    re.I,
)
_ALGO_RE = re.compile(
    r"\b(algorithm|dynamic\s*programming|memoiz|dijkstra|a-?star|bellman|bfs|dfs|topological|binary\s*search|"
    r"sliding\s*window|two\s*pointer|greedy|backtrack|divide\s*and\s*conquer|quicksort|mergesort|kruskal|"
    r"consensus|raft|token\s*bucket|rate\s*limit|reciprocal\s*rank|big-?o)\b",
    re.I,
)
_DATA_SCI_RE = re.compile(
    r"\b(data\s*science|pandas|dataframe|polars|parquet|duckdb|eda|imputation|missing\s*data|outlier|time\s*series|"
    r"cohort|ab\s*test|hypothesis|p-?value|bayesian|distribution|drift|psi|population\s*stability|aggregation|sql\s*window)\b",
    re.I,
)


def classify_domain(les: dict) -> str:
    """Map any PyMasters lesson, HF Space, or live trend into one of the 8 canonical enterprise domains."""
    if les.get("domain") in DOMAIN_LABELS:
        return les["domain"]
    key = les.get("key") or ""
    track = (les.get("track") or "").lower()
    pid = (les.get("pillar_id") or "").lower()
    blob = " ".join(
        [
            les.get("title") or "",
            les.get("topic") or "",
            les.get("description") or "",
            " ".join(les.get("concepts") or []),
        ]
    )
    if pid in ("ai_finance", "ai_risk", "ai_cards_banking") or key.startswith(("trend:ai_finance/", "trend:ai_risk/", "trend:ai_cards_banking/")) or _FINTECH_RE.search(blob):
        return "fintech"
    if track == "dsa":
        if _DS_STRUCT_RE.search(blob):
            return "data_structures"
        return "algorithms"
    if _DS_STRUCT_RE.search(blob) and track not in ("deep_learning", "deep_learning_complete", "transformers_scratch"):
        return "data_structures"
    if _ALGO_RE.search(blob) and track not in ("deep_learning", "deep_learning_complete", "transformers_scratch"):
        return "algorithms"
    if track == "working_with_data" or _DATA_SCI_RE.search(blob):
        return "data_science"
    if track in ("transformers_scratch", "deep_learning_complete", "deep_learning"):
        return "deep_learning"
    if track in ("machine_learning", "ai_ml_foundations"):
        return "machine_learning"
    if les.get("is_hf_space") or track in (
        "ai_engineering", "ai_agents", "frontier_ai_platforms", "trending_ai",
        "gcp_vertex_ai", "aws_enterprise", "azure_ai_foundry", "azure_enterprise", "ai_fundamentals",
    ):
        return "ai"
    return "python"
CODE_RE = re.compile(r"```python\n(.*?)```", re.S)

# Our 5 live unified Gradio 5.23.1 Hugging Face Spaces (Muthu88/pymasters-*), posted one-by-one in random order
# across both LinkedIn posts and YouTube Shorts without repeating until all 5 have been covered.
HF_SPACES = [
    {
        "slug": "pymasters-ai-lesson-generator",
        "title": "PyMasters AI Lesson Studio: AST-Verified Code Sandboxes",
        "track": "ai_engineering",
        "difficulty": "intermediate",
        "topic": "AST verification and deterministic grading for AI-generated Python lessons",
        "description": (
            "Interactive Hugging Face Space that generates PyMasters AI & Python lessons with AST syntax "
            "validation, complexity checks, and runnable practice challenges."
        ),
        "concepts": ["ast.parse", "deterministic grading", "curriculum generation", "sandbox verification"],
        "story": """When an LLM generates a coding tutorial, roughly one in five code snippets contains a subtle bug, hallucinated import, or mismatched output claim. In the PyMasters AI Lesson Studio on Hugging Face Spaces, every generated lesson must pass a deterministic Python AST and execution gate before a learner ever sees it.

Instead of trusting the model's prose, the studio parses every code block into an Abstract Syntax Tree with `ast.parse`, inspects the nodes to verify which constructs are actually used, and runs each practice challenge against its expected stdout in an isolated subprocess.

```python
import ast

def audit_snippet(code: str, required: str) -> dict:
    tree = ast.parse(code)
    nodes = {type(n).__name__ for n in ast.walk(tree)}
    funcs = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    return {"valid": required in nodes, "funcs": funcs, "nodes": len(nodes)}

sample = "def sq(items):\\n    return [x * x for x in items]\\nprint(sq([2, 3, 4]))"
print(audit_snippet(sample, "ListComp"))
```

Running that snippet prints `{'valid': True, 'funcs': ['sq'], 'nodes': 16}`. By combining `ast.walk` structural checks with real stdout comparison, the Lesson Studio guarantees that a challenge asking for a list comprehension cannot be passed by a `for` loop or a hardcoded print statement.

```python
import ast

def uses_comprehension(src: str) -> bool:
     kinds = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
     return any(isinstance(n, kinds) for n in ast.walk(ast.parse(src)))

print(uses_comprehension("[n * 2 for n in range(4)]"))
print(uses_comprehension("list(map(lambda n: n * 2, range(4)))"))
```

You can generate custom lessons on any Python or AI topic, inspect the live JSON curriculum schema, and run the interactive challenge verifier directly in the Hugging Face Space or on pymasters.net.""",
        "challenges": [
            {
                "instruction": "Use ast.walk(ast.parse(code)) to count how many FunctionDef nodes exist in a snippet.",
                "expected_output": "2",
            }
        ],
    },
    {
        "slug": "pymasters-sentence-transformersall-minilm-l6-v2",
        "title": "Semantic Search Studio: Hybrid BM25 + Dense Retrieval with RRF",
        "track": "ai_engineering",
        "difficulty": "intermediate",
        "topic": "Cosine similarity embeddings and Reciprocal Rank Fusion across MiniLM and BGE",
        "description": (
            "Interactive Hugging Face Space comparing MiniLM-L6-v2 and BGE-small-en-v1.5 dense embeddings "
            "with cosine similarity matrices and Reciprocal Rank Fusion (RRF)."
        ),
        "concepts": ["cosine similarity", "Reciprocal Rank Fusion", "dense embeddings", "hybrid retrieval"],
        "story": """Dense embedding models like `all-MiniLM-L6-v2` and `bge-small-en-v1.5` map sentences into unit vectors so semantic similarity becomes a simple dot product. Yet pure vector search often misses exact error codes, function names, or version numbers that keyword search catches effortlessly.

In the PyMasters Semantic Search & Embeddings Studio on Hugging Face Spaces, you can compare dense cosine similarity side by side with hybrid Reciprocal Rank Fusion (RRF). RRF merges rankings from two different retrievers—such as keyword BM25 and dense cosine similarity—without needing to calibrate raw score scales.

```python
import math

def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return round(dot / (na * nb), 3)

q = [0.8, 0.6, 0.0]
docs = {"gil": [0.7, 0.7, 0.1], "sql": [0.1, 0.2, 0.9]}
print({k: cosine(q, v) for k, v in docs.items()})
```

When two encoders or a keyword + vector retriever rank documents differently, Reciprocal Rank Fusion scores each document by `1 / (k + rank)` across every ranker and sums the reciprocals:

```python
def rrf(rankings: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    scores: dict[str, float] = {}
    for rank_list in rankings:
        for rank, doc in enumerate(rank_list, start=1):
            scores[doc] = round(scores.get(doc, 0.0) + 1.0 / (k + rank), 5)
    return sorted(scores.items(), key=lambda x: -x[1])

dense = ["doc_b", "doc_a", "doc_c"]
keyword = ["doc_a", "doc_c", "doc_b"]
print(rrf([dense, keyword], k=60)[:2])
```

`doc_a` wins because it ranks near the top in both systems (`0.03252`), beating a document that only one model liked. Try your own queries across MiniLM and BGE in the live Hugging Face Space and explore the full retrieval track on pymasters.net.""",
        "challenges": [
            {
                "instruction": "Compute the RRF score of a document ranked 1st in list A and 2nd in list B with k=60.",
                "expected_output": "0.03252",
            }
        ],
    },
    {
        "slug": "pymasters-hexgradkokoro-tts",
        "title": "Kokoro-82M Neural Speech Studio: Prosody Chunking & Audio Normalization",
        "track": "ai_engineering",
        "difficulty": "intermediate",
        "topic": "Sentence prosody chunking and RMS loudness normalization for neural TTS",
        "description": (
            "Interactive Hugging Face Space for Kokoro-82M neural speech synthesis with phoneme prosody "
            "chunking, multi-voice blending, and waveform RMS normalization."
        ),
        "concepts": ["neural TTS", "prosody chunking", "RMS normalization", "voice blending"],
        "story": """Feeding a 500-word paragraph straight into a compact neural TTS model like `Kokoro-82M` causes attention drift: the voice speeds up, swallows punctuation pauses, or clips at clause boundaries. In the PyMasters Kokoro-82M Neural Speech Studio on Hugging Face Spaces, long text is split into prosody-aware breath groups before synthesis, and the resulting audio chunks are RMS-normalized before stitching.

A breath-group chunker splits on sentence punctuation first, then breaks long clauses on commas or conjunctions so every segment stays within the model's sweet spot of 12 to 25 words:

```python
import re

def breath_chunks(text: str, max_words: int = 12) -> list[str]:
    clauses = [c.strip() for c in re.split(r"(?<=[.!?,;:])\\s+", text) if c.strip()]
    out, cur = [], []
    for c in clauses:
        if cur and len(" ".join(cur + [c]).split()) > max_words:
            out.append(" ".join(cur))
            cur = [c]
        else:
            cur.append(c)
    return out + ([" ".join(cur)] if cur else [])

txt = "Compact TTS models sound natural, provided each clause fits the attention window; long runs drift."
print(breath_chunks(txt, max_words=8))
```

Once each breath group is synthesised into floating-point PCM samples, RMS (Root Mean Square) normalization ensures uniform loudness across stitched segments:

```python
import math

def normalize_rms(samples: list[float], target: float = 0.2) -> list[float]:
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    gain = target / rms if rms > 1e-9 else 1.0
    return [round(max(-1.0, min(1.0, s * gain)), 3) for s in samples]

raw = [0.05, -0.1, 0.15, -0.05]
print(normalize_rms(raw, target=0.2))
```

Test multi-speaker voice blending, speed curves, and real-time waveform inspection in our Kokoro-82M Hugging Face Space, and build full audio pipelines on pymasters.net.""",
        "challenges": [
            {
                "instruction": "Compute the RMS value of [0.3, -0.3, 0.3, -0.3] using math.sqrt.",
                "expected_output": "0.3",
            }
        ],
    },
    {
        "slug": "pymasters-qwenqwen3-06b",
        "title": "Qwen3-0.6B Edge LLM Studio: KV-Cache Budgeting & Offline Triage",
        "track": "ai_engineering",
        "difficulty": "intermediate",
        "topic": "KV-cache memory math and thinking-token budgets for 0.6B edge LLMs",
        "description": (
            "Interactive Hugging Face Space combining Qwen3-0.6B edge reasoning with thinking-token budget "
            "controls, KV-cache memory profiling, and offline emergency survival RAG."
        ),
        "concepts": ["KV-cache math", "edge LLM inference", "thinking budget", "offline RAG"],
        "story": """Running a language model on a laptop, Raspberry Pi, or offline field device depends on two numbers: weight memory and KV-cache growth per token. In the PyMasters Qwen3-0.6B & Offline Survival Assistant Space on Hugging Face, you can control the model's reasoning token budget and see how context length affects RAM in real time.

For a transformer using Grouped-Query Attention (GQA), every generated token appends key and value vectors only for the KV heads (`n_kv_heads`), not all query heads. That keeps the KV-cache tiny enough for CPU inference:

```python
def kv_cache_mb(seq_len: int, layers: int = 28, kv_heads: int = 8, head_dim: int = 64, bytes_per_elem: int = 2) -> float:
    total_bytes = 2 * layers * kv_heads * head_dim * seq_len * bytes_per_elem
    return round(total_bytes / (1024 * 1024), 2)

for ctx in (512, 2048, 8192):
    print(f"ctx={ctx}: {kv_cache_mb(ctx)} MB")
```

At 2,048 tokens in FP16, `Qwen3-0.6B` needs just `112.0 MB` of KV-cache (`28.0 MB` at 512 tokens, `448.0 MB` at 8,192 tokens) alongside its ~600 MB quantized weights. When running on battery or in an emergency triage scenario, capping the `<think>` token budget prevents runaway reasoning loops while preserving answer accuracy:

```python
def allocate_tokens(total_budget: int, think_ratio: float = 0.35) -> dict[str, int]:
    think = min(512, int(total_budget * think_ratio))
    return {"think_tokens": think, "answer_tokens": total_budget - think}

print(allocate_tokens(600, think_ratio=0.35))
```

Experiment with live `Qwen3-0.6B` reasoning modes and the offline field-triage assistant in our Hugging Face Space, and master local LLM deployment on pymasters.net.""",
        "challenges": [
            {
                "instruction": "Calculate the FP16 KV-cache size in MB for 1024 tokens with 28 layers, 8 KV heads, and head_dim 64.",
                "expected_output": "56.0",
            }
        ],
    },
    {
        "slug": "pymasters-the-agent-sdk",
        "title": "PyMasters Agent SDK & Memory Lab: Ebbinghaus Decay Pruning",
        "track": "ai_agents",
        "difficulty": "intermediate",
        "topic": "Exponential memory forgetting curves and deterministic tool-call state machines",
        "description": (
            "Interactive Hugging Face Space demonstrating the PyMasters Agent SDK with deterministic tool "
            "routing and Ebbinghaus exponential memory decay for long-running agents."
        ),
        "concepts": ["agent memory decay", "Ebbinghaus forgetting curve", "tool-call state machine", "context pruning"],
        "story": """Long-running AI agents fail when their episodic memory buffer fills up with stale observations: latency climbs, token costs spike, and old facts contradict new state. In the PyMasters Agent SDK & Memory Forgetting Lab on Hugging Face Spaces, agents prune their memory using an Ebbinghaus exponential retention score combined with access-frequency reinforcement.

Each memory entry tracks its importance weight `w`, the number of times it was recalled `hits`, and its age in turns `t`. The effective half-life grows with each recall, so frequently used facts resist decay while one-off tool logs fade out automatically:

```python
import math

def retention(weight: float, age_turns: int, hits: int = 1, base_tau: float = 10.0) -> float:
    stability = base_tau * (1.0 + 0.5 * math.log1p(hits))
    return round(weight * math.exp(-age_turns / stability), 3)

memories = [
    ("user_tz=IST", retention(1.0, age_turns=15, hits=6)),
    ("temp_log_42", retention(0.6, age_turns=15, hits=0)),
]
print(memories)
```

Running that snippet prints `[('user_tz=IST', 0.468), ('temp_log_42', 0.134)]`. Setting a pruning threshold of `0.25` cleanly drops the transient log while keeping the reinforced user preference:

```python
import math

def prune_memory(items: list[dict], threshold: float = 0.25) -> list[str]:
    kept = []
    for m in items:
        tau = 10.0 * (1.0 + 0.5 * math.log1p(m["hits"]))
        score = m["w"] * math.exp(-m["age"] / tau)
        if score >= threshold:
            kept.append(f"{m['key']}:{score:.2f}")
    return kept

buf = [
    {"key": "api_schema", "w": 0.9, "age": 12, "hits": 4},
    {"key": "retry_trace", "w": 0.5, "age": 12, "hits": 0},
]
print(prune_memory(buf, threshold=0.25))
```

Explore the interactive memory decay simulator and deterministic agent state machine in the live Hugging Face Space, and build production agents step by step on pymasters.net.""",
        "challenges": [
            {
                "instruction": "Compute round(math.exp(-10 / 10.0), 3) for a memory after one time constant.",
                "expected_output": "0.368",
            }
        ],
    },
]


def hf_space_candidates() -> list:
    """Return the 5 live Muthu88/pymasters-* Hugging Face Spaces as rich source candidates."""
    out = []
    for sp in HF_SPACES:
        slug = sp["slug"]
        space_url = f"https://huggingface.co/spaces/Muthu88/{slug}"
        live_url = f"https://muthu88-{slug}.hf.space"
        out.append({
            "key": f"hf_space:{slug}",
            "id": slug,
            "is_hf_space": True,
            "track": sp["track"],
            "title": sp["title"],
            "description": sp["description"],
            "topic": sp["topic"],
            "story": sp["story"],
            "code_blocks": CODE_RE.findall(sp["story"]),
            "challenges": sp["challenges"],
            "difficulty": sp["difficulty"],
            "concepts": sp["concepts"],
            "space_url": space_url,
            "live_url": live_url,
            "url": config.SITE,
        })
    return out


def pick_hf_space(kind: str, rng=None) -> dict:
    """Randomly pick one of our 5 Hugging Face Spaces for `kind` ('linkedin' or 'short') one-by-one without
    repeating any Space until all 5 have been covered in the current cycle."""
    rng = rng if rng is not None else random.Random()
    spaces = hf_space_candidates()
    all_keys = {s["key"] for s in spaces}
    # Replay history oldest -> newest in batches of 5 distinct Spaces so each cycle covers all 5 before repeating.
    history = [
        it["source_key"]
        for it in store.items(kind=kind, limit=200)
        if it.get("status") not in ("rejected", "failed") and it.get("source_key") in all_keys
    ]
    used_in_cycle = set()
    for key in reversed(history):
        used_in_cycle.add(key)
        if len(used_in_cycle) == len(spaces):
            used_in_cycle.clear()
    available = [s for s in spaces if s["key"] not in used_in_cycle]
    return rng.choice(available)


def _lesson_files():
    return sorted(glob.glob(str(config.LESSONS_DIR / "*" / "*.json")))


_HINDI_REPLACEMENTS = [
    (r"(?i)\bnamaste\b", "Hello"),
    (r"(?i)\bcutting\s+chai\b", "coffee"),
    (r"(?i)\bchai\b", "coffee"),
    (r"(?i)\bsamosas?\b", "snacks"),
    (r"(?i)\btapri\b", "cafe"),
    (r"(?i)\btiffin\b", "lunch"),
    (r"(?i)\bpaisa\b", "cent"),
    (r"(?i)\bjugaad\b", "workaround"),
    (r"[\u0900-\u097F]+", ""),
]


def _clean_plain_english(text: str) -> str:
    if not text:
        return ""
    out = text
    for pat, repl in _HINDI_REPLACEMENTS:
        out = re.sub(pat, repl, out)
    return out


def load_lesson(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    story = _clean_plain_english((d.get("story_variants") or {}).get("en") or "")
    title = d.get("title")
    title = _clean_plain_english(title.get("en") if isinstance(title, dict) else (title or ""))
    desc = d.get("description")
    desc = _clean_plain_english(desc.get("en") if isinstance(desc, dict) else (desc or ""))
    challenges = []
    for ch in d.get("practice_challenges") or []:
        ins = ch.get("instruction")
        challenges.append({"instruction": ins.get("en") if isinstance(ins, dict) else ins,
                           "expected_output": ch.get("expected_output")})
    track = d.get("track") or path.split("/")[-2]
    return {
        "key": f"lesson:{track}/{d.get('id')}",
        "id": d.get("id"), "track": track, "title": title or d.get("id"), "description": desc or "",
        "topic": d.get("topic") or "", "story": story, "code_blocks": CODE_RE.findall(story),
        "challenges": challenges[:3],
        "difficulty": (d.get("tags") or {}).get("difficulty", ""),
        "concepts": (d.get("tags") or {}).get("concepts_taught", []),
        "url": f"{config.SITE}/dashboard/classroom/{d.get('id')}",
    }


def candidates(include_hf_spaces: bool = True, include_trends: bool = True) -> list:
    out = []
    if include_hf_spaces:
        out.extend(hf_space_candidates())
    if include_trends:
        from socialbot import trends
        out.extend(trends.all_trend_candidates(live_network=False))
        out.extend(trends.capture_weekly_thematic(live_network=False))
    for p in _lesson_files():
        try:
            les = load_lesson(p)
        except Exception:
            continue
        # Only lessons with real substance: a proper explanation and at least one runnable code block.
        if len(les["story"]) < 700 or not les["code_blocks"]:
            continue
        out.append(les)
    for item in out:
        dom = classify_domain(item)
        item["domain"] = dom
        item["domain_label"] = DOMAIN_LABELS[dom]
    return out


def _tokens(s: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 2}


def _is_basic_intro_lesson(les: dict) -> bool:
    if les.get("track") in BASIC_INTRO_TRACKS:
        return True
    if (les.get("difficulty") or "").lower() == "beginner":
        return True
    return False


def _lesson_weight(kind: str, les: dict) -> float:
    w = COMPLEX_TOPIC_TRACK_WEIGHT.get(les["track"], 2.0)
    w *= COMPLEX_DIFFICULTY_MULTIPLIER.get((les.get("difficulty") or "").lower(), 1.2)
    w *= 1.0 + min(len(les["story"]), 5000) / 8000  # favor deep architectural/AI lessons worth demystifying
    return w


# Structured Progressive Learning Series (owner directive 2026-12-09):
# Instead of posting random disconnected topics every hour, guide subscribers step by step through
# cohesive mini-series where every episode builds naturally on the previous one.
LEARNING_SERIES: list[dict] = [
    {
        "id": "how_ai_works",
        "title": "How Modern AI Actually Works",
        "domain": "ai",
        "goal": "Understand how LLMs read meaning, pay attention across sentences, and produce reliable structured outputs—without drowning in math.",
        "lessons": [
            "lesson:ai_fundamentals/embeddings_similarity",
            "lesson:transformers_scratch/self_attention",
            "lesson:ai_engineering/bert_base_uncased",
            "lesson:ai_fundamentals/prompt_engineering_advanced",
            "lesson:ai_fundamentals/structured_output",
            "lesson:ai_engineering/batched_contextual_reinforcement",
        ],
    },
    {
        "id": "production_rag",
        "title": "Production RAG & Search Without the Hype",
        "domain": "ai",
        "goal": "Go from basic keyword search to semantic embeddings, hybrid retrieval, and self-checking Agentic RAG step by step.",
        "lessons": [
            "lesson:ai_engineering/all_minilm_l6_v2_local_semantic_search",
            "lesson:ai_engineering/all_minilm_l6_v2_rag_pipeline",
            "lesson:ai_engineering/all_mpnet_base_v2_premium_rag_embedding_pipeline",
            "lesson:ai_engineering/bge_m3_multi_vector_retrieval",
            "lesson:ai_agents/agentic_rag",
        ],
    },
    {
        "id": "ai_agents_from_scratch",
        "title": "AI Agents From Scratch",
        "domain": "ai",
        "goal": "Demystify how AI agents actually call tools, keep memory, handle retries safely, and stay inside budgets.",
        "lessons": [
            "lesson:ai_agents/agent_fundamentals",
            "lesson:ai_agents/agent_tool_loop_from_scratch",
            "lesson:ai_agents/mcp_protocol",
            "lesson:ai_agents/agent_memory_short_and_long",
            "lesson:ai_agents/tool_retry_backoff_idempotency",
            "lesson:ai_agents/agent_budget_guardrails",
        ],
    },
    {
        "id": "python_under_the_hood",
        "title": "Python Under the Hood",
        "domain": "python",
        "goal": "Build a rock-solid mental model of how Python stores objects, shares references, cleans memory, and runs decorators & descriptors.",
        "lessons": [
            "lesson:python_internals/how_python_objects_work",
            "lesson:python_internals/mutability_and_aliasing",
            "lesson:python_internals/interning_and_caching",
            "lesson:python_internals/names_scopes_closures",
            "lesson:python_internals/reference_counting_gc",
            "lesson:python_internals/descriptors",
        ],
    },
    {
        "id": "async_python_clearly",
        "title": "Async Python Without the Confusion",
        "domain": "python",
        "goal": "Finally make sense of event loops, await, gathering tasks, avoiding frozen servers, and safe rate limits.",
        "lessons": [
            "lesson:async_concurrency/event_loop_and_coroutines",
            "lesson:async_concurrency/awaiting_and_gather",
            "lesson:async_concurrency/to_thread_blocking_calls",
            "lesson:async_concurrency/bounded_concurrency_semaphore",
            "lesson:async_concurrency/structured_concurrency",
        ],
    },
    {
        "id": "data_ml_essentials",
        "title": "Data & Machine Learning That Actually Ships",
        "domain": "machine_learning",
        "goal": "Master the core data and ML building blocks—vectorized arrays, broadcasting, grouping, clean dates, and real pipelines.",
        "lessons": [
            "lesson:ai_ml_foundations/numpy_arrays",
            "lesson:ai_ml_foundations/numpy_broadcasting",
            "lesson:ai_ml_foundations/pandas_grouping",
            "lesson:working_with_data/working_with_dates",
            "lesson:ai_ml_foundations/sklearn_classification",
            "lesson:working_with_data/building_a_data_pipeline",
        ],
    },
    {
        "id": "algorithms_in_real_apps",
        "title": "Algorithms Powering Everyday Software",
        "domain": "algorithms",
        "goal": "See how hash tables, heaps, binary search, TimSort, and sliding windows make real apps feel instant.",
        "lessons": [
            "lesson:dsa/hash_tables",
            "lesson:dsa/heaps",
            "lesson:dsa/searching",
            "lesson:dsa/sorting_advanced",
            "lesson:dsa/coding_interview_patterns",
        ],
    },
    {
        "id": "neural_nets_clearly",
        "title": "Neural Networks Explained Simply",
        "domain": "deep_learning",
        "goal": "Understand how neural networks make predictions, measure mistakes, learn via backpropagation, and use attention—in plain everyday terms.",
        "lessons": [
            "lesson:deep_learning_complete/dl_forward_pass",
            "lesson:deep_learning_complete/dl_activation_functions",
            "lesson:deep_learning/bp_loss_functions",
            "lesson:deep_learning_complete/dl_backpropagation",
            "lesson:deep_learning/bp_gradient_descent",
            "lesson:deep_learning_complete/dl_attention_mechanism",
        ],
    },
    {
        "id": "ml_models_clearly",
        "title": "Machine Learning Models Without the Black Box",
        "domain": "machine_learning",
        "goal": "Build clear intuition for regression, decision trees, nearest neighbors, clustering, and feature engineering.",
        "lessons": [
            "lesson:machine_learning/linear_regression",
            "lesson:machine_learning/logistic_regression",
            "lesson:machine_learning/decision_trees",
            "lesson:machine_learning/knn",
            "lesson:machine_learning/clustering_kmeans",
            "lesson:machine_learning/feature_engineering",
        ],
    },
    {
        "id": "production_python_craft",
        "title": "Production Python: Performance & Debugging",
        "domain": "python",
        "goal": "Learn how experienced engineers profile bottlenecks, avoid wasted work, isolate nasty bugs fast, and write defensive code.",
        "lessons": [
            "lesson:performance_optimization/measure_dont_guess",
            "lesson:performance_optimization/avoid_repeated_work",
            "lesson:performance_optimization/complexity_that_matters",
            "lesson:debugging_mastery/narrow_it_down",
            "lesson:debugging_mastery/defensive_programming",
        ],
    },
]


def _enrich_with_series(les: dict, series: dict, idx: int, by_key: dict) -> dict:
    item = dict(les)
    keys = [k for k in series["lessons"] if k in by_key]
    total = len(keys)
    prev_title = by_key[keys[idx - 1]]["title"] if idx > 0 else ""
    next_title = by_key[keys[idx + 1]]["title"] if idx + 1 < total else ""
    item["series"] = {
        "id": series["id"],
        "title": series["title"],
        "goal": series["goal"],
        "part_num": idx + 1,
        "total_parts": total,
        "prev_topic": prev_title,
        "next_topic": next_title,
    }
    return item


def _pick_from_learning_series(kind: str, n: int, by_key: dict, used: set, already_picked: set) -> list[dict]:
    """Advance sequentially through the active LEARNING_SERIES for `kind` so subscribers follow a clear
    progressive narrative (Part 1 -> Part 2 -> ... -> Part N) before moving to the next series."""
    recent_items = [
        it for it in store.items(kind=kind, limit=60)
        if it.get("status") not in ("rejected", "failed")
    ]
    # Find which series the most recent non-failed item belonged to so we finish it before rotating.
    key_to_series_idx: dict[str, int] = {}
    for s_idx, ser in enumerate(LEARNING_SERIES):
        for lk in ser["lessons"]:
            key_to_series_idx[lk] = s_idx

    start_series_idx = 0
    for it in recent_items:
        s_id = ((it.get("draft") or {}).get("series") or {}).get("id")
        if s_id:
            match = next((i for i, s in enumerate(LEARNING_SERIES) if s["id"] == s_id), None)
            if match is not None:
                start_series_idx = match
                break
        lk = it.get("source_key") or ""
        if lk in key_to_series_idx:
            start_series_idx = key_to_series_idx[lk]
            break

    ordered_series = LEARNING_SERIES[start_series_idx:] + LEARNING_SERIES[:start_series_idx]
    chosen: list[dict] = []
    for ser in ordered_series:
        valid_keys = [k for k in ser["lessons"] if k in by_key]
        if not valid_keys:
            continue
        # Start after the furthest episode of THIS series already posted recently (keeps strict forward order)
        for idx, lk in enumerate(valid_keys):
            if (lk, kind) in used or lk in already_picked:
                continue
            chosen.append(_enrich_with_series(by_key[lk], ser, idx, by_key))
            already_picked.add(lk)
            if len(chosen) >= n:
                return chosen
    return chosen


def recent_domains(kind: str, all_by_key: dict, limit: int = 5) -> list[str]:
    """Return most recent distinct content domains used by `kind` so consecutive items always rotate across pillars."""
    out: list[str] = []
    try:
        for it in store.items(kind=kind, limit=25):
            if it.get("status") in ("rejected", "failed"):
                continue
            dom = ((it.get("draft") or {}).get("domain") or "").strip()
            if dom not in DOMAIN_LABELS:
                cand = all_by_key.get(it.get("source_key") or "")
                if cand:
                    dom = classify_domain(cand)
            if dom in DOMAIN_LABELS and dom not in out:
                out.append(dom)
            if len(out) >= limit:
                break
    except Exception:
        pass
    return out


def pick(kind: str, n: int = 1, seed=None) -> list:
    """Curriculum-first progressive picker for LinkedIn & Shorts (finishes coherent multi-part series
    instead of jumping randomly across unrelated subjects), falling back to weighted domain coverage
    when all curated series episodes are within their cooldown window."""
    rng = random.Random(seed) if seed is not None else random.Random()
    if kind == "thematic":
        from socialbot import trends
        return [trends.pick_weekly_thematic(rng=rng) for _ in range(max(1, n))]

    all_lessons = [c for c in candidates(include_hf_spaces=True, include_trends=True) if not c.get("is_thematic")]
    for c in all_lessons:
        if "domain" not in c:
            dom = classify_domain(c)
            c["domain"] = dom
            c["domain_label"] = DOMAIN_LABELS[dom]
    by_key = {c["key"]: c for c in all_lessons}

    repeat_days = getattr(config, "LINKEDIN_NO_REPEAT_DAYS", 18) if kind == "linkedin" else config.NO_REPEAT_DAYS
    recent_limit = 35 if kind == "linkedin" else 60
    used = store.recently_used_sources(days=repeat_days)

    chosen: list[dict] = []
    already_picked: set[str] = set()

    # Primary path: follow our structured multi-part LEARNING_SERIES sequentially for clear learner progression
    if kind in ("linkedin", "short"):
        series_picks = _pick_from_learning_series(kind, n, by_key, used, already_picked)
        chosen.extend(series_picks)
        if len(chosen) < n and kind == "linkedin":
            # Keep LinkedIn in cohesive learning-series mode using a 7-day cooldown before ever falling back to ungrouped lessons
            used_7d = store.recently_used_sources(days=7)
            chosen.extend(_pick_from_learning_series(kind, n - len(chosen), by_key, used_7d, already_picked))
        if len(chosen) >= n:
            return chosen[:n]

    def _build_pool(days_window: int, check_title_overlap: bool, exclude_basic: bool = True) -> list:
        used_win = store.recently_used_sources(days=days_window)
        recent = [_tokens(t) for t in store.recent_topics(limit=recent_limit)] if check_title_overlap else []
        out = []
        for les in all_lessons:
            if les["key"] in already_picked:
                continue
            if exclude_basic and _is_basic_intro_lesson(les):
                continue
            if (les["key"], kind) in used_win:
                continue
            if recent:
                tk = _tokens(les["title"] + " " + les["topic"])
                if any(len(tk & r) / max(1, min(len(tk), len(r))) >= 0.5 for r in recent):
                    continue
            out.append((_lesson_weight(kind, les), les))
        return out

    need = n - len(chosen)
    pool = _build_pool(repeat_days, check_title_overlap=True, exclude_basic=True)
    if len(pool) < need:
        pool = _build_pool(repeat_days, check_title_overlap=True, exclude_basic=False)
    if len(pool) < need and kind == "linkedin":
        for fallback_days, overlap in ((7, True), (2, False), (0, False)):
            pool = _build_pool(fallback_days, check_title_overlap=overlap, exclude_basic=True) or _build_pool(
                fallback_days, check_title_overlap=overlap, exclude_basic=False
            )
            if len(pool) >= need:
                break

    domains_order = list(getattr(config, "CONTENT_DOMAINS", tuple(DOMAIN_LABELS)))
    avoid_domains = set(recent_domains(kind, by_key, limit=min(5, max(1, len(domains_order) - 2))))
    while pool and len(chosen) < n:
        avail_domains = {les.get("domain") for _, les in pool if les.get("domain") in domains_order}
        fresh_domains = [d for d in domains_order if d in avail_domains and d not in avoid_domains]
        target_domain = rng.choice(fresh_domains) if fresh_domains else (rng.choice(sorted(avail_domains)) if avail_domains else None)
        sub_pool = [(i, w, les) for i, (w, les) in enumerate(pool) if target_domain is None or les.get("domain") == target_domain]
        total = sum(w for _, w, _ in sub_pool)
        r, acc = rng.random() * total, 0.0
        for pool_idx, w, les in sub_pool:
            acc += w
            if acc >= r:
                chosen.append(les)
                if les.get("domain"):
                    avoid_domains.add(les["domain"])
                pool.pop(pool_idx)
                break
    return chosen
