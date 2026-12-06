"""Configuration from environment variables. No defaults that hold secrets; there are none."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    synth_seed: int = 7
    max_repair_rounds: int = 2

    @property
    def synth_dir(self) -> Path:
        return self.data_dir / "synth"

    @property
    def store_dir(self) -> Path:
        return self.data_dir / "store"

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            data_dir=Path(os.environ.get("ELLA_DATA_DIR", "data")),
            synth_seed=int(os.environ.get("ELLA_SYNTH_SEED", "7")),
            max_repair_rounds=int(os.environ.get("ELLA_MAX_REPAIR_ROUNDS", "2")),
        )
