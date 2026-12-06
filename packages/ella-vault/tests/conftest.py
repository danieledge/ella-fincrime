from __future__ import annotations

from pathlib import Path

import pytest
from ella_domain import MemoryAudit
from ella_vault import Vault
from ella_vault.testing import throwaway_provider


@pytest.fixture
def audit() -> MemoryAudit:
    return MemoryAudit()


@pytest.fixture
def vault(tmp_path: Path, audit: MemoryAudit) -> Vault:
    return Vault(tmp_path / "vault.sqlite", throwaway_provider(), audit=audit, durable=False)
