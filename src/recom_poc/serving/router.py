"""Deterministic hash-based experiment router (plan §9-7 ★ candidate)."""
from __future__ import annotations

import hashlib


def assign_variant(user_id: str, variants: tuple[str, ...] = ("control", "treatment")) -> str:
    if not variants:
        return "control"
    digest = hashlib.sha256(user_id.encode()).hexdigest()
    return variants[int(digest, 16) % len(variants)]
