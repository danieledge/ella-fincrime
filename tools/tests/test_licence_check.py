from __future__ import annotations

from pathlib import Path

import licence_check as lc
import pytest


def make_dist(root: Path, name: str, version: str = "1.0", **meta: str | list[str]) -> None:
    d = root / f"{name.replace('-', '_')}-{version}.dist-info"
    d.mkdir()
    lines = ["Metadata-Version: 2.4", f"Name: {name}", f"Version: {version}"]
    for key, val in meta.items():
        for v in [val] if isinstance(val, str) else val:
            lines.append(f"{key.replace('_', '-')}: {v}")
    (d / "METADATA").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(root: Path) -> tuple[int, list[str]]:
    deps = lc.load_deps([str(root)])
    _, bad = lc.check(deps)
    return len(bad), [f.name for f in bad]


def test_deliberately_added_gpl_dependency_is_rejected(tmp_path: Path) -> None:
    make_dist(tmp_path, "innocent-lib", License_Expression="MIT")
    make_dist(tmp_path, "evil-gpl-lib", License_Expression="GPL-3.0-only")
    n, names = run(tmp_path)
    assert (n, names) == (1, ["evil-gpl-lib"])
    assert lc.main(["--path", str(tmp_path)]) == 1


def test_clean_environment_passes(tmp_path: Path) -> None:
    make_dist(tmp_path, "a", License_Expression="MIT")
    make_dist(tmp_path, "b", License="Apache License, Version 2.0")
    make_dist(tmp_path, "c", Classifier=["License :: OSI Approved :: BSD License"])
    assert lc.main(["--path", str(tmp_path)]) == 0


@pytest.mark.parametrize(
    "meta",
    [
        {"License_Expression": "AGPL-3.0-or-later"},
        {"License_Expression": "GPL-2.0-only"},
        {"License_Expression": "LGPL-3.0-only"},
        {"License": "GNU General Public License v3 (GPLv3)"},
        {"Classifier": ["License :: OSI Approved :: GNU Affero General Public License v3"]},
        {"License": "Server Side Public License"},
        {"License_Expression": "SSPL-1.0"},
        {"License": "Business Source License 1.1"},
        {"License_Expression": "BUSL-1.1"},
        {"License_Expression": "CC-BY-NC-4.0"},
        {"License": "Creative Commons Attribution-NonCommercial"},
        {"License": "Elastic License 2.0"},
        {"License": "Commons Clause + Apache-2.0"},
        {"License_Expression": "MIT AND GPL-3.0-only"},
        {
            "Classifier": [
                "License :: OSI Approved :: MIT License",
                "License :: OSI Approved :: GNU General Public License v3 (GPLv3)",
            ]
        },
        {},  # no metadata at all
        {"License": "Proprietary"},
    ],
)
def test_non_permissive_or_unknown_is_rejected(
    tmp_path: Path, meta: dict[str, str | list[str]]
) -> None:
    make_dist(tmp_path, "bad-lib", **meta)
    assert run(tmp_path)[0] == 1


@pytest.mark.parametrize(
    "meta",
    [
        {"License_Expression": "MIT OR GPL-2.0-only"},  # the user may pick MIT
        {"License_Expression": "Apache-2.0 OR BSD-2-Clause"},
        {"License_Expression": "MPL-2.0 AND (Apache-2.0 OR MIT)"},
        {"License_Expression": "PSF-2.0"},
        {"License": "ISC"},
    ],
)
def test_permissive_expressions_pass(tmp_path: Path, meta: dict[str, str]) -> None:
    make_dist(tmp_path, "ok-lib", **meta)
    assert run(tmp_path)[0] == 0


def test_named_exception_and_own_packages(tmp_path: Path) -> None:
    make_dist(tmp_path, "psycopg", License_Expression="LGPL-3.0-only")
    make_dist(tmp_path, "ella-domain")  # no licence metadata, skipped
    assert run(tmp_path)[0] == 0


def test_the_current_environment_is_clean() -> None:
    _, bad = lc.check(lc.load_deps())
    assert bad == []
