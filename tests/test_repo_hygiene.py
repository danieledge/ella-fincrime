"""Import boundaries from PLAN.md section 4 (rows 2 and 3) and a few house rules."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIRS = ["packages", "connectors", "services", "synth"]
ORCH = ROOT / "packages" / "ella-orchestration"
LANGGRAPH_ALLOWED = {"langgraph.graph", "langgraph.runtime"}


def py_files(*dirs: str) -> list[Path]:
    return [p for d in dirs for p in (ROOT / d).rglob("*.py") if ".venv" not in p.parts]


def imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return found


def test_only_the_orchestration_package_imports_langgraph() -> None:
    offenders = [
        p
        for p in py_files(*SRC_DIRS)
        if ORCH not in p.parents and any(m.split(".")[0] == "langgraph" for m in imports(p))
    ]
    assert offenders == []


def test_langgraph_imports_use_the_allow_list_and_nothing_pulls_in_langchain() -> None:
    for p in py_files(*SRC_DIRS, "tests", "tools"):
        mods = imports(p)
        assert not {m for m in mods if m.split(".")[0].startswith("langchain")}, p
        if ORCH in p.parents:
            lg = {m for m in mods if m.split(".")[0] == "langgraph"}
            assert lg <= LANGGRAPH_ALLOWED, (p, lg)


def test_no_package_imports_a_sibling_it_does_not_declare() -> None:
    deps = {
        "ella_domain": set(),
        "ella_audit": {"ella_domain"},
        "ella_connector_sdk": {"ella_domain"},
        "ella_tools": {"ella_domain", "ella_connector_sdk", "ella_vault"},
        "ella_llm": {"ella_domain", "ella_connector_sdk", "ella_vault"},
        "ella_vault": {"ella_domain", "ella_connector_sdk"},
        "ella_concepts": {"ella_domain", "ella_connector_sdk"},
        "ella_orchestration": {
            "ella_domain",
            "ella_tools",
            "ella_llm",
            "ella_concepts",
            "ella_connector_sdk",
            "ella_vault",
        },
    }
    for pkg, allowed in deps.items():
        d = next((ROOT / "packages").glob("*")).parent
        folder = next(p for p in d.iterdir() if p.name.replace("-", "_") == pkg)
        for f in folder.rglob("src/**/*.py"):
            used = {m.split(".")[0] for m in imports(f) if m.split(".")[0].startswith("ella_")} - {
                pkg
            }
            assert used <= allowed, (f, used - allowed)


def test_domain_package_imports_only_the_standard_library() -> None:
    import sys

    std = sys.stdlib_module_names
    for f in (ROOT / "packages" / "ella-domain" / "src").rglob("*.py"):
        for m in imports(f):
            assert m.split(".")[0] in std or m.split(".")[0] == "ella_domain", (f, m)


def test_no_em_dashes_in_files_this_slice_owns() -> None:
    files = [p for p in py_files(*SRC_DIRS, "tests", "tools")]
    files += [
        ROOT / "conftest.py",
        ROOT / "THIRD_PARTY.md",
        *sorted((ROOT / "docs" / "adr").glob("*.md")),
    ]
    files += list((ROOT / ".github" / "workflows").glob("python.yml"))
    bad = [p for p in files if p.exists() and chr(0x2014) in p.read_text(encoding="utf-8")]
    assert bad == []
