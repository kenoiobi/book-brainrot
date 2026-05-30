from __future__ import annotations


def format_duration(seconds: float) -> str:
    if seconds < 0:
        return "0s"
    total = int(seconds)
    if total < 60:
        return f"{total}s"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m{secs:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


def format_eta(completed: int, total: int, elapsed: float) -> str:
    if completed <= 0 or completed >= total:
        return "—"
    remaining = elapsed / completed * (total - completed)
    return format_duration(remaining)
