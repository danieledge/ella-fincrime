from __future__ import annotations

import hashlib
import json
import stat
from pathlib import Path

from ella_synth import generate


def digest(d: Path) -> dict[str, str]:
    return {
        p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(d.rglob("*"))
        if p.is_file()
    }


def test_same_seed_same_bytes_different_seed_differs(tmp_path: Path) -> None:
    generate(tmp_path / "a", seed=3)
    generate(tmp_path / "b", seed=3)
    generate(tmp_path / "c", seed=4)
    assert digest(tmp_path / "a") == digest(tmp_path / "b")
    assert digest(tmp_path / "a") != digest(tmp_path / "c")


def test_regenerating_over_a_read_only_file_works(tmp_path: Path) -> None:
    generate(tmp_path, seed=1)
    w = generate(tmp_path, seed=1)
    assert w.warehouse.exists()


def test_shape_of_the_world(world) -> None:  # type: ignore[no-untyped-def]
    assert len(world.alert_ids) >= 20
    kinds = [v["kind"] for v in world.labels.values()]
    assert kinds.count("hard_negative") >= 5 and kinds.count("true_positive") >= 10
    assert not (stat.S_IMODE(world.warehouse.stat().st_mode) & 0o222)
    alerts = json.loads((world.feed_dir / "tm_alerts.json").read_text())["records"]
    assert {a["alert_id"] for a in alerts} == set(world.alert_ids)
    assert (
        "kind" not in alerts[0] and "expected_disposition" not in alerts[0]
    )  # labels stay out of the feed
