from __future__ import annotations

import os

# Importing transfer_pal.app builds a module-level app from the environment; keep tests off disk.
os.environ["TRANSFER_PAL_DB"] = ":memory:"

import itertools  # noqa: E402
from datetime import date  # noqa: E402

import pytest  # noqa: E402

from transfer_pal.config import Settings  # noqa: E402
from transfer_pal.services import Services, build_services  # noqa: E402

TODAY = date(2026, 12, 12)


def make_services(**settings_overrides) -> Services:
    counter = itertools.count(1)
    settings = Settings(mode="mock", **settings_overrides)
    return build_services(settings, today=lambda: TODAY, new_id=lambda: f"plan-{next(counter)}")


@pytest.fixture
def svc() -> Services:
    return make_services()


@pytest.fixture
def today() -> date:
    return TODAY
