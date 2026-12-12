"""The conversation engine."""

from __future__ import annotations

import logging
import secrets
import threading
from datetime import date, datetime, timezone
from typing import Callable

from .ate import AteAdapter, AteUnavailable, UnknownInstitution, find_course
from .catalog import colleges, core_areas, core_display, get_college, ut_course_core
from .limits import RateLimiter
from .linq import ContactLimitExceeded, MessagingAdapter
from .logs import chat_ref, log_event
from .models import MODALITY_LABELS, ChatState, Intent, Option, Plan, PlanChange, PlanEvent, Requirement
from .parsing import LlmParser, is_confirm, parse_choice
from .plan import PlanPageBuilder, coverage_summary
from .pricing import TIER_LABELS, describe, reprice_all
from .ranking import sort_options, top_choices
from .schedules import ScheduleAdapter
from .search import find_options
from .store import StateStore

log = logging.getLogger(__name__)

ACK = "Checking UT's transfer database and the live schedule..."
HELP = (
    "Hey, I'm Transfer Pal. Text me the UT credit you need and I'll find the cheapest class "
    "that ATE says transfers. Try: \"need a humanities credit for UT, fully online at Dallas "
    "College this spring, cheapest\" or \"does HIST 1301 at Lone Star count at UT?\"\n"
    "Core areas I know: English comp, math, science, humanities, arts, US history, gov, social science."
)


def _price(o: Option) -> str:
    if o.price_usd is None:
        return ""
    tier = f" {TIER_LABELS[o.price_tier]}" if o.price_tier and o.price_tier != "in_district" else ""
    return f", ${o.price_usd:,.0f}{tier}"


RESIDENCY_ASK = (
    "Prices are in-district (sample rates). Live outside the district? Text \"out of district\", "
    "\"out of state\" or \"I live in Austin\" and I'll re-price."
)


def format_option(i: int, o: Option) -> str:
    if o.has_live_data:
        modality = MODALITY_LABELS.get(o.modality or "", o.modality or "")
        tier = f" {TIER_LABELS[o.price_tier]}" if o.price_tier and o.price_tier != "in_district" else ""
        return (
            f"{i}) {o.course} {o.title} @ {o.college_name}: ${o.price_usd:,.0f}{tier}, {modality}, "
            f"{o.seats_open} seats open → UT {o.ut_course}"
        )
    return f"{i}) {o.course} {o.title} @ {o.college_name} → UT {o.ut_course} (no live seats/price; see class search)"


def _slot_for(requirements: list[Requirement], code: str, ut_course: str) -> int | None:
    """Index of the requirement a new pick replaces, or None to add it as a new row.

    Core areas like U.S. History (060) need 2 different UT courses, so a pick only replaces a row
    for the same UT course or an unmet row; otherwise it fills a free slot, and once the area is
    full it replaces the oldest pick.
    """
    same = [i for i, r in enumerate(requirements) if r.code == code]
    for i in same:
        if requirements[i].chosen is None or requirements[i].chosen.ut_course == ut_course:
            return i
    area = core_areas().get(code)
    if len(same) < (area.required_courses if area else 1):
        return None
    return same[0]


def target_label(intent: Intent) -> str:
    if intent.ut_course:
        return intent.ut_course
    return f"core {core_display(intent.ut_core_area or '')}"


class TransferPal:
    def __init__(
        self,
        store: StateStore,
        messenger: MessagingAdapter,
        parser: LlmParser,
        ate: AteAdapter,
        schedules: dict[str, ScheduleAdapter],
        plan_builder: PlanPageBuilder,
        today: Callable[[], date] = date.today,
        new_id: Callable[[], str] = lambda: secrets.token_urlsafe(9),
        max_text_chars: int = 1000,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.store = store
        self.messenger = messenger
        self.parser = parser
        self.ate = ate
        self.schedules = schedules
        self.plan_builder = plan_builder
        self.today = today
        self.new_id = new_id
        self.max_text_chars = max_text_chars
        self.rate_limiter = rate_limiter
        # Webhooks run in a threadpool; a double-tapped "2" must not build two plans.
        self._chat_locks: dict[str, threading.Lock] = {}
        self._chat_locks_guard = threading.Lock()

    def _lock_for(self, chat_id: str) -> threading.Lock:
        with self._chat_locks_guard:
            return self._chat_locks.setdefault(chat_id, threading.Lock())

    # --- entry points ------------------------------------------------------------------------

    def handle_inbound(self, chat_id: str, sender: str, text: str) -> bool:
        """Process one inbound text. Returns False if the sandbox rules made us ignore it."""
        with self._lock_for(chat_id):
            return self._handle_inbound(chat_id, sender, text)

    def _handle_inbound(self, chat_id: str, sender: str, text: str) -> bool:
        try:
            self.messenger.receive(chat_id, sender)
        except ContactLimitExceeded:
            log_event(log, "contact_limit_reached", logging.WARNING, chat=chat_ref(chat_id))
            return False

        chat = self.store.get_chat(chat_id) or ChatState(chat_id=chat_id, contact=sender)
        verdict = self.rate_limiter.check(sender) if self.rate_limiter else "ok"
        if verdict != "ok":
            # One heads-up per window, then silence: a stuck script can't make us spam or bill.
            log_event(log, "rate_limited", logging.WARNING, chat=chat_ref(chat_id), action=verdict)
            if verdict == "warn":
                self._send(chat, "You're texting faster than I can look things up. Give me a few minutes, then try again.")
                self.store.save_chat(chat)
            return True
        if len(text) > self.max_text_chars:
            log_event(log, "text_too_long", chat=chat_ref(chat_id), chars=len(text))
            # Never parse (or send to a metered model) a wall of text; ask for the short version.
            self._send(
                chat,
                f"That's a long one! Keep it under {self.max_text_chars} characters: just the UT credit you "
                "need, plus a college or \"online\" if you care. e.g. \"humanities online, cheapest\"",
            )
            self.store.save_chat(chat)
            return True
        intent = self._parse(chat, text)
        log_event(log, "inbound", chat=chat_ref(chat_id), chars=len(text), intent=intent.kind, stage=chat.stage)
        if intent.residency:
            # "humanities online, out of district" sets residency and searches in one text.
            chat.residency, chat.residency_asked = intent.residency, True
        handler = {
            "find": self._find,
            "counts": self._counts,
            "choose": self._choose,
            "confirm": self._confirm,
            "took": self._took,
            "residency": self._residency,
            "status": self._status,
        }.get(intent.kind, self._help)
        handler(chat, intent)
        self.store.save_chat(chat)
        return True

    def handle_plan_event(self, plan_id: str, event: PlanEvent) -> list[PlanChange]:
        """A section filled or ATE changed: re-solve the plan and text the student."""
        plan = self.store.get_plan(plan_id)
        if plan is None:
            raise KeyError(plan_id)
        with self._lock_for(plan.chat_id):
            return self._apply_plan_event(self.store.get_plan(plan_id) or plan, event)

    def _apply_plan_event(self, plan: Plan, event: PlanEvent) -> list[PlanChange]:
        changes = self.plan_builder.apply_event(plan, event)
        if not changes:
            return []
        url = self.plan_builder.publish(plan)
        self.store.save_plan(plan)
        for c in changes:
            if c.new:
                n = c.new
                text = (
                    f"Heads up: {c.old.course} @ {c.old.college_name} is out ({c.reason}). "
                    f"Re-solved your plan: now {n.course} {n.title} @ {n.college_name}{_price(n)} "
                    f"→ UT {n.ut_course}. Updated plan: {url}"
                )
            else:
                text = (
                    f"Heads up: {c.old.course} @ {c.old.college_name} is out ({c.reason}), and nothing "
                    f"else on my list covers {c.requirement}. Text me to search again. Plan: {url}"
                )
            self.messenger.send(plan.chat_id, text)
        return changes

    # --- parsing -----------------------------------------------------------------------------

    def _parse(self, chat: ChatState, text: str) -> Intent:
        today = self.today()
        # Any bare pick while a list is open ("2", "two", "the second one", "option 3", even "0"
        # or "10") goes to _choose, so out-of-range numbers get "Reply 1-3" instead of HELP.
        term = chat.intent.term if chat.intent else ""
        if chat.stage == "awaiting_bundle" and is_confirm(text):
            return Intent(kind="confirm", term=term)
        if chat.stage in ("awaiting_choice", "awaiting_bundle") and (n := parse_choice(text)) is not None:
            if n == -1:
                n = len(chat.shown or chat.bundle)
            return Intent(kind="choose", choice=n, term=term)
        return self.parser.parse(text, today)

    # --- handlers ----------------------------------------------------------------------------

    def _send(self, chat: ChatState, text: str) -> None:
        self.messenger.send(chat.chat_id, text)

    def _help(self, chat: ChatState, intent: Intent) -> None:
        if chat.stage == "awaiting_bundle" and chat.bundle:
            self._send(chat, self._bundle_prompt(len(chat.bundle)))
            return
        if chat.stage == "awaiting_choice" and chat.shown:
            # The list is still open; say so instead of the generic intro.
            n = len(chat.shown)
            pick = "Reply 1" if n == 1 else f"Reply 1-{n}"
            self._send(chat, f"{pick} to pick from my list, or text a new request.")
            return
        self._send(chat, HELP)

    def _find(self, chat: ChatState, intent: Intent, ack: bool = True) -> None:
        if ack:
            self._send(chat, ACK)
        if intent.college_name and not intent.college:
            self._send(chat, self._unknown_college(intent.college_name))
            return
        if intent.extra_areas and intent.ut_core_area:
            self._find_bundle(chat, intent)
            return

        result = find_options(intent, self.ate, self.schedules)
        candidates = sort_options(reprice_all(result.options, chat.residency))
        shown = top_choices(candidates, 3)
        where = intent.college_name or "the 4 demo colleges"
        modality = MODALITY_LABELS[intent.modality]
        if not shown:
            college = get_college(intent.college)
            if college and not college.live_schedule:
                # No schedule to check, so "open seats" would imply data we don't have.
                first = (
                    f"ATE has no row at {college.name} that covers UT {target_label(intent)} in my data "
                    f"(sample data), so I won't guess. Source: {self.ate.source_url}"
                )
            else:
                first = (
                    f"ATE says nothing at {where} covers UT {target_label(intent)} with open seats for "
                    f"{intent.term} ({modality}) in my data (sample data). Source: {self.ate.source_url}"
                )
            lines = [
                first,
                *result.errors,
                "Try another format or term?",
            ]
            self._send(chat, "\n".join(lines))
            chat.stage = "idle"
            return

        chat.stage = "awaiting_choice"
        chat.intent = intent
        chat.candidates = candidates
        chat.shown = shown
        chat.bundle = []
        lines = [
            f"ATE says these count for UT {target_label(intent)} (sample data). Source: {self.ate.source_url}",
            f"{intent.term}, {modality}, cheapest first:",
            *(format_option(i, o) for i, o in enumerate(shown, 1)),
        ]
        for college in result.no_live_schedule:
            lines.append(f"I can't see live seats/prices for {college.name}. Check: {college.class_search_url}")
        lines.extend(result.errors)
        lines.extend(self._residency_ask(chat, shown))
        lines.append("Reply 1" if len(shown) == 1 else f"Reply 1-{len(shown)}")
        self._send(chat, "\n".join(lines))

    def _counts(self, chat: ChatState, intent: Intent) -> None:
        self._send(chat, ACK)
        course = intent.course or ""
        if intent.college_name and not intent.college:
            self._send(chat, self._unknown_college(intent.college_name))
            return
        college = get_college(intent.college)
        if college is None:
            self._send(chat, f"Which college is {course} at? e.g. \"does {course} at ACC count at UT?\"")
            return
        try:
            row = find_course(self.ate.lookup(college.key), course)
        except (UnknownInstitution, AteUnavailable):
            self._send(chat, f"I couldn't reach ATE for {college.name} just now, so I won't guess. Try again soon.")
            return
        src = self.ate.source_url
        if row is None:
            text = (
                f"ATE has no row for {course} at {college.name} in what I can see, so I won't guess. "
                f"Check ATE: {src}"
            )
        elif row.status == "no_equivalent" or not row.ut_course:
            text = f"ATE says {row.course} at {college.name} has no UT equivalent (sample data). Source: {src}"
        else:
            core = ", ".join(core_display(c) for c in row.ut_core)
            covers = f"which covers UT core {core}" if core else "but not toward a UT core area"
            ut_title = f" ({row.ut_title})" if row.ut_title else ""
            text = (
                f"ATE says {row.course} {row.title} at {college.name} counts as UT {row.ut_course}"
                f"{ut_title}, {covers} (sample data). Source: {src}"
            )
            if row.note:
                text += f"\nNote: {row.note}"
            if not college.live_schedule:
                text += f"\nSeats and prices: {college.class_search_url}"
        self._send(chat, text)

    def _choose(self, chat: ChatState, intent: Intent) -> None:
        if chat.stage == "planned" and chat.plan_id:
            # A double-tapped or late pick after the list closed.
            self._send(
                chat,
                "You already picked from that list, and it's in your plan. Text me another UT credit "
                "to add one, or \"what's left?\".",
            )
            return
        if chat.stage == "awaiting_bundle" and chat.bundle and chat.intent:
            self._expand_bundle_row(chat, intent.choice or 0)
            return
        if chat.stage != "awaiting_choice" or not chat.shown or not chat.intent:
            self._send(
                chat,
                "I don't have a list open for you yet. Text me the UT credit you need first, like "
                "\"humanities online, cheapest\", and I'll send 3 options to pick from.",
            )
            return
        n = intent.choice or 0
        if not 1 <= n <= len(chat.shown):
            self._send(chat, f"Reply 1-{len(chat.shown)}")
            return
        picked = chat.shown[n - 1]
        ask = chat.intent

        plan = self._plan_for(chat, ask)
        code = ask.ut_course or ask.ut_core_area or ""
        req = Requirement(
            code=code,
            kind="course" if ask.ut_course else "core",
            label=f"UT {ask.ut_course}" if ask.ut_course else core_display(code),
            chosen=picked,
            alternatives=[o for o in chat.candidates if o.key != picked.key],
        )
        url = self._save_requirements(chat, plan, [req])

        covered, missing = coverage_summary(plan)
        confirm = [
            f"Locked in #{n}: {picked.course} {picked.title} @ {picked.college_name}{_price(picked)}. "
            f"ATE says it counts as UT {picked.ut_course} (sample data).",
            f"Covers: {', '.join(covered) if covered else 'no UT core areas yet'}.",
            f"Still missing: {', '.join(missing) if missing else 'nothing, core is covered'}.",
        ]
        self._send(chat, "\n".join(confirm))
        # Plan link goes in a separate follow-up message.
        self._send(chat, f"Your plan (shareable, no login): {url}")

    # --- multi-requirement asks ("gov and history, online, cheapest") --------------------------

    @staticmethod
    def _bundle_prompt(n: int) -> str:
        them = "both" if n == 2 else f"all {n}"
        return f"Reply \"all\" to add {them} to your plan, or 1-{n} to see more choices for that one."

    def _find_bundle(self, chat: ChatState, intent: Intent) -> None:
        """One cheapest option per requested area, offered together as one plan."""
        areas = [intent.ut_core_area or "", *intent.extra_areas]
        bundle: list[Requirement] = []
        empty: list[str] = []
        no_schedule: dict[str, object] = {}
        errors: list[str] = []
        for code in areas:
            one = intent.model_copy(update={"ut_core_area": code, "extra_areas": []})
            result = find_options(one, self.ate, self.schedules)
            candidates = sort_options(reprice_all(result.options, chat.residency))
            for college in result.no_live_schedule:
                no_schedule[college.key] = college
            errors.extend(e for e in result.errors if e not in errors)
            if not candidates:
                empty.append(core_display(code))
                continue
            bundle.append(
                Requirement(
                    code=code, kind="core", label=core_display(code),
                    chosen=candidates[0], alternatives=candidates[1:],
                )
            )  # fmt: skip
        modality = MODALITY_LABELS[intent.modality]
        if not bundle:
            where = intent.college_name or "the 4 demo colleges"
            self._send(
                chat,
                f"ATE says nothing at {where} covers {', '.join(empty)} with open seats for {intent.term} "
                f"({modality}) in my data (sample data). Source: {self.ate.source_url}\nTry another format or term?",
            )
            chat.stage = "idle"
            return
        chat.stage = "awaiting_bundle"
        chat.intent = intent
        chat.bundle = bundle
        chat.shown, chat.candidates = [], []
        lines = [
            f"ATE says these count (sample data). Source: {self.ate.source_url}",
            f"{intent.term}, {modality}, cheapest for each:",
        ]
        for i, req in enumerate(bundle, 1):
            lines.append(f"{i}) {req.label}: " + format_option(i, req.chosen).split(") ", 1)[1])
        for label in empty:
            lines.append(f"{label}: nothing with open seats in my data")
        for college in no_schedule.values():
            lines.append(f"I can't see live seats/prices for {college.name}. Check: {college.class_search_url}")
        lines.extend(errors)
        lines.extend(self._residency_ask(chat, [r.chosen for r in bundle if r.chosen]))
        lines.append(self._bundle_prompt(len(bundle)) if len(bundle) > 1 else "Reply \"all\" to add it, or 1 for more choices.")
        self._send(chat, "\n".join(lines))

    def _expand_bundle_row(self, chat: ChatState, n: int) -> None:
        if not 1 <= n <= len(chat.bundle):
            self._send(chat, self._bundle_prompt(len(chat.bundle)))
            return
        ask = (chat.intent or Intent()).model_copy(update={"ut_core_area": chat.bundle[n - 1].code, "extra_areas": []})
        chat.bundle = []
        self._find(chat, ask, ack=False)

    def _confirm(self, chat: ChatState, intent: Intent) -> None:
        if chat.stage != "awaiting_bundle" or not chat.bundle or not chat.intent:
            self._help(chat, intent)
            return
        reqs = chat.bundle
        plan = self._plan_for(chat, chat.intent)
        url = self._save_requirements(chat, plan, reqs)
        covered, missing = coverage_summary(plan)
        picked = "; ".join(f"{r.chosen.course} @ {r.chosen.college_name}{_price(r.chosen)}" for r in reqs if r.chosen)
        self._send(
            chat,
            "\n".join(
                [
                    f"Added {len(reqs)} to your plan: {picked}. ATE says each one counts (sample data).",
                    f"Covers: {', '.join(covered) if covered else 'no UT core areas yet'}.",
                    f"Still missing: {', '.join(missing) if missing else 'nothing, core is covered'}.",
                ]
            ),
        )
        self._send(chat, f"Your plan (shareable, no login): {url}")

    # --- residency ---------------------------------------------------------------------------

    @staticmethod
    def _residency_ask(chat: ChatState, shown: list[Option]) -> list[str]:
        """Ask once per chat, only when residency is unknown and a shown price depends on it."""
        if chat.residency or chat.residency_asked or not any(o.price_tier for o in shown):
            return []
        chat.residency_asked = True
        return [RESIDENCY_ASK]

    def _residency(self, chat: ChatState, intent: Intent) -> None:
        self._send(chat, f"Got it: pricing you as {describe(chat.residency)} (sample rates).")
        plan = self.store.get_plan(chat.plan_id) if chat.plan_id else None
        if plan and any(r.chosen for r in plan.requirements):
            for req in plan.requirements:
                if req.chosen:
                    req.chosen = reprice_all([req.chosen], chat.residency)[0]
                req.alternatives = reprice_all(req.alternatives, chat.residency)
            plan.history.append(f"Re-priced as {describe(chat.residency)}")
            self.plan_builder.publish(plan)
            self.store.save_plan(plan)
        # Re-send an open list with the new prices (the ranking can change).
        if chat.stage == "awaiting_choice" and chat.intent:
            self._find(chat, chat.intent, ack=False)
        elif chat.stage == "awaiting_bundle" and chat.intent:
            self._find_bundle(chat, chat.intent)
        elif plan:
            self._send(chat, "Your plan's prices are updated too.")

    # --- "I already took X" -------------------------------------------------------------------

    def _took(self, chat: ChatState, intent: Intent) -> None:
        """Record what the student says they already have, so the core tracker counts it."""
        ut_course = intent.ut_course
        source = ut_course or ""
        if intent.course:
            college = get_college(intent.college)
            try:
                row = find_course(self.ate.lookup(college.key), intent.course) if college else None
            except (UnknownInstitution, AteUnavailable):
                self._send(chat, f"I couldn't reach ATE for {college.name} just now, so I won't guess. Try again soon.")
                return
            if row is None or row.status != "equivalent" or not row.ut_course:
                where = college.name if college else "that college"
                self._send(
                    chat,
                    f"ATE doesn't show {intent.course} at {where} as a UT equivalent in my data (sample data), "
                    f"so I didn't count it. Source: {self.ate.source_url}",
                )
                return
            ut_course = row.ut_course
            source = f"{row.course} at {college.name} (= UT {row.ut_course})"

        plan = self._plan_for(chat, intent)
        marked: list[str] = []
        if ut_course:
            if ut_course not in plan.completed_courses:
                plan.completed_courses.append(ut_course)
            areas = ut_course_core(ut_course)
            covers = f", which counts toward {', '.join(core_display(a) for a in areas)}" if areas else ""
            marked.append(f"{source or 'UT ' + ut_course}{covers}")
        else:
            for code in [intent.ut_core_area or "", *intent.extra_areas]:
                area = core_areas().get(code)
                if area is None:
                    continue
                n = min(area.required_courses, intent.took_count or area.required_courses)
                plan.completed_areas[code] = max(plan.completed_areas.get(code, 0), n)
                part = f" ({n} of {area.required_courses} courses)" if n < area.required_courses else ""
                marked.append(f"{area.display}{part}")
        if not marked:
            self._help(chat, intent)
            return
        plan.history.append(f"Student said they already have: {'; '.join(marked)}")
        url = self.plan_builder.publish(plan)
        self.store.save_plan(plan)
        chat.plan_id = plan.id
        covered, missing = coverage_summary(plan)
        self._send(
            chat,
            "\n".join(
                [
                    f"Got it, marked as done (you told me; I don't check transcripts): {'; '.join(marked)}.",
                    f"Covered: {', '.join(covered) or 'nothing yet'}.",
                    f"Still missing: {', '.join(missing) or 'nothing, core is covered'}.",
                ]
            ),
        )
        self._send(chat, f"Plan: {url}")

    # --- plan helpers ------------------------------------------------------------------------

    def _plan_for(self, chat: ChatState, ask: Intent) -> Plan:
        plan = self.store.get_plan(chat.plan_id) if chat.plan_id else None
        if plan is None:
            plan = Plan(
                id=self.new_id(),
                chat_id=chat.chat_id,
                term=ask.term,
                modality=ask.modality,
                created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )
        return plan

    def _save_requirements(self, chat: ChatState, plan: Plan, reqs: list[Requirement]) -> str:
        """Put picks into their slots, publish, save, and close the open list. Returns the URL."""
        for req in reqs:
            picked = req.chosen
            if picked is None:
                continue
            slot = _slot_for(plan.requirements, req.code, picked.ut_course)
            if slot is None:
                plan.requirements.append(req)
            else:
                plan.requirements[slot] = req
            plan.history.append(f"Picked {picked.course} @ {picked.college_name} for {req.label}")
        url = self.plan_builder.publish(plan)
        self.store.save_plan(plan)
        chat.plan_id = plan.id
        chat.stage = "planned"
        chat.shown, chat.candidates, chat.bundle = [], [], []
        return url

    def _status(self, chat: ChatState, intent: Intent) -> None:
        plan = self.store.get_plan(chat.plan_id) if chat.plan_id else None
        if plan is None:
            self._send(chat, "No plan yet. Text me the UT credit you need to start one.")
            return
        covered, missing = coverage_summary(plan)
        self._send(
            chat,
            f"Covered: {', '.join(covered) or 'nothing yet'}.\nStill missing: {', '.join(missing) or 'nothing'}.",
        )
        self._send(chat, f"Plan: {self.plan_builder.publish(plan)}")

    @staticmethod
    def _unknown_college(name: str) -> str:
        known = ", ".join(c.name for c in colleges().values())
        return (
            f"I don't have ATE results for {name} yet, so I won't guess. "
            f"Schools I can check right now: {known}."
        )
