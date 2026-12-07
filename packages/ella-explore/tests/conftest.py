from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from ella_explore import Sandbox
from ella_explore.testing import Env, make_env, strong_sandbox


@pytest.fixture
def sandbox() -> Sandbox:
    return strong_sandbox() or Sandbox(allow_weak=True)


@pytest.fixture
def env(tmp_path: Path, world: Any, sandbox: Sandbox) -> Env:
    return make_env(tmp_path, world, runner=sandbox)
