"""Python over result handles, in a child process with no network and no view of the host.

Isolation, strongest first:

  bwrap   bubblewrap: new user, mount, PID, network, IPC and UTS namespaces; all capabilities
          dropped; an empty root with only the Python runtime and the analysis libraries bound
          read-only; a size-limited tmpfs as the only writable path; killed with its parent.
  weak    a plain subprocess with resource limits and the in-process guards only. No filesystem
          or network isolation. For development machines without bubblewrap. It must be asked
          for by name (`allow_weak=True`); by default a missing strong backend is an error.

In both, the child sets CPU, address space, file size, open file and process limits, runs the
user code behind an import allow-list and an audit hook (see sandbox_runner.py), and is killed
at the wall-clock limit together with its process group.

Not provided: a seccomp syscall filter, a cgroup memory ceiling (the address-space rlimit is a
cruder stand-in), or protection from a kernel bug. A container with `--network none` is a
reasonable alternative where bubblewrap is not installed; it is not implemented here.

The sandbox is given masked rows only. It never holds a value the model may not see, so even
a full escape finds tokens and numbers.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import sysconfig
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

_RUNNER = Path(__file__).with_name("sandbox_runner.py")
_MARK = "@@ELLA-RESULT@@"
_LIBS = ("numpy", "pandas", "networkx", "dateutil", "python_dateutil", "pytz", "tzdata", "six")


class SandboxUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class SandboxLimits:
    wall_s: float = 20.0
    cpu_s: int = 10
    memory_bytes: int = 1_500_000_000
    file_bytes: int = 8_000_000
    nproc: int = 32
    max_output_bytes: int = 20_000
    max_result_bytes: int = 200_000
    max_input_bytes: int = 20_000_000
    scratch_bytes: int = 16_000_000


@dataclass
class SandboxResult:
    status: str  # ok | error | timeout | killed | unavailable
    error: str = ""
    stdout: str = ""
    result: Any = None
    result_rows: list[dict[str, Any]] | None = None
    backend: str = ""
    wall_s: float = 0.0
    notes: list[str] = field(default_factory=list)


class CodeRunner(Protocol):
    backend: str

    def run(self, code: str, inputs: dict[str, list[dict[str, Any]]]) -> SandboxResult: ...
    def describe(self) -> dict[str, Any]: ...


def site_libs() -> list[Path]:
    """Directories of the analysis libraries that are installed, from the running interpreter."""
    roots = {Path(sysconfig.get_paths()[k]) for k in ("purelib", "platlib")}
    found: list[Path] = []
    for r in roots:
        for entry in sorted(r.glob("*")):
            base = entry.name.split(".")[0].split("-")[0]
            if base in _LIBS or entry.name.startswith(tuple(f"{x}.libs" for x in _LIBS)):
                found.append(entry)
    return found


def _version_of(python: str) -> tuple[int, int] | None:
    try:
        p = subprocess.run(  # noqa: S603
            [python, "-I", "-c", "import sys; print(*sys.version_info[:2])"],
            capture_output=True, text=True, timeout=10, check=True, env={},
        )  # fmt: skip
        major, minor = p.stdout.split()
        return int(major), int(minor)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _interpreter() -> str:
    """The system Python when it is the same minor version as this process, since the analysis
    libraries come from here and their compiled parts load into no other. If not (a newer system
    Python than the project's), the base interpreter behind this process."""
    system = "/usr/bin/python3"
    if Path(system).exists() and _version_of(system) == sys.version_info[:2]:
        return system
    return os.path.realpath(getattr(sys, "_base_executable", "") or sys.executable)


def _interpreter_binds(python: str) -> list[str]:
    """For an interpreter outside /usr: its binary, its standard library and its shared library,
    read-only and nothing else from the directory it was installed in."""
    real = Path(os.path.realpath(python))
    if real.is_relative_to("/usr"):
        return []
    version = _version_of(str(real))
    if version is None:
        return []
    lib = real.parent.parent / "lib"
    wanted = [real, lib / "python{}.{}".format(*version), *sorted(lib.glob("libpython*.so*"))]
    return [arg for p in wanted if p.exists() for arg in ("--ro-bind", str(p), str(p))]


class Sandbox:
    def __init__(
        self,
        limits: SandboxLimits = SandboxLimits(),
        *,
        allow_weak: bool = False,
        python: str | None = None,
    ) -> None:
        self.limits = limits
        self._python = python or _interpreter()
        bwrap = shutil.which("bwrap")
        self._bwrap = bwrap if bwrap and self._bwrap_works(bwrap) else None
        if self._bwrap is None and not allow_weak:
            raise SandboxUnavailable(
                "no strong sandbox backend (bubblewrap with user namespaces) on this host; "
                "pass allow_weak=True to use the weak backend, which has no isolation"
            )
        self.backend = "bwrap" if self._bwrap else "weak"

    def _bwrap_works(self, bwrap: str) -> bool:
        try:
            p = subprocess.run(  # noqa: S603
                [bwrap, "--unshare-all", "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib",
                 "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/bin", "/bin", "/usr/bin/true"],
                capture_output=True, timeout=10, check=False,
            )  # fmt: skip
            return p.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def describe(self) -> dict[str, Any]:
        strong = self.backend == "bwrap"
        return {
            "backend": self.backend,
            "network": "none (own network namespace)" if strong else "not isolated",
            "filesystem": "empty root, runtime and libraries read-only, tmpfs scratch"
            if strong
            else "not isolated; audit hook only",
            "capabilities_dropped": strong,
            "pid_namespace": strong,
            "seccomp": False,
            "cgroup_memory": False,
            "rlimits": ["cpu", "address space", "file size", "open files", "processes", "core"],
            "libraries": sorted({p.name.split(".")[0].split("-")[0] for p in site_libs()}),
        }

    # ---- running ------------------------------------------------------------------------
    def run(self, code: str, inputs: dict[str, list[dict[str, Any]]]) -> SandboxResult:
        lim = self.limits
        if len(code) > 50_000:
            return SandboxResult("error", "code is too long", backend=self.backend)
        libs = site_libs()
        scratch_in_child = "/scratch" if self._bwrap else tempfile.mkdtemp(prefix="ella-sbx-")
        job = {
            "code": code,
            "inputs": inputs,
            "scratch": scratch_in_child,
            "lib_paths": ["/opt/site"] if self._bwrap else [str(p.parent) for p in libs[:1]],
            "preload": sorted({p.name.split(".")[0] for p in libs} & {"numpy", "pandas", "networkx"}),
            "max_output_bytes": lim.max_output_bytes,
            "limits": {
                "cpu_s": lim.cpu_s, "memory_bytes": lim.memory_bytes, "file_bytes": lim.file_bytes,
                "nproc": lim.nproc,
            },
        }  # fmt: skip
        payload = json.dumps(job, default=str)
        if len(payload) > lim.max_input_bytes:
            return SandboxResult(
                "error", "inputs are too large for the sandbox", backend=self.backend
            )
        cmd = self._command(libs)
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "OPENBLAS_NUM_THREADS": "1",
               "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "PYTHONHASHSEED": "0",
               "HOME": "/nonexistent", "PYTHONDONTWRITEBYTECODE": "1"}  # fmt: skip
        try:
            proc = subprocess.Popen(  # noqa: S603
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env=env, cwd="/", start_new_session=True,
            )  # fmt: skip
        except OSError as e:
            return SandboxResult(
                "unavailable", f"could not start: {type(e).__name__}", backend=self.backend
            )
        import time

        t0 = time.monotonic()
        try:
            out, _ = proc.communicate(payload.encode(), timeout=lim.wall_s)
            timed_out = False
        except subprocess.TimeoutExpired:
            self._kill(proc)
            out, _ = proc.communicate()
            timed_out = True
        finally:
            self._kill(proc)
            if not self._bwrap:
                shutil.rmtree(scratch_in_child, ignore_errors=True)
        wall = time.monotonic() - t0
        if timed_out:
            return SandboxResult(
                "timeout", f"stopped after {lim.wall_s:g} s", backend=self.backend, wall_s=wall
            )
        text = out[: lim.max_result_bytes * 4].decode("utf-8", "replace")
        idx = text.rfind(_MARK)
        if idx < 0:
            sig = -proc.returncode if proc.returncode and proc.returncode < 0 else 0
            why = signal.Signals(sig).name if sig else f"exit {proc.returncode}"
            return SandboxResult(
                "killed",
                f"the process ended without a result ({why})",
                backend=self.backend,
                wall_s=wall,
            )
        try:
            body = json.loads(text[idx + len(_MARK) :])
        except ValueError:
            return SandboxResult(
                "error", "the result was not valid", backend=self.backend, wall_s=wall
            )
        rows = body.get("result_rows")
        return SandboxResult(
            body.get("status", "error"),
            str(body.get("error", ""))[:400],
            str(body.get("stdout", ""))[: lim.max_output_bytes],
            _cap(body.get("result"), lim.max_result_bytes),
            rows[:2000] if isinstance(rows, list) else None,
            self.backend,
            wall,
        )

    def _command(self, libs: list[Path]) -> list[str]:
        if not self._bwrap:
            return [sys.executable, "-I", str(_RUNNER)]
        cmd = [
            self._bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib",
            "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/bin", "/bin",
            "--proc", "/proc", "--dev", "/dev",
            "--size", str(self.limits.scratch_bytes), "--tmpfs", "/scratch",
            "--ro-bind", str(_RUNNER), "/sandbox/runner.py", "--chdir", "/scratch",
        ]  # fmt: skip
        for p in libs:
            cmd += ["--ro-bind", str(p), f"/opt/site/{p.name}"]
        python = os.path.realpath(self._python)
        cmd += _interpreter_binds(python)
        return [*cmd, python, "-I", "/sandbox/runner.py"]

    @staticmethod
    def _kill(proc: subprocess.Popen[bytes]) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)


def _cap(value: Any, limit: int) -> Any:
    try:
        text = json.dumps(value, default=str)
    except (TypeError, ValueError):
        return None
    return value if len(text) <= limit else {"truncated": True, "preview": text[:1000]}
