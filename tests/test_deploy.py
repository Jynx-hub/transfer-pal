"""The deploy recipe stays in sync with the code and never carries secret values."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = (ROOT / "src/transfer_pal/config.py").read_text()


def _documented_vars() -> set[str]:
    text = (ROOT / "DEPLOY.md").read_text()
    return set(re.findall(r"`([A-Z][A-Z0-9_]{2,})`", text))


def test_every_documented_env_var_is_read_by_the_app():
    for name in _documented_vars() - {"PORT"}:  # PORT is read by uvicorn's command line
        assert f'"{name}"' in CONFIG, f"DEPLOY.md documents {name} but config.py never reads it"


def test_deploy_docs_and_dockerfile_hold_no_secret_values():
    for path in ("DEPLOY.md", "Dockerfile"):
        text = (ROOT / path).read_text()
        assert not re.search(r"(KEY|SECRET|TOKEN)\s*=\s*\S", text), path
        assert not re.search(r"\b(sk|lx)_[A-Za-z0-9]{8,}", text), path


def test_dockerfile_persists_sqlite_and_checks_health():
    text = (ROOT / "Dockerfile").read_text()
    assert "TRANSFER_PAL_DB=/data/" in text and 'VOLUME ["/data"]' in text
    assert "/healthz" in text and "TRANSFER_PAL_MODE=mock" in text
    assert "USER pal" in text  # don't run as root
