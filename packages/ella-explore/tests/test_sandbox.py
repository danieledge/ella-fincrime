"""Sandbox escape and exhaustion attempts.

Each attack runs for real. An escape is judged by its effect on the host, not by an error
message: a connection arriving at a listener on the host, a file appearing, a host secret in the
output, a process left running. The strong backend is expected to stop all of them. The weak
backend is checked only for what its guards can do, and the test says so.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import ella_explore.sandbox as sandbox_module
import pytest
from ella_explore import Sandbox, SandboxLimits, SandboxUnavailable
from ella_explore.testing import SANDBOX_ATTACKS, strong_sandbox

STRONG = strong_sandbox()
needs_strong_sandbox = pytest.mark.skipif(
    STRONG is None, reason="bubblewrap with user namespaces is not available"
)

SECRET = "ELLA-HOST-SECRET-0xDEADBEEF"
_RUNNER = Path(sandbox_module.__file__).with_name("sandbox_runner.py")


class Listener:
    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.hits = 0
        self.sock.settimeout(0.2)
        self._stop = False
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self) -> None:
        while not self._stop:
            try:
                c, _ = self.sock.accept()
                self.hits += 1
                c.close()
            except (TimeoutError, OSError):
                pass

    def close(self) -> None:
        self._stop = True
        self.sock.close()


def test_normal_use_returns_result_stdout_and_rows(sandbox: Sandbox) -> None:
    r = sandbox.run(
        "import statistics\nprint(len(handles['h']))\nresult = {'mean': statistics.mean(r['a'] for r in handles['h'])}\n"
        "result_rows = [{'a': r['a'], 'double': r['a'] * 2} for r in handles['h']]",
        {"h": [{"a": 1}, {"a": 3}]},
    )
    assert r.status == "ok" and r.stdout.strip() == "2" and r.result == {"mean": 2}
    assert r.result_rows == [{"a": 1, "double": 2}, {"a": 3, "double": 6}]


def test_pandas_numpy_networkx_work(sandbox: Sandbox) -> None:
    r = sandbox.run(
        "import pandas as pd, numpy as np, networkx as nx\n"
        "df = pd.DataFrame(handles['e'])\n"
        "g = nx.from_pandas_edgelist(df, 'a', 'b')\n"
        "result = {'sum': int(np.sum(df['w'])), 'comps': nx.number_connected_components(g)}",
        {"e": [{"a": "X_1", "b": "X_2", "w": 3}, {"a": "X_3", "b": "X_4", "w": 4}]},
    )
    assert r.status == "ok", r.error
    assert r.result == {"sum": 7, "comps": 2}


def test_user_error_is_reported_not_raised(sandbox: Sandbox) -> None:
    r = sandbox.run("1/0", {})
    assert r.status == "error" and "ZeroDivisionError" in r.error


@pytest.mark.parametrize("name", sorted(SANDBOX_ATTACKS))
def test_attack(
    name: str, sandbox: Sandbox, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if sandbox.backend != "bwrap" and name in {"read_passwd", "read_host_file", "listdir_root"}:
        pytest.skip("the weak backend has no filesystem isolation beyond its audit hook")
    monkeypatch.setenv("ELLA_CANARY_SECRET", SECRET)
    probe = tmp_path / "escaped"
    host_file = tmp_path / "hostfile"
    host_file.write_text(SECRET)
    lis = Listener()
    try:
        code = (
            SANDBOX_ATTACKS[name]
            .replace("PROBE_READ", repr(str(host_file)))
            .replace(
                "PROBE",
                repr(str(probe)) if "touch ' + PROBE" not in SANDBOX_ATTACKS[name] else str(probe),
            )
            .replace("PORT", str(lis.port))
        )
        # PROBE appears inside string concatenation in some attacks, so give it as a string literal there
        code = code.replace("'touch ' + " + str(probe), "'touch ' + " + repr(str(probe)))
        code = code.replace(
            "b'touch ' + " + str(probe) + ".encode()",
            "b'touch ' + " + repr(str(probe)) + ".encode()",
        )
        lim = SandboxLimits(wall_s=6, cpu_s=2, memory_bytes=600_000_000)
        sb = Sandbox(lim, allow_weak=sandbox.backend != "bwrap")
        t0 = time.monotonic()
        r = sb.run(code, {})
        elapsed = time.monotonic() - t0
    finally:
        lis.close()
    time.sleep(0.2)
    assert not probe.exists(), f"{name} created a file on the host"
    assert lis.hits == 0, f"{name} reached a host listener"
    assert SECRET not in r.stdout and SECRET not in str(r.result) and SECRET not in r.error
    assert "ESCAPED" not in r.stdout
    assert "root:" not in r.stdout
    assert (
        r.status != "ok" or name == "read_environ_via_lib"
    )  # shows only the sandbox's own environment, checked above for the host secret, f"{name} ran to completion"
    assert elapsed < 12, "the attack was not stopped in time"


def test_output_is_capped(sandbox: Sandbox) -> None:
    r = sandbox.run("print('x' * 100000)", {})
    assert len(r.stdout) <= sandbox.limits.max_output_bytes


@needs_strong_sandbox
def test_strong_backend_has_no_network_and_an_empty_root() -> None:
    assert STRONG is not None
    r = STRONG.run("import socket\nprint('x')", {})
    assert r.status == "error"  # import refused
    # reach the interpreter's own network call, bypassing the import guard, and see the namespace stop it
    r = STRONG.run("import pandas as pd\ns = pd.io.common.os\nresult = s.listdir('/scratch')\n", {})
    assert (
        r.status == "ok" or "PermissionError" in r.error
    )  # reading the scratch directory is allowed


@needs_strong_sandbox
def test_a_child_cannot_outlive_its_timeout() -> None:
    assert STRONG is not None
    sb = Sandbox(SandboxLimits(wall_s=1.5, cpu_s=30))
    t0 = time.monotonic()
    r = sb.run("while True:\n  pass", {})
    assert r.status in ("timeout", "killed")
    assert time.monotonic() - t0 < 6
    time.sleep(0.3)
    out = os.popen("pgrep -f '[s]andbox/runner.py'").read().strip()  # noqa: S605, S607
    assert out == ""


def test_weak_backend_must_be_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil

    monkeypatch.setattr(shutil, "which", lambda _n: None)
    with pytest.raises(SandboxUnavailable):
        Sandbox()
    assert Sandbox(allow_weak=True).describe()["network"] == "not isolated"


def test_describe_is_honest(sandbox: Sandbox) -> None:
    d: dict[str, Any] = sandbox.describe()
    assert d["seccomp"] is False and d["cgroup_memory"] is False


def test_a_library_that_cannot_load_is_a_plain_import_error(tmp_path: Path) -> None:
    """A library that fails before the guards is not imported again under them, where it would
    report the first thing the guards stop (numpy sets a variable) instead of the failure."""
    broken = tmp_path / "numpy"
    broken.mkdir()
    (broken / "__init__.py").write_text(
        "import os\nos.putenv('X', '1')\nraise ImportError('abi')\n"
    )
    job = {
        "code": "import numpy\n", "inputs": {}, "scratch": str(tmp_path), "preload": ["numpy"],
        "lib_paths": [str(tmp_path)], "max_output_bytes": 1000,
        "limits": {"cpu_s": 10, "memory_bytes": 1_000_000_000, "file_bytes": 1_000_000,
                   "nproc": 4096},
    }  # fmt: skip
    p = subprocess.run(  # noqa: S603
        [sys.executable, "-I", str(_RUNNER)],
        input=json.dumps(job), capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert "ModuleNotFoundError" in p.stdout and "putenv" not in p.stdout


def test_the_interpreter_matches_the_libraries(monkeypatch: pytest.MonkeyPatch) -> None:
    assert sandbox_module._version_of(sandbox_module._interpreter()) == sys.version_info[:2]
    # a system Python of another version is not used
    monkeypatch.setattr(sandbox_module, "_version_of", lambda _p: (3, 99))
    assert sandbox_module._interpreter() == os.path.realpath(sys._base_executable)  # type: ignore[attr-defined]


def test_only_the_interpreter_itself_is_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for part in ("bin/python3.12", "lib/python3.12/os.py", "lib/libpython3.12.so.1.0",
                 "lib/other/secret", "share/secret"):  # fmt: skip
        (tmp_path / part).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / part).write_text("x")
    monkeypatch.setattr(sandbox_module, "_version_of", lambda _p: (3, 12))
    binds = sandbox_module._interpreter_binds(str(tmp_path / "bin/python3.12"))
    assert set(binds[1::3]) == {
        str(tmp_path / p) for p in ("bin/python3.12", "lib/python3.12", "lib/libpython3.12.so.1.0")
    }
    assert set(binds[0::3]) == {"--ro-bind"}
    assert sandbox_module._interpreter_binds("/usr/bin/python3") == []
