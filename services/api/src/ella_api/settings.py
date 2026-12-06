"""Configuration from environment variables. No defaults that hold secrets; there are none.

Authentication settings are hashes and URLs, never a token or a key.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    synth_seed: int = 7
    max_repair_rounds: int = 2
    insecure_dev: bool = False
    auth_tokens: str = ""  # "subject:role:sha256hex,..."
    jwt_issuer: str | None = None
    jwt_audience: str | None = None
    jwt_jwks_url: str | None = None
    jwt_role_claim: str = "roles"
    jwt_jwks_max_stale_s: float | None = None  # default: three times the 600 s refresh time
    search_index_config: Path | None = None  # JSON file; sends triage reads to search-index
    privilege_ttl_days: int = 90
    privilege_recheck_s: int = 900  # 0 turns the scheduled recheck off
    as_of: str | None = None  # reference date for relative terms; default: the synthetic data's end
    handle_ttl_s: int = 24 * 3600
    demo_concepts: bool = (
        False  # seed two approved 'gold' concepts so the ambiguity prompt can be tried
    )

    @property
    def synth_dir(self) -> Path:
        return self.data_dir / "synth"

    @property
    def store_dir(self) -> Path:
        return self.data_dir / "store"

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ.get
        cfg = env("ELLA_SEARCH_INDEX_CONFIG")
        return cls(
            data_dir=Path(env("ELLA_DATA_DIR", "data")),
            synth_seed=int(env("ELLA_SYNTH_SEED", "7")),
            max_repair_rounds=int(env("ELLA_MAX_REPAIR_ROUNDS", "2")),
            insecure_dev=env("ELLA_INSECURE_DEV") == "1",
            auth_tokens=env("ELLA_API_TOKENS", ""),
            jwt_issuer=env("ELLA_JWT_ISSUER"),
            jwt_audience=env("ELLA_JWT_AUDIENCE"),
            jwt_jwks_url=env("ELLA_JWT_JWKS_URL"),
            jwt_role_claim=env("ELLA_JWT_ROLE_CLAIM", "roles"),
            jwt_jwks_max_stale_s=float(v) if (v := env("ELLA_JWT_JWKS_MAX_STALE_S")) else None,
            search_index_config=Path(cfg) if cfg else None,
            privilege_ttl_days=int(env("ELLA_PRIVILEGE_ACK_DAYS", "90")),
            privilege_recheck_s=int(env("ELLA_PRIVILEGE_RECHECK_S", "900")),
            as_of=env("ELLA_AS_OF"),
            handle_ttl_s=int(env("ELLA_HANDLE_TTL_S", str(24 * 3600))),
            demo_concepts=env("ELLA_DEMO_CONCEPTS") == "1",
        )
