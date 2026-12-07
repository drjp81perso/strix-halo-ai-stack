#!/usr/bin/env python3
"""Decode terminal keys without leaking escape-sequence bytes."""
from __future__ import annotations

from typing import Callable
import os
import select
import sys
import termios
import tty

SEQUENCES = {
    b"\x1b[A": "UP", b"\x1b[B": "DOWN", b"\x1b[C": "RIGHT", b"\x1b[D": "LEFT",
    b"\x1bOA": "UP", b"\x1bOB": "DOWN", b"\x1bOC": "RIGHT", b"\x1bOD": "LEFT",
}


def decode(first: bytes, read_more: Callable[[], bytes]) -> str:
    """Decode one key, consuming a complete CSI or SS3 sequence."""
    if first in (b"\r", b"\n"):
        return "ENTER"
    if first != b"\x1b":
        return first.decode(errors="ignore")
    value = first
    while len(value) < 3:
        part = read_more()
        if not part:
            break
        value += part
    return SEQUENCES.get(value, "ESC")


def read_key(timeout: float = 0.05) -> str:
    """Read one terminal key in raw mode and restore terminal settings."""
    if not sys.stdin.isatty():
        return input("Command: ").strip()
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        first = os.read(fd, 1)
        def more():
            return os.read(fd, 1) if select.select([fd], [], [], timeout)[0] else b""
        return decode(first, more)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
