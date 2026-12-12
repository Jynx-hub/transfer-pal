"""Wire everything together for mock or real mode."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from .ate import AteAdapter, CachedAteAdapter, FixtureAteAdapter, LuxorAteAdapter
from .bot import TransferPal
from .config import Settings
from .limits import RateLimiter
from .linq import LinqAdapter, LinqSandboxGuard, MessagingAdapter, MockAdapter, OutboundMessage
from .luxor import LuxorBrowser, LuxorSandboxBrowser, MockLuxorBrowser
from .parsing import LlmParser, build_parser
from .plan import LocalPlanPage, TrackedPlanPage
from .schedules import build_schedule_adapters
from .store import StateStore, build_store


@dataclass
class Services:
    settings: Settings
    store: StateStore
    messenger: MessagingAdapter
    parser: LlmParser
    browser: LuxorBrowser
    ate: AteAdapter
    plan_builder: TrackedPlanPage
    bot: TransferPal


def build_services(
    settings: Settings | None = None,
    today: Callable[[], date] = date.today,
    new_id: Callable[[], str] | None = None,
    on_deliver: Callable[[OutboundMessage], None] | None = None,
) -> Services:
    settings = settings or Settings.from_env()
    store = build_store(settings.db_path)
    guard = LinqSandboxGuard(store)

    if settings.is_mock:
        messenger: MessagingAdapter = MockAdapter(guard, on_deliver=on_deliver)
    else:
        messenger = LinqAdapter(
            guard, settings.linq_api_base, settings.linq_api_key, settings.linq_from_number
        )

    if settings.uses_sample_data:
        browser: LuxorBrowser = MockLuxorBrowser()
        ate: AteAdapter = FixtureAteAdapter(settings.ate_source_url)
        schedules = build_schedule_adapters(browser, all_via_luxor=False)
    else:
        browser = LuxorSandboxBrowser(settings.luxor_api_key)  # not wired yet: lookups fail honestly
        ate = LuxorAteAdapter(browser, settings.ate_source_url)
        schedules = build_schedule_adapters(browser, all_via_luxor=True)

    if settings.ate_cache_ttl_hours > 0:
        ate = CachedAteAdapter(ate, store, ttl_seconds=settings.ate_cache_ttl_hours * 3600)

    renderer = LocalPlanPage(
        settings.public_base_url,
        key=settings.plan_link_key(),
        contact_number="" if settings.is_mock else settings.linq_from_number,
        ate_source_url=settings.ate_source_url,
    )
    plan_builder = TrackedPlanPage(renderer, mock=settings.uses_sample_data)
    parser = build_parser(settings)
    bot_kwargs = {
        "today": today,
        "max_text_chars": settings.max_text_chars,
        "rate_limiter": RateLimiter(settings.rate_limit_per_10_min),
    }
    if new_id:
        bot_kwargs["new_id"] = new_id
    bot = TransferPal(store, messenger, parser, ate, schedules, plan_builder, **bot_kwargs)
    return Services(settings, store, messenger, parser, browser, ate, plan_builder, bot)
