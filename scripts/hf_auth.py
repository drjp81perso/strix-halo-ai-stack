#!/usr/bin/env python3
"""Load Hugging Face authentication without exposing the token."""
from __future__ import annotations

from pathlib import Path
from typing import Mapping, Optional
import os

TOKEN_KEYS = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN")


def dotenv_values(path: Path) -> dict[str, str]:
    """Read non-empty values from one environment file."""
    values = {}
    if not path.exists():
        return values
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if value:
            values[key] = value
    return values


def token(
    process: Optional[Mapping[str, str]] = None,
    env_file: Optional[Path] = None,
) -> tuple[Optional[str], str]:
    """Return a non-empty token and its source name."""
    process = process if process is not None else os.environ
    for key in TOKEN_KEYS:
        value = str(process.get(key, "")).strip()
        if value:
            return value, f"process:{key}"
    values = dotenv_values(env_file) if env_file else {}
    for key in TOKEN_KEYS:
        value = values.get(key, "").strip()
        if value:
            return value, f"file:{key}"
    return None, "none"


def environment(
    base: Optional[Mapping[str, str]] = None,
    env_file: Optional[Path] = None,
) -> tuple[dict[str, str], str]:
    """Return a subprocess environment with both supported token names."""
    result = dict(base if base is not None else os.environ)
    value, source = token(result, env_file)
    if value:
        result["HF_TOKEN"] = value
        result["HUGGING_FACE_HUB_TOKEN"] = value
    else:
        result.pop("HF_TOKEN", None)
        result.pop("HUGGING_FACE_HUB_TOKEN", None)
    return result, source


def masked_status(source: str) -> str:
    """Return a safe authentication status."""
    return "authenticated" if source != "none" else "anonymous"
