"""The cost guard counts the table behind an alias."""

from __future__ import annotations

from pathlib import Path

from ella_discovery.testing import write_tables
from ella_domain import MemoryAudit
from ella_explore import SqliteExploreSource
from ella_explore.sources import Scope


def estimate(src: SqliteExploreSource, sql: str) -> int:
    scope = Scope(frozenset(o.name for o in src.objects()), frozenset())
    got = src.prepare(sql, scope, limit=10, resolve=lambda _t: None).estimate.rows_examined
    assert got is not None
    return got


def test_an_alias_is_counted_as_its_table(tmp_path: Path) -> None:
    db = write_tables(
        tmp_path / "c.sqlite",
        {
            "big": [{"k": i, "v": i % 7} for i in range(5000)],
            "tiny": [{"k": i, "v": i} for i in range(3)],
        },
    )
    src = SqliteExploreSource("c", db, audit=MemoryAudit())
    assert estimate(src, "SELECT COUNT(*) AS n FROM big AS b") == 5000
    assert estimate(src, "SELECT COUNT(*) AS n FROM tiny AS t") == 3
    assert estimate(src, "SELECT COUNT(*) AS n FROM big") == 5000
