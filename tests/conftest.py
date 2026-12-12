from __future__ import annotations

import itertools
from datetime import date

import pytest

from transfer_pal.config import Settings
from transfer_pal.services import Services, build_services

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
