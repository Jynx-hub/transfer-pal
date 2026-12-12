"""Stateless plan links: signed tokens that open on any server instance, and fail safely."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import zlib

import pytest
from fastapi.testclient import TestClient

from transfer_pal.app import create_app
from transfer_pal.config import DEV_PLAN_LINK_KEY, Settings
from transfer_pal.planlink import MAX_TOKEN_CHARS, _b64, _sign, decode_plan, encode_plan
from transfer_pal.plan import render_plan_html
from transfer_pal.services import build_services
from transfer_pal.ui import FOOTER
from transfer_pal.web import build_sample_plan

from .conftest import make_services

STUDENT = "+15125550123"
ASK = "need a humanities credit for UT, fully online at Dallas College this spring, cheapest"
ATE = Settings().ate_source_url
TOKEN_TARGET = 1000


def _plan():
    plan = build_sample_plan()
    plan.chat_id = STUDENT
    return plan


def _path(url: str) -> str:
    return "/plan/" + url.rsplit("/plan/", 1)[1]


def _not_found(client: TestClient, token: str) -> None:
    r = client.get(f"/plan/{token}")
    assert r.status_code == 404, token[:40]
    assert r.headers["content-type"].startswith("text/html") and "isn't here" in r.text


def test_round_trip_renders_the_same_page():
    plan = _plan()
    token = encode_plan(plan, DEV_PLAN_LINK_KEY, ATE)
    back = decode_plan(token, DEV_PLAN_LINK_KEY, ATE)
    assert back is not None
    for a, b in zip(plan.requirements, back.requirements):
        assert (a.code, a.kind, a.label, a.status, a.chosen) == (b.code, b.kind, b.label, b.status, b.chosen)
    assert back.history == plan.history and back.term == plan.term and back.revision == plan.revision
    # What renders is identical, apart from nothing (created_at and alternatives aren't shown).
    assert render_plan_html(back) == render_plan_html(plan)


def test_round_trip_keeps_self_reported_progress_and_unmet_rows():
    plan = _plan()
    plan.requirements[1].chosen = None
    plan.requirements[1].status = "unmet"
    plan.requirements[2].chosen = plan.requirements[2].chosen.model_copy(update={"modality": None, "price_usd": 213.5})
    plan.completed_courses, plan.completed_areas, plan.revision = ["GOV 310L"], {"080": 1}, 3
    plan.history = [f"line {i}" for i in range(20)]
    back = decode_plan(encode_plan(plan, DEV_PLAN_LINK_KEY, ATE), DEV_PLAN_LINK_KEY, ATE)
    assert back.requirements[1].chosen is None and back.requirements[1].status == "unmet"
    assert back.requirements[2].chosen.modality is None and back.requirements[2].chosen.price_usd == 213.5
    assert back.completed_courses == ["GOV 310L"] and back.completed_areas == {"080": 1} and back.revision == 3
    assert back.history == [f"line {i}" for i in range(12, 20)]  # last 8 only


def test_token_never_carries_chat_id_or_phone_number():
    token = encode_plan(_plan(), DEV_PLAN_LINK_KEY, ATE)
    payload = zlib.decompress(base64.urlsafe_b64decode(token[3:].split(".")[0] + "==")).decode()
    data = json.loads(payload)
    assert "chat_id" not in data and STUDENT not in payload and "5125550123" not in payload
    assert all("alternatives" not in r and "excluded" not in r for r in data["requirements"])


def test_token_length_for_three_requirements():
    plan = _plan()
    assert len(plan.requirements) == 3
    url = f"{Settings.from_env({'VERCEL': '1'}).public_base_url}/plan/{encode_plan(plan, DEV_PLAN_LINK_KEY, ATE)}"
    print(f"\n3-requirement plan: token {len(url.rsplit('/', 1)[1])} chars, full link {len(url)} chars")
    assert len(url) < TOKEN_TARGET


def test_link_from_one_instance_opens_on_a_fresh_one():
    a = make_services()
    url = a.plan_builder.publish(_plan())
    fresh = TestClient(create_app(make_services()))  # separate app, empty store
    r = fresh.get(_path(url))
    assert r.status_code == 200
    for text in ("ENGL 2322", "Dallas College", "E 316L", "Humanities (040)", "$237", "SAMPLE DATA.", FOOTER):
        assert text in r.text
    assert "private" in r.headers["cache-control"]


def test_end_to_end_through_the_bot_opens_on_a_fresh_app():
    svc = make_services()
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, "2")
    link = svc.messenger.messages_for(STUDENT)[-1].split()[-1]
    assert link.startswith("http://localhost:8000/plan/t1.")
    r = TestClient(create_app(make_services())).get(_path(link))
    assert r.status_code == 200 and "ENGL 2327" in r.text and "Next steps" in r.text
    assert STUDENT not in r.text


def test_legacy_store_ids_still_work():
    svc = make_services()
    svc.store.save_plan(_plan().model_copy(update={"id": "demo-plan"}))
    client = TestClient(create_app(svc))
    assert client.get("/plan/demo-plan").status_code == 200
    assert client.get("/plan/sample").status_code == 200


def _forge(data: dict, key: bytes = DEV_PLAN_LINK_KEY, raw: bytes | None = None) -> str:
    payload = _b64(zlib.compress(raw if raw is not None else json.dumps(data).encode()))
    return f"t1.{payload}.{_b64(_sign(key, payload))}"


def test_bad_tokens_get_the_404_page_never_a_500():
    client = TestClient(create_app(make_services()), raise_server_exceptions=False)
    good = encode_plan(_plan(), DEV_PLAN_LINK_KEY, ATE)
    payload, sig = good[3:].split(".")
    flip = lambda s, i: s[:i] + ("A" if s[i] != "A" else "B") + s[i + 1 :]  # noqa: E731
    bad = [
        f"t1.{flip(payload, 10)}.{sig}",  # tampered payload
        f"t1.{payload}.{flip(sig, 3)}",  # tampered signature
        encode_plan(_plan(), b"some other key", ATE),  # wrong key
        good[: len(good) // 2],  # truncated
        good[:-4],  # truncated signature
        f"t1.{payload}",  # no signature
        "t1." + "A" * (MAX_TOKEN_CHARS + 10),  # oversized
        _forge({}, raw=b"\0" * (5 * 1024 * 1024)),  # zlib bomb, validly signed
        _forge({}, raw=b"not json"),  # validly signed garbage
        _forge({"id": 1, "requirements": "x"}),  # validly signed, wrong shape
        _forge([1, 2, 3]),  # validly signed, not an object
        "t1.!!!.???",
        "t1..",
        "t1.%00",
    ]
    for token in bad:
        _not_found(client, token)


def test_zlib_bomb_is_capped_before_it_inflates():
    bomb = _forge({}, raw=b"\0" * (5 * 1024 * 1024))
    assert len(bomb) < MAX_TOKEN_CHARS  # it fits the length cap, so the decompress cap matters
    assert decode_plan(bomb, DEV_PLAN_LINK_KEY) is None


def test_signing_key_sources_and_no_secret_leaks():
    webhook, api, own = (secrets.token_urlsafe(24) for _ in range(3))
    assert Settings(mode="mock").plan_link_key() == DEV_PLAN_LINK_KEY
    from_webhook = Settings(mode="real", linq_webhook_secret=webhook, linq_api_key=api).plan_link_key()
    assert from_webhook not in (DEV_PLAN_LINK_KEY, webhook.encode())
    assert Settings(mode="real", linq_api_key=api).plan_link_key() not in (from_webhook, DEV_PLAN_LINK_KEY)
    explicit = Settings.from_env({"PLAN_LINK_SECRET": own, "LINQ_WEBHOOK_SECRET": webhook}).plan_link_key()
    assert explicit not in (from_webhook, own.encode())
    # Real mode with no secret never falls back to the public dev key.
    assert Settings(mode="real").plan_link_key() != DEV_PLAN_LINK_KEY
    s = Settings.from_env({"PLAN_LINK_SECRET": own, "LINQ_WEBHOOK_SECRET": webhook, "LINQ_API_KEY": api})
    assert not any(x in repr(s) for x in (own, webhook, api))


def test_vercel_default_url_is_public_and_links_never_mention_other_brands():
    s = Settings.from_env({"VERCEL": "1", "VERCEL_URL": "x-abc.vercel.app"})
    assert s.public_base_url == "https://transfer-pal-puce.vercel.app"
    svc = build_services(Settings(mode="mock", public_base_url=s.public_base_url))
    svc.bot.handle_inbound(STUDENT, STUDENT, ASK)
    svc.bot.handle_inbound(STUDENT, STUDENT, "2")
    links = [w for m in svc.messenger.messages_for(STUDENT) for w in m.split() if "://" in w]
    assert any(link.startswith("https://transfer-pal-puce.vercel.app/plan/t1.") for link in links)
    banned = base64.b64decode("a3Jvd2U=").decode()  # an unrelated brand name, kept out of the source too
    assert not any(banned in link.lower() for link in links)


# --- real-mode webhook signatures (throwaway secret, never printed) ----------------------------


def _whsec() -> str:
    return "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()


def _signed(body: bytes, secret: str, msg_id: str = "msg_planlink") -> dict:
    ts = str(int(time.time()))
    key = base64.b64decode(secret.removeprefix("whsec_"))
    sig = base64.b64encode(hmac.new(key, f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()
    return {"webhook-id": msg_id, "webhook-timestamp": ts, "webhook-signature": "v1," + sig}


@pytest.fixture
def real_client():
    secret = _whsec()
    settings = Settings(mode="real", data_source="sample", linq_webhook_secret=secret,
                        linq_api_base="https://linq.invalid", linq_api_key=secrets.token_urlsafe(16),
                        linq_from_number="+19496787142")  # fmt: skip
    return TestClient(create_app(build_services(settings))), secret


def test_real_mode_webhook_signature_checked(real_client):
    client, secret = real_client
    # An event the bot ignores, so nothing is sent over the network.
    body = json.dumps({"event_type": "message.delivered", "data": {}}).encode()
    assert client.post("/webhooks/linq", content=body, headers=_signed(body, secret)).status_code == 200
    assert client.post("/webhooks/linq", content=body).status_code == 401
    assert client.post("/webhooks/linq", content=body, headers=_signed(body, _whsec())).status_code == 401
    assert client.post("/webhooks/linq", content=body + b" ", headers=_signed(body, secret)).status_code == 401


def test_real_mode_plan_page_has_sms_button_and_signed_links(real_client):
    client, _ = real_client
    svc = client.app.state.services
    url = svc.plan_builder.publish(_plan())
    page = client.get(_path(url))
    assert page.status_code == 200 and 'href="sms:+19496787142"' in page.text and "SAMPLE DATA." in page.text
    # A mock-mode (dev key) link doesn't open on a real server.
    _not_found(client, encode_plan(_plan(), DEV_PLAN_LINK_KEY, ATE))
