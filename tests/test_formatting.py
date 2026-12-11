from __future__ import annotations

from dockscope.formatting import human_bytes, human_percent


def test_human_bytes() -> None:
    assert human_bytes(0) == "0 B"
    assert human_bytes(None) == "0 B"
    assert human_bytes(512) == "512 B"
    assert human_bytes(1024) == "1.0 KiB"
    assert human_bytes(1536) == "1.5 KiB"
    assert human_bytes(1024**3) == "1.0 GiB"
    assert human_bytes(-10) == "0 B"


def test_human_percent() -> None:
    assert human_percent(0) == "0.0%"
    assert human_percent(None) == "0.0%"
    assert human_percent(12.345) == "12.3%"
