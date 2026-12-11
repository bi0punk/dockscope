from __future__ import annotations

_UNITS = ("B", "KiB", "MiB", "GiB", "TiB", "PiB")


def human_bytes(value: int | float | None) -> str:
    """Format a byte count for humans (base 1024)."""

    if value is None:
        return "0 B"
    size = float(value)
    if size < 0:
        size = 0.0
    index = 0
    while size >= 1024 and index < len(_UNITS) - 1:
        size /= 1024
        index += 1
    if index == 0:
        return f"{int(size)} B"
    return f"{size:.1f} {_UNITS[index]}"


def human_percent(value: float | None) -> str:
    return f"{(value or 0.0):.1f}%"
