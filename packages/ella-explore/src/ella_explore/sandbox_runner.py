"""Runs inside the sandbox child process. Standard library only; read as a script, not imported.

Order matters. Limits are set first, then the import and audit guards, then the job is read from
stdin, the code is run with stdout captured, and one JSON line goes to the real stdout.

What the guards are: layers that stop mistakes and ordinary escape attempts and leave a clear
error. What they are not: the boundary. A determined author of hostile Python can get around
import and audit hooks in a process that runs Python. The boundary is the operating system
sandbox the parent puts this process in (no network, an empty filesystem, no capabilities) and
the resource limits set here. See docs/exploration.md.
"""

from __future__ import annotations

import builtins
import contextlib
import io
import json
import os
import resource
import sys

ALLOWED_IMPORTS = frozenset(
    {
        "math", "statistics", "json", "re", "datetime", "collections", "itertools", "functools",
        "heapq", "bisect", "decimal", "fractions", "string", "textwrap", "random", "operator",
        "typing", "dataclasses", "enum", "csv", "copy", "difflib", "unicodedata", "numbers",
        "time", "calendar", "zoneinfo", "numpy", "pandas", "networkx",
    }
)  # fmt: skip
DENIED_AUDIT = (
    "socket.", "subprocess.", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork",
    "os.forkpty", "os.kill", "os.killpg", "os.putenv", "os.unsetenv", "os.chdir", "os.chroot",
    "os.setuid", "os.setgid", "ctypes.", "mmap.", "fcntl.", "pty.", "shutil.", "urllib.",
    "http.", "ftplib.", "smtplib.", "ssl.", "webbrowser.", "sys.settrace", "sys.setprofile",
    "gc.", "signal.", "resource.", "multiprocessing.", "_thread.start_new_thread",
    "threading.Thread", "ensurepip", "pickle.", "msvcrt.", "winreg.",
)  # fmt: skip
FS_EVENTS = (
    "open", "os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.chmod", "os.chown", "os.link",
    "os.symlink", "os.truncate", "os.listdir", "os.scandir", "os.utime", "os.mkfifo", "os.mknod",
)  # fmt: skip


def set_limits(cfg: dict[str, int]) -> None:
    def lim(which: int, soft: int) -> None:
        with contextlib.suppress(ValueError, OSError):
            resource.setrlimit(which, (soft, soft))

    lim(resource.RLIMIT_CPU, cfg["cpu_s"])
    lim(resource.RLIMIT_AS, cfg["memory_bytes"])
    lim(resource.RLIMIT_FSIZE, cfg["file_bytes"])
    lim(resource.RLIMIT_NOFILE, 64)
    lim(resource.RLIMIT_NPROC, cfg["nproc"])
    lim(resource.RLIMIT_CORE, 0)


def install_guards(read_roots: list[str], write_roots: list[str]) -> None:
    real_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):  # type: ignore[no-untyped-def]
        # Only imports written in the user's code are checked; libraries import what they need.
        caller = sys._getframe(1).f_globals.get("__name__") if level == 0 else None
        if caller == "__sandbox_user__" and name.split(".")[0] not in ALLOWED_IMPORTS:
            raise ImportError(f"import of {name!r} is not allowed here")
        return real_import(name, globals, locals, fromlist, level)

    builtins.__import__ = guarded_import

    def under(path: str, roots: list[str]) -> bool:
        p = os.path.realpath(path)
        return any(p == r or p.startswith(r.rstrip("/") + "/") for r in roots)

    def hook(event: str, args: tuple) -> None:  # type: ignore[type-arg]
        for d in DENIED_AUDIT:
            if event.startswith(d):
                raise PermissionError(f"{event} is not allowed in the sandbox")
        if event in FS_EVENTS and args:
            target = args[0]
            if isinstance(target, bytes):
                target = os.fsdecode(target)
            if isinstance(target, str):
                mode = args[1] if event == "open" and len(args) > 1 else None
                writing = (
                    event != "open"
                    or (isinstance(mode, str) and any(c in mode for c in "wax+"))
                    or (
                        len(args) > 2
                        and isinstance(args[2], int)
                        and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
                    )
                )
                if event in ("os.listdir", "os.scandir") and target == "":
                    return
                roots = (
                    write_roots if (writing and event != "os.listdir") else read_roots + write_roots
                )
                if not under(target, roots):
                    raise PermissionError("filesystem access outside the allowed paths")

    sys.addaudithook(hook)


def main() -> None:
    job = json.loads(sys.stdin.read())
    set_limits(job["limits"])
    sys.path[:0] = job.get("lib_paths", [])
    # import the analysis libraries before the guards, so their own imports run unrestricted
    for mod in ("numpy", "pandas", "networkx"):
        if mod in job.get("preload", []):
            try:
                __import__(mod)
            except Exception:
                # Never retried under the guards, where it would fail with something misleading.
                # User code gets a plain ImportError.
                sys.modules[mod] = None  # type: ignore[assignment]
    stdlib = os.path.dirname(os.__file__)
    read_roots = [
        os.path.realpath(p)
        for p in [
            stdlib,
            *job.get("lib_paths", []),
            sys.prefix,
            "/usr/lib",
            "/usr/share/zoneinfo",
            "/dev/urandom",
            "/dev/null",
            "/proc/self",
            "/proc/cpuinfo",
            "/sys/devices/system/cpu",
            "/etc/localtime",
        ]
    ]
    write_roots = [os.path.realpath(job["scratch"])]
    cap = job["max_output_bytes"]

    class Capped(io.StringIO):
        def write(self, s: str) -> int:
            if self.tell() + len(s) > cap:
                raise OSError("output limit reached")
            return super().write(s)

    cap_out = Capped()
    real_stdout = sys.__stdout__
    sys.stdout = cap_out
    sys.stderr = io.StringIO()
    status, error, result = "ok", "", None
    ns: dict[str, object] = {"__name__": "__sandbox_user__", "handles": job["inputs"]}
    try:
        compiled = compile(job["code"], "<explore>", "exec")
        install_guards(read_roots, write_roots)
        exec(compiled, ns)  # noqa: S102
        result = ns.get("result")
    except BaseException as e:
        status = "error"
        error = f"{type(e).__name__}: {str(e)[:300]}"
    sys.stdout = real_stdout
    rows = ns.get("result_rows")
    try:
        payload = json.dumps(
            {
                "status": status,
                "error": error,
                "stdout": cap_out.getvalue(),
                "result": result,
                "result_rows": rows if isinstance(rows, list) else None,
            },
            default=str,
        )
    except Exception as e:
        payload = json.dumps(
            {
                "status": "error",
                "error": f"result not serialisable: {type(e).__name__}",
                "stdout": cap_out.getvalue(),
                "result": None,
                "result_rows": None,
            }
        )
    out_stream = sys.stdout
    if out_stream is not None:
        out_stream.write("\n@@ELLA-RESULT@@" + payload + "\n")
        out_stream.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
