"""Small deterministic random-number helpers."""

from __future__ import annotations

import random


def make_rng(seed: int) -> random.Random:
    """Return an isolated Python RNG reproducible from an integer seed."""
    return random.Random(seed)


def seed_python(seed: int) -> random.Random:
    """Seed Python's process-global RNG and return an isolated RNG as well."""
    random.seed(seed)
    return make_rng(seed)
