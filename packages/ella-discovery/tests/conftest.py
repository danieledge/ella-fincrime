from __future__ import annotations

import pytest
from ella_discovery.testing import Tables, read_world
from ella_synth import World


@pytest.fixture(scope="session")
def tables(world: World) -> Tables:
    return read_world(world.warehouse)
