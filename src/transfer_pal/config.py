"""Runtime settings, read from environment variables only.

Secret fields are excluded from repr so they never end up in logs or tracebacks.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping

# TODO(real): confirm the public ATE entry point before launch.
DEFAULT_ATE_SOURCE_URL = "https://utdirect.utexas.edu/apps/adm/tranequiv/"
# Servers persist by default so plan links survive a restart. data/ is git-ignored.
# Settings() built in code (tests, demo, CLI) stays in memory unless db_path is passed.
DEFAULT_DB_PATH = "data/transfer-pal.db"
# On Vercel the filesystem is read-only except /tmp (per instance, not durable).
VERCEL_DB_PATH = "/tmp/transfer-pal.db"


def _int(value: str, default: int) -> int:
    try:
        return int(value) if value else default
    except ValueError:
        return default


def _base_url(public: str, port: str) -> str:
    """PUBLIC_BASE_URL wins; otherwise links follow the local port (`make run PORT=9000`)."""
    if not public:
        return f"http://localhost:{port if port.isdigit() else '8000'}"
    if "://" not in public:
        public = "https://" + public  # "pal.example.com" -> a clickable link
    return public.rstrip("/")


@dataclass(frozen=True)
class Settings:
    mode: str = "mock"  # "mock" | "real"
    # "live" | "sample". Real mode + "sample" texts over real Linq but answers from the fixtures.
    data_source: str = "live"
    public_base_url: str = "http://localhost:8000"
    db_path: str = ":memory:"
    ate_source_url: str = DEFAULT_ATE_SOURCE_URL
    max_text_chars: int = 1000  # longer texts get a friendly "too long" reply and are not parsed
    rate_limit_per_10_min: int = 20  # inbound texts per contact; 0 turns the limit off
    ate_cache_ttl_hours: int = 24  # cache ATE results per college; 0 turns the cache off

    llm_base_url: str = ""
    llm_api_key: str = field(default="", repr=False)
    llm_model: str = ""

    linq_api_base: str = ""
    linq_api_key: str = field(default="", repr=False)
    linq_from_number: str = ""
    linq_webhook_secret: str = field(default="", repr=False)

    # Luxor power-up: only the key is read. The real integration isn't wired (see luxor.py).
    luxor_api_key: str = field(default="", repr=False)
    # Shelled power-up: no runtime config. Shelled is used to *build* part of the product, and
    # the proof lives in docs/POWERUP_PROOF_PLAN.md, not in an API call from this server.

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env

        def get(name: str, default: str = "") -> str:
            return (env.get(name) or default).strip()

        public_base_url = get("PUBLIC_BASE_URL")
        default_db_path = DEFAULT_DB_PATH
        if get("VERCEL"):
            default_db_path = VERCEL_DB_PATH
            public_base_url = (
                public_base_url
                or get("VERCEL_PROJECT_PRODUCTION_URL")
                or get("VERCEL_URL")
            )

        return cls(
            mode=get("TRANSFER_PAL_MODE", "mock").lower(),
            data_source=get("TRANSFER_PAL_DATA", "live").lower(),
            public_base_url=_base_url(public_base_url, get("PORT", "8000")),
            db_path=get("TRANSFER_PAL_DB", default_db_path),
            ate_source_url=get("ATE_SOURCE_URL", DEFAULT_ATE_SOURCE_URL),
            max_text_chars=_int(get("MAX_TEXT_CHARS"), 1000),
            rate_limit_per_10_min=_int(get("RATE_LIMIT_PER_10_MIN"), 20),
            ate_cache_ttl_hours=_int(get("ATE_CACHE_TTL_HOURS"), 24),
            llm_base_url=get("LLM_BASE_URL").rstrip("/"),
            llm_api_key=get("LLM_API_KEY"),
            llm_model=get("LLM_MODEL"),
            linq_api_base=get("LINQ_API_BASE").rstrip("/"),
            linq_api_key=get("LINQ_API_KEY"),
            linq_from_number=get("LINQ_FROM_NUMBER"),
            linq_webhook_secret=get("LINQ_WEBHOOK_SECRET"),
            luxor_api_key=get("LUXOR_API_KEY"),
        )

    @property
    def is_mock(self) -> bool:
        return self.mode != "real"

    @property
    def uses_sample_data(self) -> bool:
        """Mock mode, or real messaging over the SAMPLE DATA fixtures (TRANSFER_PAL_DATA=sample)."""
        return self.is_mock or self.data_source == "sample"

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_api_key and self.llm_model)
