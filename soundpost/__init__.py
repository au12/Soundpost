"""Soundpost: turns a figure model into a printable Tonie by adding the
magnet and chip pockets, and says plainly when a model can't take them."""
from __future__ import annotations

import os
from pathlib import Path


def _version() -> str:
    env = os.environ.get("SOUNDPOST_VERSION", "").strip()
    if env:
        return env
    for base in (Path(__file__).resolve().parent.parent, Path(__file__).resolve().parent):
        f = base / "VERSION"
        if f.is_file():
            return f.read_text().strip()
    return "dev"


__version__ = _version()
