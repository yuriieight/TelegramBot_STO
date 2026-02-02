from __future__ import annotations

import html


def esc(s: str) -> str:
    return html.escape(s or "", quote=False)
