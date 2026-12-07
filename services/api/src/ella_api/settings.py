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
    # Shadow mode (docs/adr/0130, 0131). The floors are the loosest pass criteria a release may use.
    shadow_required: bool = False  # true: no activation without a shadow period
    shadow_sample_rate: float = 0.2  # share of real asks a release in shadow is also run on
    shadow_min_compared: int = 30
    shadow_min_agreement: float = 0.99
    shadow_queue: int = 200  # comparisons waiting; more are dropped and counted
    # Free text (docs/adr/0040, 0080). Nothing set means free text is withheld from every model.
    free_text_pipeline: str = ""  # a name from ella_vault.freetext_eval.build_pipelines
    free_text_qualification: Path | None = None  # the file `freetext_eval --qualify` wrote
    free_text_ner_models: tuple[str, ...] = ()  # spaCy models the pipeline needs, if any
    free_text_min_recall: float = 0.95
    free_text_min_samples: int = 300
    free_text_bound: str = "wilson_lower"  # or "point"
    free_text_instruction: str = "scrub"  # or "gate": withhold the typed question as well

    # Exploration of a source nobody has modelled (docs/poc-demo.md). Off unless one of the first
    # two is set. The model is "scripted" (offline, demo data only) or "claude-cli" (development
    # only, and ELLA_DEV_CLAUDE_CLI=1 as well).
    explore_demo: bool = False
    explore_db: Path | None = None
    explore_source: str = "bank"
    explore_model: str = "scripted"
    explore_cli_model: str = ""
    explore_scripted_delay_s: float = 0.0

    @property
    def explore_enabled(self) -> bool:
        return self.explore_demo or self.explore_db is not None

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
        qual = env("ELLA_FREE_TEXT_QUALIFICATION")
        explore_db = env("ELLA_EXPLORE_DB")
        return cls(
            explore_demo=env("ELLA_EXPLORE_DEMO") == "1",
            explore_db=Path(explore_db) if explore_db else None,
            explore_source=env("ELLA_EXPLORE_SOURCE", "bank"),
            explore_model=env("ELLA_EXPLORE_MODEL", "scripted"),
            explore_cli_model=env("ELLA_EXPLORE_CLI_MODEL", ""),
            explore_scripted_delay_s=float(env("ELLA_EXPLORE_SCRIPTED_DELAY_S", "0")),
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
            shadow_required=env("ELLA_SHADOW_REQUIRED") == "1",
            shadow_sample_rate=float(env("ELLA_SHADOW_SAMPLE_RATE", "0.2")),
            shadow_min_compared=int(env("ELLA_SHADOW_MIN_COMPARED", "30")),
            shadow_min_agreement=float(env("ELLA_SHADOW_MIN_AGREEMENT", "0.99")),
            shadow_queue=int(env("ELLA_SHADOW_QUEUE", "200")),
            free_text_pipeline=env("ELLA_FREE_TEXT_PIPELINE", ""),
            free_text_qualification=Path(qual) if qual else None,
            free_text_ner_models=tuple(
                m.strip() for m in env("ELLA_FREE_TEXT_NER_MODELS", "").split(",") if m.strip()
            ),
            free_text_min_recall=float(env("ELLA_FREE_TEXT_MIN_RECALL", "0.95")),
            free_text_min_samples=int(env("ELLA_FREE_TEXT_MIN_SAMPLES", "300")),
            free_text_bound=env("ELLA_FREE_TEXT_BOUND", "wilson_lower"),
            free_text_instruction=env("ELLA_FREE_TEXT_INSTRUCTION", "scrub"),
        )
