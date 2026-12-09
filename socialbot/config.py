"""PyMasters social bot: settings and paths.

Runs on the PyMasters ops laptop (Linux). Code lives in the repo; state, secrets, models and renders
live outside it:
  ~/.local/share/pymasters-social/state.db    history of everything planned/rendered/published
  ~/.config/pymasters-social/                  OAuth client files (0600); tokens go to the keyring
  /mnt/eternity-store/EternityModels/pymasters-social/   Kokoro model cache + rendered media (big files)
"""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LESSONS_DIR = REPO / "backend" / "lessons"

STATE_DIR = Path(os.getenv("PMSOCIAL_STATE_DIR", Path.home() / ".local/share/pymasters-social"))
CONFIG_DIR = Path(os.getenv("PMSOCIAL_CONFIG_DIR", Path.home() / ".config/pymasters-social"))
# Big files go to the Eternity model store when the machine has one, else next to the state db.
_STORE = Path("/mnt/eternity-store/EternityModels/pymasters-social")
MEDIA_DIR = Path(os.getenv("PMSOCIAL_MEDIA_DIR", _STORE if _STORE.parent.is_dir() else STATE_DIR / "media"))
RENDERS_DIR = MEDIA_DIR / "renders"
MUSIC_DIR = MEDIA_DIR / "music"          # optional royalty-free beds (*.mp3/*.wav); none = no music
HF_HOME = MEDIA_DIR / "hf"
DB_PATH = STATE_DIR / "state.db"
DRIVE_MANIFEST_PATH = STATE_DIR / "drive_sync.json"

SITE = "https://pymasters.net"
YOUTUBE_CHANNEL_ID = "UCH8b9RG8cx8HnFlOJ8-zs1Q"   # PyMasters (@Py-Masters)
LINKEDIN_ORG_URN = os.getenv("PMSOCIAL_LINKEDIN_ORG_URN", "urn:li:organization:113061910")  # PyMasters page
LINKEDIN_ORG_NAME = os.getenv("PMSOCIAL_LINKEDIN_ORG_NAME", "PyMasters")
LINKEDIN_ORG_MENTION = f"@[{LINKEDIN_ORG_NAME}]({LINKEDIN_ORG_URN})"
LINKEDIN_OWNER_URN = os.getenv("PMSOCIAL_LINKEDIN_OWNER_URN", "urn:li:person:GaJJdjkj-1").strip()
LINKEDIN_OWNER_NAME = os.getenv("PMSOCIAL_LINKEDIN_OWNER_NAME", "Muthu Subramanian").strip()
LINKEDIN_OWNER_MENTION = f"@[{LINKEDIN_OWNER_NAME}]({LINKEDIN_OWNER_URN})" if LINKEDIN_OWNER_URN else ""
LINKEDIN_TAG_OWNER = os.getenv("PMSOCIAL_LINKEDIN_TAG_OWNER", "1") == "1"
LINKEDIN_AUTO_LIKE_AS_OWNER = os.getenv("PMSOCIAL_LINKEDIN_AUTO_LIKE_OWNER", "1") == "1"
GOOGLE_DRIVE_EMAIL = os.getenv("PMSOCIAL_DRIVE_EMAIL", "muthu.g.subramanian@gmail.com")
DRIVE_ROOT_FOLDER = os.getenv("PMSOCIAL_DRIVE_FOLDER", "PyMasters Social Content")

# Owner decisions (2026-11-19):
# - YouTube Shorts publish AT LEAST TWICE A DAY (12:30 IST & 18:30 IST = 14 Shorts/week) with randomized Veo 3 Realistic presenters
#   and non-repeating rotation across all 8 domains (Python, AI, Data Science, ML, Deep Learning, Algorithms, Data Structures, FinTech).
# - LinkedIn Company Page posts once every hour from 10:00 AM to 11:00 PM IST (14 slots/day) with randomized enterprise themes & layouts.
LINKEDIN_WINDOW_HOURS_IST = (10, 23)   # inclusive IST hours: 10:00, 11:00, ..., 23:00 IST
LINKEDIN_AHEAD = 3                     # keep next 3 hourly LinkedIn slots pre-rendered ahead of :00
LINKEDIN_NO_REPEAT_DAYS = 18           # ~250 unique complex topics before cycling across 300+ lessons + trends + Spaces
SHORT_PUBLISH_HHMMS = [s.strip() for s in os.getenv("PMSOCIAL_SHORT_SLOTS_IST", "12:30,18:30").split(",") if s.strip()]
SHORTS_AHEAD_NIGHT = 4                 # pre-render 2 full days (4 Shorts) overnight
SHORTS_AHEAD_DAY = 2                   # keep both daily Short slots filled by day

CONTENT_DOMAINS = (
    "python",
    "ai",
    "data_science",
    "machine_learning",
    "deep_learning",
    "algorithms",
    "data_structures",
    "fintech",
)

CADENCE = {
    "short": {
        "per_week": 7 * len(SHORT_PUBLISH_HHMMS),
        "weekdays": [0, 1, 2, 3, 4, 5, 6],
        "publish_hhmm": SHORT_PUBLISH_HHMMS[0],
        "publish_hhmms": SHORT_PUBLISH_HHMMS,
    },
    "long": {"per_week": 1, "weekdays": [5], "publish_hhmm": "10:00"},                       # Saturday
    # Hourly on the hour from 10:00 AM to 11:00 PM IST (14 posts/day, 98 posts/week)
    "linkedin": {
        "per_week": 98,
        "weekdays": [0, 1, 2, 3, 4, 5, 6],
        "publish_hhmm": "10:00",
        "interval_hours": 1,
        "window_hours": LINKEDIN_WINDOW_HOURS_IST,
    },
    # retired as a separate weekly slot so all LinkedIn posts follow the hourly schedule
    "thematic": {"per_week": 0, "weekdays": [], "publish_hhmm": "11:00"},
}
INTERVAL_EPOCH = (2026, 11, 1)   # day the interval grid starts from (at publish_hhmm IST); fixed so slots never shift
TIMEZONE = "Asia/Kolkata"

# LLM: Claude Code CLI in headless mode, no tools, pinned model, JSON output.
LLM_MODEL = os.getenv("PMSOCIAL_MODEL", "claude-opus-5-5")
LLM_TIMEOUT_S = 420

# Voice: Expressive Indian-English Microsoft Neural human voices (edge-tts, $0.00) with Kokoro-82M offline fallback.
TTS_VOICE = os.getenv("PMSOCIAL_VOICE", "am_michael")
TTS_SPEED = float(os.getenv("PMSOCIAL_TTS_SPEED", "0.98"))
EDGE_SHORT_VOICES = tuple(
    v.strip() for v in os.getenv(
        "PMSOCIAL_EDGE_SHORT_VOICES",
        "en-IN-PrabhatNeural,en-IN-NeerjaExpressiveNeural",
    ).split(",") if v.strip()
)
EDGE_LONG_SPEAKERS = (
    ("Vaathiyaar", os.getenv("PMSOCIAL_EDGE_MENTOR_VOICE", "en-IN-PrabhatNeural")),
    ("Ananya", os.getenv("PMSOCIAL_EDGE_COHOST_VOICE", "en-IN-NeerjaExpressiveNeural")),
)

QUALITY_MIN_SCORE = 7.5      # calibrated critic score (8 = strong, accessible piece) + no errors/blockers
SIMPLICITY_MIN_SCORE = 7.5   # complex topics must be broken down with crystal-clear intuition
TOPIC_DEPTH_MIN_SCORE = 7.5  # underlying subject must be genuinely complex/substantive (never basic/toy tasks)
MAX_ATTEMPTS = 4             # write -> critique -> rewrite rounds before a draft is dropped
NO_REPEAT_DAYS = 120         # same lesson/topic is not reused within this window
LINKEDIN_BUSINESS_STYLES = (
    "micro_insight",              # punchy 450-750 char human observation (static card or text-only)
    "real_world_story",           # first-person engineering story in warm prose, no bullet walls (text-only or card)
    "plain_english_explainer",    # context-first mental model paired with animated explainer GIF
    "mentor_qa",                  # conversational Q&A answering a real learner question (text-only or card)
)
LINKEDIN_TECH_STYLES = (
    "before_after_code",          # concise real Python example inside the post + plain explanation (card or GIF)
    "myth_buster",                # contrarian myth-vs-reality reframe + tiny runnable proof (static card)
    "cheat_sheet",                # scannable field guide: when to use, when to skip, real Python proof (static card)
    "visual_walkthrough",         # short human caption framing the animated visual loop (GIF)
)
LINKEDIN_STYLES = LINKEDIN_BUSINESS_STYLES + LINKEDIN_TECH_STYLES
# Map each LinkedIn style to its natural media mode ("gif" | "static_card" | "text_only")
# so the LinkedIn feed looks like a thoughtful human creator rather than 14 identical GIFs/day.
LINKEDIN_STYLE_MEDIA = {
    "micro_insight": "text_only",
    "real_world_story": "text_only",
    "plain_english_explainer": "gif",
    "mentor_qa": "static_card",
    "before_after_code": "static_card",
    "myth_buster": "static_card",
    "cheat_sheet": "static_card",
    "visual_walkthrough": "gif",
    # Legacy aliases preserved for backward compatibility
    "business_story": "static_card",
    "boardroom_explainer": "static_card",
    "executive_playbook": "static_card",
    "architecture_tradeoff": "static_card",
    "tech_deep_dive": "gif",
    "myth_vs_benchmark": "static_card",
    "production_code_audit": "static_card",
    "first_principles_breakdown": "gif",
    "jargon": "gif",
    "thematic": "gif",
    "hf_space": "gif",
    "trend": "static_card",
}
HF_SPACE_SHARE = 0.08        # occasional spotlight on our live Hugging Face Spaces (explained simply)
TREND_SHARE = 0.15           # occasional live trend spotlight broken down in simple everyday terms

# Human-influencer & Zero-Cost Gemini / NotebookLM Hybrid YouTube pipeline
def _ops_env_get(key: str, default: str = "") -> str:
    val = os.getenv(key, "").strip()
    if val:
        return val
    ops_file = Path.home() / ".config/pymasters-ops/ops.env"
    if ops_file.is_file():
        try:
            for line in ops_file.read_text(encoding="utf-8").splitlines():
                s = line.strip()
                if s and not s.startswith("#") and "=" in s:
                    k, v = s.split("=", 1)
                    if k.strip() == key:
                        return v.strip().strip("'\"")
        except OSError:
            pass
    return default


# Strictly bound to unbilled project `eternity-os-11012219` (`billingEnabled: false`) -> $0.00 hard guarantee
GEMINI_FREE_API_KEY = _ops_env_get("GEMINI_FREE_API_KEY")
GEMINI_FREE_PROJECT = _ops_env_get("GEMINI_FREE_PROJECT", "eternity-os-11012219")
GEMINI_TTS_MODEL = os.getenv("PMSOCIAL_GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
GEMINI_TEXT_MODEL = os.getenv("PMSOCIAL_GEMINI_TEXT_MODEL", "gemini-3.5-flash-lite")
GEMINI_SHORT_VOICE = os.getenv("PMSOCIAL_GEMINI_SHORT_VOICE", "Charon")
GEMINI_LONG_SPEAKERS = (("Vaathiyaar", "Charon"), ("Ananya", "Aoede"))

# Shorts & Longs voice/presenter defaults (owner directive 2026-12-09):
# - Daily 9:16 Shorts use warm, expressive human-like neural voice narration over crisp animated explainer visuals
#   (disabling the stiff robotic stock AI avatar by default; opt-in via PMSOCIAL_SHORT_INFLUENCER=1 with automatic fallback).
# - Weekly 16:9 Long videos use 2-host conversational audio without an on-screen presenter.
SHORT_LIVE_INFLUENCER = os.getenv("PMSOCIAL_SHORT_INFLUENCER", "0") == "1"
LONG_LIVE_PRESENTER = os.getenv("PMSOCIAL_LONG_PRESENTER", "0") == "1"
LONG_CONVERSATIONAL_AUDIO = os.getenv("PMSOCIAL_LONG_CONVERSATIONAL", "1") == "1"
CDP_URL = os.getenv("PMSOCIAL_CDP_URL", "http://127.0.0.1:9222")
GOOGLE_VIDS_AVATAR_POOL = (
    "William",
    "Mia",
    "Levi",
    "Sofia",
    "Sebastian",
    "Finley",
    "Jamal",
    "Eleanor",
)
GOOGLE_VIDS_AVATAR_NAME = os.getenv("PMSOCIAL_VIDS_AVATAR", "random")
PRESENTER_ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "presenter"
PRESENTER_PLATES_DIR = MEDIA_DIR / "presenter_plates"

INFLUENCER_ENABLED = os.getenv("PMSOCIAL_INFLUENCER_ENABLED", "1") == "1"
AVATAR_PROVIDER = os.getenv("PMSOCIAL_AVATAR_PROVIDER", "google_zero_cost").strip().lower()
HEYGEN_API_KEY = os.getenv("HEYGEN_API_KEY", "").strip()
HEYGEN_AVATAR_ID = os.getenv("HEYGEN_AVATAR_ID", "Aditya_public_1").strip()
HEYGEN_VOICE_ID = os.getenv("HEYGEN_VOICE_ID", "").strip()
TAVUS_API_KEY = os.getenv("TAVUS_API_KEY", "").strip()
TAVUS_REPLICA_ID = os.getenv("TAVUS_REPLICA_ID", "").strip()
SYNTHESIA_API_KEY = os.getenv("SYNTHESIA_API_KEY", "").strip()
SYNTHESIA_AVATAR_ID = os.getenv("SYNTHESIA_AVATAR_ID", "").strip()
PLAYWRIGHT_PYTHON = os.getenv(
    "PMSOCIAL_PLAYWRIGHT_PYTHON",
    str(Path.home() / "pymasters-ops/e2e-venv/bin/python"),
)


def ensure_dirs():
    for d in (STATE_DIR, CONFIG_DIR, RENDERS_DIR, MUSIC_DIR, HF_HOME, PRESENTER_PLATES_DIR):
        d.mkdir(parents=True, exist_ok=True)
    try:
        CONFIG_DIR.chmod(0o700)
    except OSError:
        pass
    os.environ.setdefault("HF_HOME", str(HF_HOME))
