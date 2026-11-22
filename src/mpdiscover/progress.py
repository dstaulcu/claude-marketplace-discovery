"""Small helpers for human-friendly progress / ETA text."""
from __future__ import annotations


def fmt_dur(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    s = int(round(max(seconds, 0)))
    if s < 60:
        return f"{s}s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"


def eta_text(elapsed: float, done: int, total: int | None) -> str:
    """'eta 3m 10s' from average pace so far; 'eta ?' until there is data."""
    if not total or done <= 0:
        return "eta ?"
    return f"eta {fmt_dur(elapsed / done * max(total - done, 0))}"
