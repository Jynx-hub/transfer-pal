"""Shared look and feel for the public pages: one stylesheet, the page shell, the footer.

Pure server-rendered HTML with inline CSS. No external fonts, images, CDNs or JS libraries.
"""

from __future__ import annotations

import html
from urllib.parse import quote

FOOTER = "Built for Merry Shipmas · Linq · Shelled · Luxor"
THEME_COLOR = "#0a84ff"

_FAVICON_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
    "<rect width='64' height='64' rx='16' fill='#0a84ff'/>"
    "<path d='M14 28c0-8 8-14 18-14s18 6 18 14-8 14-18 14c-2 0-4 0-6-1l-9 5 2-8c-3-3-5-6-5-10z' fill='#fff'/>"
    "</svg>"
)
FAVICON = "data:image/svg+xml," + quote(_FAVICON_SVG)

BASE_CSS = """
:root{--bg:#f5f7fb;--bg2:#e9f1ff;--card:#fff;--ink:#0f1b2d;--muted:#4f5b6d;--line:#e2e8f0;
--accent:#0a84ff;--accent-ink:#0062cc;--accent-soft:#e8f2ff;--warn-bg:#fff7e0;--warn-line:#f2d48a;--warn-ink:#6b4e00;
--ok:#1a7f37;--ok-soft:#ecf8ef;--grey-bubble:#e9e9eb;--radius:18px;--shadow:0 1px 2px rgba(15,27,45,.06),0 8px 24px rgba(15,27,45,.06)}
@media (prefers-color-scheme:dark){:root{--bg:#0b1220;--bg2:#0f1d36;--card:#131c2e;--ink:#eef2f8;--muted:#a3adbd;--line:#25314a;
--accent:#3d9bff;--accent-ink:#7ab8ff;--accent-soft:#132a4a;--warn-bg:#2b2410;--warn-line:#5c4a14;--warn-ink:#f3d98b;
--ok:#4cc26b;--ok-soft:#10291a;--grey-bubble:#262f42;--shadow:none}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;font:17px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
color:var(--ink);background:linear-gradient(180deg,var(--bg2) 0,var(--bg) 420px) no-repeat,var(--bg)}
.wrap{max-width:1080px;margin:0 auto;padding:0 20px}
.narrow{max-width:720px}
h1,h2,h3{line-height:1.2;letter-spacing:-.01em;margin:0}
h2{font-size:1.5rem}
p{margin:0}
a{color:var(--accent-ink);text-underline-offset:2px}
a:focus-visible,button:focus-visible,summary:focus-visible{outline:3px solid var(--accent);outline-offset:3px;border-radius:12px}
.muted{color:var(--muted)}
.small{font-size:.9rem}
.topbar{display:flex;align-items:center;justify-content:space-between;padding:18px 0}
.brand{display:inline-flex;align-items:center;gap:10px;font-weight:700;color:var(--ink);text-decoration:none;min-height:48px}
.brand img{width:28px;height:28px}
.pill{display:inline-block;padding:4px 12px;border-radius:999px;background:var(--accent-soft);color:var(--accent-ink);
font-size:.85rem;font-weight:600}
.chip{display:inline-block;padding:4px 12px;border-radius:999px;background:var(--card);border:1px solid var(--line);
font-size:.9rem;color:var(--ink)}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);box-shadow:var(--shadow);padding:22px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:48px;padding:12px 22px;border-radius:14px;
font:inherit;font-weight:600;text-decoration:none;cursor:pointer;border:1px solid transparent}
.btn-primary{background:var(--accent);color:#fff}
.btn-primary:hover{background:var(--accent-ink)}
.btn-ghost{background:var(--card);color:var(--accent-ink);border-color:var(--line)}
.btn-ghost:hover{border-color:var(--accent)}
.btn[aria-disabled=true]{background:var(--line);color:var(--muted);cursor:not-allowed}
.sample{background:var(--warn-bg);border:1px solid var(--warn-line);color:var(--warn-ink);border-radius:14px;padding:12px 16px;font-size:.95rem}
.footer{padding:40px 0 48px;text-align:center;color:var(--muted);font-size:.9rem}
.footer a{color:var(--muted)}
@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important;scroll-behavior:auto!important}}
"""


def page(
    title: str,
    body: str,
    *,
    description: str = "",
    css: str = "",
    script: str = "",
    noindex: bool = False,
    og: bool = False,
) -> str:
    """A full HTML document with the shared stylesheet. `body`, `css` and `script` are trusted."""
    e = html.escape
    meta = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f'<meta name="theme-color" content="{THEME_COLOR}">',
        f'<link rel="icon" href="{FAVICON}">',
        f"<title>{e(title)}</title>",
    ]
    if description:
        meta.append(f'<meta name="description" content="{e(description)}">')
    if noindex:
        meta.append('<meta name="robots" content="noindex">')
    if og:
        meta += [
            f'<meta property="og:title" content="{e(title)}">',
            f'<meta property="og:description" content="{e(description)}">',
            '<meta property="og:type" content="website">',
        ]
    js = f"<script>{script}</script>" if script else ""
    return (
        '<!doctype html>\n<html lang="en"><head>'
        + "".join(meta)
        + f"<style>{BASE_CSS}{css}</style></head><body>\n{body}\n{js}</body></html>"
    )


def topbar(home: bool = True) -> str:
    return (
        '<header class="topbar"><a class="brand" href="/">'
        f'<img src="{FAVICON}" alt="" width="28" height="28">Transfer Pal</a></header>'
        if home
        else ""
    )


def footer(extra: str = "") -> str:
    return f'<footer class="footer">{extra}<p>{html.escape(FOOTER)}</p></footer>'


def format_us_number(e164: str) -> str:
    """'+19496787142' -> '(949) 678-7142'. Anything else is returned as is."""
    digits = e164[2:] if e164.startswith("+1") else ""
    if len(digits) == 10 and digits.isdigit():
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return e164


def sms_href(e164: str, body: str = "") -> str:
    """iOS-style sms: link ("&body="); the page's script switches it to "?body=" on Android."""
    number = "".join(ch for ch in e164 if ch.isdigit() or ch == "+")
    return f"sms:{number}&body={quote(body, safe='')}" if body else f"sms:{number}"
