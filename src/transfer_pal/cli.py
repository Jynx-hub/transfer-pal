"""Local chat simulator: python -m transfer_pal.cli

Runs fully in mock mode (fixtures, MockAdapter, mock Luxor/Shelled). Commands:
  /fill <college_key> <crn>     simulate a section filling up (triggers a Shelled re-solve)
  /noeq <college_key> <course>  simulate ATE saying "no equivalent" (e.g. /noeq dallas ENGL 2322)
  /quit
"""

from __future__ import annotations

import sys

from .config import Settings
from .linq import LinqRuleViolation, OutboundMessage
from .models import PlanEvent
from .services import build_services

CHAT_ID = "+15125550100"


def main(argv: list[str] | None = None) -> int:
    def show(msg: OutboundMessage) -> None:
        for i, line in enumerate(msg.text.splitlines()):
            print(("pal> " if i == 0 else "     ") + line)

    svc = build_services(Settings(mode="mock"), on_deliver=show)
    print("Transfer Pal chat simulator (mock mode). /quit to exit, /fill or /noeq to simulate events.")
    while True:
        try:
            text = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not text:
            continue
        if text in ("/quit", "/exit"):
            return 0
        try:
            if text.startswith(("/fill ", "/noeq ")):
                _event(svc, text)
            else:
                svc.bot.handle_inbound(CHAT_ID, CHAT_ID, text)
        except LinqRuleViolation as exc:
            print(f"[blocked by Linq sandbox rule] {exc}")


def _event(svc, text: str) -> None:
    chat = svc.store.get_chat(CHAT_ID)
    if not chat or not chat.plan_id:
        print("[no plan yet: pick an option first]")
        return
    cmd, college, *rest = text.split()
    value = " ".join(rest)
    if cmd == "/fill":
        event = PlanEvent(type="section_filled", college_key=college, crn=value)
    else:
        event = PlanEvent(type="ate_no_equivalent", college_key=college, course=value.upper())
    if not svc.bot.handle_plan_event(chat.plan_id, event):
        print("[no change to your plan]")


if __name__ == "__main__":
    sys.exit(main())
