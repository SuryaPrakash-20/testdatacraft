from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass

from faker import Faker


def derive_seed(seed: int, *parts: str) -> int:
    """Stable per-column seed so one column's data does not shift when another changes."""
    raw = ":".join([str(seed), *parts]).encode()
    return int.from_bytes(hashlib.sha256(raw).digest()[:8], "big")


@dataclass
class GenContext:
    rng: random.Random
    faker: Faker

    @classmethod
    def create(cls, seed: int, *scope: str, locale: str = "en_IN") -> GenContext:
        s = derive_seed(seed, *scope)
        faker = Faker(locale)
        faker.seed_instance(s)
        return cls(rng=random.Random(s), faker=faker)
