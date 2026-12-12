"""Turn a student's text into a structured Intent.

`LlmParser` is the provider-agnostic protocol. `RuleBasedParser` is deterministic and is what
mock mode and the tests use. `OpenAICompatibleParser` talks to any OpenAI-compatible
`/chat/completions` endpoint (configured with LLM_BASE_URL / LLM_API_KEY / LLM_MODEL) and falls
back to the rule-based parser on any error or invalid output.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date
from functools import lru_cache
from typing import Protocol

import httpx

from .catalog import (
    FUZZY_CUTOFF,
    College,
    colleges,
    core_areas,
    match_college,
    similar,
    ut_course_prefixes,
    words,
)
from .logs import log_event
from .models import Intent
from .pricing import detect_residency

log = logging.getLogger(__name__)


class LlmParser(Protocol):
    def parse(self, text: str, today: date) -> Intent: ...


# --- term helpers -----------------------------------------------------------------------------

SEASON_START = {"spring": 1, "summer": 6, "fall": 8}
# Last month in which "this <season>" still means the current calendar year's term.
SEASON_CUTOFF = {"spring": 4, "summer": 7, "fall": 11}


def next_occurrence(season: str, today: date) -> int:
    return today.year if today.month <= SEASON_CUTOFF[season] else today.year + 1


def default_term(today: date) -> str:
    for season in ("spring", "summer", "fall"):
        if SEASON_START[season] > today.month:
            return f"{season.title()} {today.year}"
    return f"Spring {today.year + 1}"


def parse_term(text: str, today: date) -> str:
    m = re.search(r"\b(spring|summer|fall|autumn)\b(?:\s+(?:of\s+)?(20\d\d))?", text.lower())
    if not m:
        return default_term(today)
    season = "fall" if m.group(1) == "autumn" else m.group(1)
    year = int(m.group(2)) if m.group(2) else next_occurrence(season, today)
    return f"{season.title()} {year}"


def normalize_term(value: str | None, today: date) -> str | None:
    if not value:
        return None
    m = re.fullmatch(r"\s*(spring|summer|fall)\s+(20\d\d)\s*", value.lower())
    return f"{m.group(1).title()} {m.group(2)}" if m else None


# --- picks ("2", "two", "the second one", "option 3") -----------------------------------------

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5,
    "last": -1,
}  # fmt: skip
# Words that may surround a pick without changing it. Anything else means it isn't a bare pick,
# so "need 2 history classes" is a new request, not option 2.
PICK_FILLER = {
    "the", "option", "opt", "number", "no", "num", "choice", "pick", "i", "ill", "i'll", "id", "i'd",
    "take", "want", "choose", "go", "with", "let's", "lets", "let", "do", "please", "pls", "plz",
    "ok", "okay", "yes", "yeah", "yep", "sure", "that", "that's", "thats", "is", "it", "for", "me",
    "like", "gimme", "give", "im", "i'm", "gonna", "just", "then", "thanks", "thank", "you", "ty",
    "a", "an", "on", "from", "list", "sounds", "good", "great", "perfect", "cool", "lol", "hmm",
}  # fmt: skip


def parse_choice(text: str) -> int | None:
    """The option number in a bare pick, or None. Returns -1 for "the last one"."""
    tokens = re.findall(r"[a-z0-9']+", text.lower().replace("#", " "))
    if not tokens or len(tokens) > 8:
        return None
    numbers = [t for t in tokens if t.isdigit() or t in NUMBER_WORDS]
    # "one" is filler in "the second one" but the pick in "one" or "option one".
    if len(numbers) > 1 and "one" in numbers:
        numbers = [t for t in numbers if t != "one"]
    if len(numbers) != 1 or any(t not in PICK_FILLER and t != "one" for t in tokens if t != numbers[0]):
        return None
    token = numbers[0]
    if token.isdigit():
        return int(token) if len(token) <= 3 else None
    return NUMBER_WORDS[token]


CONFIRM_RE = re.compile(
    r"^\s*(all|all of them|both|yes|yeah|yep|yup|ok|okay|sure|sounds good|do it|"
    r"lock (?:them|it|all)(?: in)?|add (?:them|all|both)(?: of them)?|take (?:them|all|both))\s*[.!]*\s*$"
)


def is_confirm(text: str) -> bool:
    return CONFIRM_RE.match(text.lower()) is not None


# --- rule-based parser ------------------------------------------------------------------------

CHOICE_RE = re.compile(r"^\s*#?\s*([1-9])\s*[.)!]?\s*$")
COLLEGE_COURSE_RE = re.compile(r"\b([A-Z]{2,5})\s?(\d{1,4}[A-Z]?)\b")
UNKNOWN_COLLEGE_RE = re.compile(
    r"\bat\s+([a-z][a-z .'&-]*?\s(?:community college|college|university))\b"
)
TOOK_RE = re.compile(r"\b(already|took|taken|done with|finished|completed|passed|got credit for|have credit for)\b")
HAVE_RE = re.compile(r"^\s*(?:i|i've|ive)\s+(?:have|got)\b(?!\s+to\b)")
NEED_RE = re.compile(r"\b(need|needs|looking|find|search|left|missing|want|cheapest|count|counts)\b")
ONE_RE = re.compile(r"\b(one|1|a single|first|half)\b")
STATUS_RE = re.compile(r"\b(status|what'?s left|what is left|still missing|my plan)\b")


@lru_cache(maxsize=1)
def _ut_course_re() -> re.Pattern[str]:
    prefixes = sorted(ut_course_prefixes(), key=len, reverse=True)
    return re.compile(rf"\b({'|'.join(map(re.escape, prefixes))})\s?(\d{{3}}[A-Z]{{0,2}})\b")


@lru_cache(maxsize=1)
def _keyword_table() -> list[tuple[str, str]]:
    pairs = [(kw, code) for code, area in core_areas().items() for kw in area.keywords]
    return sorted(pairs, key=lambda p: len(p[0]), reverse=True)


# Real words that sit close to a keyword; never treat them as typos.
FUZZY_STOPWORDS = {"waiting"}


def _fuzzy_core_area(lower: str) -> str | None:
    """Typo match on single-word keywords of 5+ letters ("humanites", "histroy", "goverment")."""
    singles = [(kw, code) for kw, code in _keyword_table() if " " not in kw and len(kw) >= 5]
    best: tuple[float, str] | None = None
    for token in words(lower):
        if len(token) < 5 or token in FUZZY_STOPWORDS:
            continue
        for kw, code in singles:
            score = similar(token, kw)
            if score >= FUZZY_CUTOFF and (best is None or score > best[0]):
                best = (score, code)
    return best[1] if best else None


def detect_core_areas(lower: str) -> list[str]:
    """Every core area named in the text, in order of appearance ("gov and history" -> 070, 060).

    Longest keywords match first and their span is masked, so "u.s. history" doesn't also count
    as "history" and "political science" doesn't also count as "science"."""
    found: list[tuple[int, str]] = [
        (m.start(), "0" + m.group(1)) for m in re.finditer(r"\b0(10|20|30|40|50|60|70|80)\b", lower)
    ]
    masked = lower
    for kw, code in _keyword_table():
        for m in re.finditer(rf"\b{re.escape(kw)}\b", masked):
            found.append((m.start(), code))
        masked = re.sub(rf"\b{re.escape(kw)}\b", lambda m: " " * len(m.group(0)), masked)
    out: list[str] = []
    for _, code in sorted(found):
        if code not in out:
            out.append(code)
    return out


def detect_core_area(lower: str) -> str | None:
    """The first core area named in the text, falling back to a typo match."""
    areas = detect_core_areas(lower)
    return areas[0] if areas else _fuzzy_core_area(lower)


def detect_modality(lower: str) -> str:
    if re.search(r"\bhybrid\b", lower):
        return "hybrid"
    if re.search(r"\b(in[- ]person|on[- ]campus|face[- ]to[- ]face)\b", lower):
        return "in_person"
    if re.search(r"\b(fully online|online|remote|virtual|distance)\b", lower):
        return "online"
    return "any"


class RuleBasedParser:
    """Deterministic keyword parser. No network, no randomness."""

    def parse(self, text: str, today: date) -> Intent:
        lower = text.lower().strip()
        upper = text.upper()
        term = parse_term(text, today)

        if m := CHOICE_RE.match(lower):
            return Intent(kind="choose", choice=int(m.group(1)), term=term)
        if (n := parse_choice(lower)) is not None and (1 <= n <= 9 or n == -1):
            return Intent(kind="choose", choice=n, term=term)

        college: College | None = match_college(text)
        college_name = college.name if college else None
        if not college and (m := UNKNOWN_COLLEGE_RE.search(lower)):
            college_name = m.group(1).strip().title()

        ut_course = None
        if m := _ut_course_re().search(upper):
            ut_course = f"{m.group(1)} {m.group(2)}"

        base = dict(
            term=term,
            modality=detect_modality(lower),
            college=college.key if college else None,
            college_name=college_name,
            residency=detect_residency(lower),
        )

        if re.search(r"\bcounts?\b", lower):
            course = self._college_course(upper, exclude=ut_course)
            if course:
                return Intent(kind="counts", course=course, **base)

        if (TOOK_RE.search(lower) or HAVE_RE.match(lower)) and not NEED_RE.search(lower):
            if took := self._took(lower, upper, ut_course, base):
                return took

        area = None if ut_course else detect_core_area(lower)
        extra = [] if ut_course else [a for a in detect_core_areas(lower) if a != area]
        if ut_course or area:
            return Intent(kind="find", ut_core_area=area, ut_course=ut_course, extra_areas=extra, **base)
        if base["residency"]:
            return Intent(kind="residency", term=term, residency=base["residency"])
        if STATUS_RE.search(lower):
            return Intent(kind="status", term=term)
        return Intent(kind="help", term=term)

    def _took(self, lower: str, upper: str, ut_course: str | None, base: dict) -> Intent | None:
        """ "I already took HIST 1301 at ACC" / "took GOV 310L" / "I have my history done"."""
        if not ut_course and base["college"] and (course := self._college_course(upper, exclude=None)):
            return Intent(kind="took", course=course, **base)
        if ut_course:
            return Intent(kind="took", ut_course=ut_course, **base)
        areas = detect_core_areas(lower) or ([a] if (a := _fuzzy_core_area(lower)) else [])
        if not areas:
            return None
        count = 1 if len(areas) == 1 and ONE_RE.search(lower) else None
        return Intent(kind="took", ut_core_area=areas[0], extra_areas=areas[1:], took_count=count, **base)

    @staticmethod
    def _college_course(upper: str, exclude: str | None) -> str | None:
        for m in COLLEGE_COURSE_RE.finditer(upper):
            code = f"{m.group(1)} {m.group(2)}"
            if code != exclude and m.group(1) not in {"UT", "AT", "FALL", "IN", "I", "MY"}:
                return code
        return None


# --- OpenAI-compatible LLM parser -------------------------------------------------------------

SYSTEM_PROMPT = """You turn a UT Austin student's text message into JSON. Reply with JSON only:
{"kind": "find"|"counts"|"choose"|"status"|"help",
 "ut_core_area": one of %(areas)s or null,
 "ut_course": UT course like "GOV 310L" or null,
 "college": one of %(colleges)s or null,
 "college_name": the college as written, or null,
 "course": the other college's own course code (for "does X count at UT?") or null,
 "term": "Spring 2027" style or null,
 "modality": "online"|"in_person"|"hybrid"|"any",
 "choice": integer 1-3 when the student is picking an option, else null}
Core areas: %(area_labels)s. Today is %(today)s."""


class OpenAICompatibleParser:
    """LlmParser for any OpenAI-compatible chat completions endpoint.

    The rule-based parse is the baseline; valid LLM fields override it. Any network error,
    non-JSON reply or invalid field falls back to the rule-based value.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        fallback: LlmParser | None = None,
        client: httpx.Client | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key
        self._model = model
        self._fallback = fallback or RuleBasedParser()
        self._client = client or httpx.Client(timeout=timeout)

    def parse(self, text: str, today: date) -> Intent:
        baseline = self._fallback.parse(text, today)
        try:
            raw = self._complete(text, today)
            return self._merge(baseline, raw, today)
        except Exception as exc:  # noqa: BLE001 - any failure means "use the rules"
            log_event(log, "llm_parse_failed", logging.WARNING, error=type(exc).__name__, fallback="rules")
            return baseline

    def _complete(self, text: str, today: date) -> dict:
        areas = core_areas()
        prompt = SYSTEM_PROMPT % {
            "areas": json.dumps(sorted(areas)),
            "colleges": json.dumps(sorted(colleges())),
            "area_labels": "; ".join(a.display for a in areas.values()),
            "today": today.isoformat(),
        }
        resp = self._client.post(
            self._url,
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={
                "model": self._model,
                "messages": [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": text},
                ],
                "response_format": {"type": "json_object"},
            },
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        data = json.loads(content)
        if not isinstance(data, dict):
            raise ValueError("LLM reply is not a JSON object")
        return data

    @staticmethod
    def _merge(base: Intent, raw: dict, today: date) -> Intent:
        fields = base.model_dump()
        if raw.get("kind") in {"find", "counts", "choose", "status", "help"}:
            fields["kind"] = raw["kind"]
        if raw.get("ut_core_area") in core_areas():
            fields["ut_core_area"] = raw["ut_core_area"]
        if isinstance(raw.get("ut_course"), str) and _ut_course_re().fullmatch(raw["ut_course"].upper()):
            fields["ut_course"] = raw["ut_course"].upper()
        if raw.get("college") in colleges():
            fields["college"] = raw["college"]
            fields["college_name"] = colleges()[raw["college"]].name
        elif isinstance(raw.get("college_name"), str) and not fields["college"]:
            fields["college_name"] = raw["college_name"].strip() or None
        if isinstance(raw.get("course"), str) and COLLEGE_COURSE_RE.fullmatch(raw["course"].upper()):
            fields["course"] = raw["course"].upper()
        if term := normalize_term(raw.get("term"), today):
            fields["term"] = term
        if raw.get("modality") in {"online", "in_person", "hybrid", "any"}:
            fields["modality"] = raw["modality"]
        if isinstance(raw.get("choice"), int) and 1 <= raw["choice"] <= 9:
            fields["choice"] = raw["choice"]
        intent = Intent(**fields)
        # Guard against a hallucinated "find" with nothing to find.
        if intent.kind == "find" and not (intent.ut_core_area or intent.ut_course):
            return base
        if intent.kind == "choose" and intent.choice is None:
            return base
        return intent


def build_parser(settings) -> LlmParser:
    """Mock mode always uses the deterministic parser; real mode uses the LLM when configured."""
    if settings.is_mock or not settings.llm_configured:
        return RuleBasedParser()
    return OpenAICompatibleParser(settings.llm_base_url, settings.llm_api_key, settings.llm_model)
