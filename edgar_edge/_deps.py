"""Helpers for lazy optional imports."""

from __future__ import annotations

import importlib


def require(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ImportError as exc:
        raise RuntimeError(
            f"Optional dependency '{module_name}' is required for this command."
        ) from exc

