# ruff: noqa: S101, S608  # test-server helper: asserts guard set-up, SQL is built from names this module invented
"""Real servers for the integration tests and the evaluation: OpenSearch and SQL Server in docker.

Test and evaluation tooling only. Nothing in the ask or discovery paths imports this module.
It starts throwaway containers with passwords made up per run, loads the synthetic world (under
the renamed schemas from `testing.py`) with a separate administrator login, creates the accounts
a source owner would create, and offers two ways to see what a client sent: a recording proxy in
front of OpenSearch and a recording `DbApi` wrapper for SQL Server. The connectors themselves
never write; every write in here is the loader's, with its own credentials.

Two containers use about 2 GB between them. They are named `ella-it-*` and removed on stop.
"""

from __future__ import annotations

import http.server
import json
import re
import secrets
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any

import httpx

from .testing import Variant

OS_IMAGE = "opensearchproject/opensearch:2.19.0"
MS_IMAGE = "mcr.microsoft.com/mssql/server:2022-latest"


def docker(
    *args: str, check: bool = True, timeout: float = 600
) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("docker") or "docker"
    return subprocess.run(  # noqa: S603
        [exe, *args], capture_output=True, text=True, check=check, timeout=timeout
    )


def docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return docker("info", check=False, timeout=20).returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


def image_present(image: str) -> bool:
    return docker("image", "inspect", image, check=False).returncode == 0


def container_env(name: str, var: str) -> str | None:
    """A variable of a running container, so a developer can keep one up between test runs."""
    r = docker("inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}", name, check=False)
    if r.returncode != 0:
        return None
    for line in r.stdout.splitlines():
        if line.startswith(var + "="):
            return line.split("=", 1)[1]
    return None


def made_up_password(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(18).replace("-", "x").replace("_", "y")


# =============================================================================================
# OpenSearch
# =============================================================================================
@dataclass
class OsAccess:
    """What the connector needs to reach one account: its name and the password."""

    user: str
    password: str


class OpenSearchServer:
    """One single-node container with the security plugin on."""

    def __init__(self, name: str = "ella-it-os", port: int = 19200) -> None:
        self.name, self.port = name, port
        self.admin_pw = made_up_password("Aa1!")
        self.url = f"https://127.0.0.1:{port}"
        self._admin: httpx.Client | None = None

    # ---- lifecycle ----
    def attach(self) -> bool:
        """Reuse a running container of this name (ELLA_IT_REUSE=1), wiping its data indices."""
        pw = container_env(self.name, "OPENSEARCH_INITIAL_ADMIN_PASSWORD")
        if pw is None:
            return False
        self.admin_pw = pw
        self._admin = None
        self.admin.delete("/*,-.*,-security-auditlog*")
        for kind in ("internalusers/ella_ro", "internalusers/ella_fls", "internalusers/ella_rw"):
            self.admin.delete(f"/_plugins/_security/api/{kind}")
        return True

    def start(self, heap_mb: int = 512, timeout_s: float = 240) -> None:
        docker("rm", "-f", self.name, check=False)
        docker(
            "run", "-d", "--name", self.name, "-p", f"127.0.0.1:{self.port}:9200",
            "-e", "discovery.type=single-node",
            "-e", f"OPENSEARCH_INITIAL_ADMIN_PASSWORD={self.admin_pw}",
            "-e", f"OPENSEARCH_JAVA_OPTS=-Xms{heap_mb}m -Xmx{heap_mb}m",
            OS_IMAGE,
        )  # fmt: skip
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                r = httpx.get(self.url, auth=("admin", self.admin_pw), verify=False, timeout=3)  # noqa: S501
                if r.status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(3)
        raise RuntimeError(
            "opensearch did not start: " + docker("logs", "--tail", "30", self.name).stdout
        )

    def stop(self) -> None:
        if self._admin is not None:
            self._admin.close()
            self._admin = None
        docker("rm", "-f", self.name, check=False)

    @property
    def admin(self) -> httpx.Client:
        if self._admin is None:
            self._admin = httpx.Client(
                base_url=self.url,
                auth=("admin", self.admin_pw),
                verify=False,  # noqa: S501
                timeout=60,
            )
        return self._admin

    # ---- loading (administrator credentials; the connector cannot do any of this) ----
    def create_index(
        self, name: str, mappings: dict[str, Any], *, alias: str | None = None, shards: int = 1
    ) -> None:
        body: dict[str, Any] = {
            "settings": {"number_of_shards": shards, "number_of_replicas": 0},
            "mappings": {"properties": mappings},
        }
        if alias:
            body["aliases"] = {alias: {}}
        r = self.admin.put(f"/{name}", json=body)
        assert r.status_code == 200, r.text

    def bulk(self, index: str, docs: Sequence[dict[str, Any]], *, chunk: int = 5000) -> None:
        for i in range(0, len(docs), chunk):
            lines: list[str] = []
            for d in docs[i : i + chunk]:
                body = {k: v for k, v in d.items() if k != "_id"}
                meta: dict[str, Any] = {"_index": index}
                if "_id" in d:
                    meta["_id"] = d["_id"]
                lines.append(json.dumps({"index": meta}))
                lines.append(json.dumps(body))
            r = self.admin.post(
                "/_bulk", content="\n".join(lines) + "\n",
                headers={"Content-Type": "application/x-ndjson"},
            )  # fmt: skip
            assert r.status_code == 200 and not r.json()["errors"], r.text[:300]
        self.admin.post(f"/{index}/_refresh")

    def make_account(self, user: str, role: str, role_body: dict[str, Any]) -> OsAccess:
        pw = made_up_password("Rr1!")
        for path, body in (
            (f"internalusers/{user}", {"password": pw}),
            (f"roles/{role}", role_body),
            (f"rolesmapping/{role}", {"users": [user]}),
        ):
            r = self.admin.put(f"/_plugins/_security/api/{path}", json=body)
            assert r.status_code in (200, 201), r.text
        return OsAccess(user, pw)

    # ---- server-side evidence ----
    def server_state(self) -> dict[str, Any]:
        """Counters that change when a data index is written to or altered. The server's own
        indices (the security plugin's audit log writes one entry per request) are left out."""
        st = self.admin.get("/_stats/indexing,docs?level=indices").json()["indices"]
        mine = {
            k: v for k, v in st.items() if not k.startswith(".") and not k.startswith("security-")
        }
        meta = self.admin.get(
            "/_cluster/state/metadata?filter_path=metadata.indices.*.version"
        ).json()
        versions = {
            k: v.get("version") for k, v in (meta.get("metadata", {}).get("indices") or {}).items()
            if k in mine
        }  # fmt: skip
        return {
            "index_total": sum(v["total"]["indexing"]["index_total"] for v in mine.values()),
            "delete_total": sum(v["total"]["indexing"]["delete_total"] for v in mine.values()),
            "docs": {
                k: (v["primaries"]["docs"]["count"], v["primaries"]["docs"]["deleted"])
                for k, v in mine.items()
            },
            "index_versions": versions,
        }

    def search_counters(self) -> dict[str, float]:
        stats = self.admin.get("/_nodes/stats/indices/search").json()
        s = next(iter(stats["nodes"].values()))["indices"]["search"]
        return {
            "query_total": s["query_total"],
            "query_time_ms": s["query_time_in_millis"],
            "fetch_total": s["fetch_total"],
            "fetch_time_ms": s["fetch_time_in_millis"],
        }

    def cpu_seconds(self) -> float:
        """Cumulative container CPU time from the cgroup, for a before-and-after delta."""
        out = docker(
            "exec", self.name, "sh", "-c", "cat /sys/fs/cgroup/cpu.stat", check=False
        ).stdout
        m = re.search(r"usage_usec\s+(\d+)", out)
        return int(m.group(1)) / 1e6 if m else float("nan")


@dataclass
class Seen:
    ts: float
    method: str
    path: str
    user: str
    status: int
    bytes_in: int
    bytes_out: int
    size: int | None = None  # `size` of a search body
    has_aggs: bool = False
    total_hits: bool = False  # the request asked for an exact total


class RecordingProxy:
    """A plain HTTP proxy on loopback that forwards to the real server and records each request.

    The connector is pointed here (with `allow_insecure_http`), so the record is of what its own
    request layer actually sent. `delay_s` slows `_search` calls, to test the client timeout.
    """

    def __init__(self, target: str, port: int) -> None:
        self.target, self.port = target, port
        self.seen: list[Seen] = []
        self.delay_s = 0.0
        self._lock = threading.Lock()
        self._client = httpx.Client(verify=False, timeout=120)  # noqa: S501
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a: Any) -> None:
                return

            def _go(self) -> None:
                arrived = time.monotonic()
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                headers = {
                    k: v for k, v in self.headers.items()
                    if k.lower() not in {"host", "content-length", "connection", "accept-encoding"}
                }  # fmt: skip
                auth = self.headers.get("Authorization", "")
                user = ""
                if auth.lower().startswith("basic "):
                    import base64

                    user = base64.b64decode(auth[6:]).decode().split(":", 1)[0]
                if outer.delay_s and "/_search" in self.path:
                    time.sleep(outer.delay_s)
                r = outer._client.request(
                    self.command, outer.target + self.path, content=body, headers=headers
                )
                size: int | None = None
                aggs = total = False
                if body and "/_search" in self.path:
                    try:
                        q = json.loads(body)
                        size = q.get("size")
                        aggs = bool(q.get("aggs") or q.get("aggregations"))
                        total = q.get("track_total_hits") not in (None, False)
                    except ValueError:
                        pass
                with outer._lock:
                    outer.seen.append(
                        Seen(arrived, self.command, self.path.split("?")[0], user,
                             r.status_code, len(body), len(r.content), size, aggs, total)
                    )  # fmt: skip
                try:
                    self.send_response(r.status_code)
                    self.send_header(
                        "Content-Type", r.headers.get("content-type", "application/json")
                    )
                    self.send_header("Content-Length", str(len(r.content)))
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(r.content)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the client gave up (its timeout fired); the request was still recorded

            do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_PATCH = _go

        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> RecordingProxy:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._srv.shutdown()
        self._srv.server_close()
        self._client.close()

    def mark(self) -> int:
        return len(self.seen)

    def since(self, mark: int) -> list[Seen]:
        return self.seen[mark:]

    @staticmethod
    def writes(seen: Sequence[Seen]) -> list[Seen]:
        """Anything that is not a plain read. POST to _search, _count, _msearch and the privilege
        and point-in-time POSTs are reads; everything else with a body verb is a write."""
        reads_post = (
            "/_search",
            "/_count",
            "/_msearch",
            "/_has_privileges",
            "/point_in_time",
            "/_pit",
        )
        out = []
        for s in seen:
            if s.method in {"GET", "HEAD"}:
                continue
            if s.method == "POST" and s.path.endswith(reads_post):
                continue
            out.append(s)
        return out


# =============================================================================================
# SQL Server
# =============================================================================================
class MssqlServer:
    def __init__(
        self, name: str = "ella-it-mssql", port: int = 11433, memory_mb: int = 1536
    ) -> None:
        self.name, self.port, self.memory_mb = name, port, memory_mb
        self.sa_pw = made_up_password("Aa1!")

    def connect(
        self, user: str = "sa", password: str | None = None, database: str = "master"
    ) -> Any:
        import pytds

        return pytds.connect(
            dsn="127.0.0.1", port=self.port, user=user, password=password or self.sa_pw,
            database=database, autocommit=True, login_timeout=5, timeout=300,
        )  # fmt: skip

    def attach(self, database: str, logins: Sequence[str] = ()) -> bool:
        """Reuse a running container of this name (ELLA_IT_REUSE=1), dropping the test database."""
        pw = container_env(self.name, "MSSQL_SA_PASSWORD")
        if pw is None:
            return False
        self.sa_pw = pw
        self.run("master", [
            f"IF DB_ID('{database}') IS NOT NULL BEGIN ALTER DATABASE [{database}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [{database}]; END",
        ])  # fmt: skip
        for (name,) in self.query(
            "master",
            "SELECT name FROM sys.server_principals WHERE name LIKE 'ella[_]%' AND type = 'S'",
        ):
            self.run("master", [f"DROP LOGIN [{name}]"])
        return True

    def start(self, timeout_s: float = 240) -> None:
        docker("rm", "-f", self.name, check=False)
        docker(
            "run", "-d", "--name", self.name, "-p", f"127.0.0.1:{self.port}:1433",
            "-e", "ACCEPT_EULA=Y", "-e", f"MSSQL_SA_PASSWORD={self.sa_pw}",
            "-e", f"MSSQL_MEMORY_LIMIT_MB={self.memory_mb}",
            MS_IMAGE,
        )  # fmt: skip
        deadline = time.monotonic() + timeout_s
        last: Exception | None = None
        while time.monotonic() < deadline:
            try:
                self.connect().close()
                return
            except Exception as e:
                last = e
                time.sleep(3)
        raise RuntimeError(f"sql server did not start: {type(last).__name__}")

    def stop(self) -> None:
        docker("rm", "-f", self.name, check=False)

    def run(
        self, database: str, statements: Sequence[str], params: Sequence[Any] | None = None
    ) -> None:
        c = self.connect(database=database)
        try:
            cur = c.cursor()
            for s in statements:
                cur.execute(s, params) if params else cur.execute(s)
        finally:
            c.close()

    def query(
        self, database: str, sql: str, params: Sequence[Any] | None = None
    ) -> list[tuple[Any, ...]]:
        c = self.connect(database=database)
        try:
            cur = c.cursor()
            cur.execute(sql, params) if params else cur.execute(sql)
            return [tuple(r) for r in cur.fetchall()] if cur.description else []
        finally:
            c.close()

    def make_login(
        self, database: str, user: str, grants: Sequence[str] = (), roles: Sequence[str] = ()
    ) -> str:
        pw = made_up_password("Bb2!")
        self.run("master", [f"CREATE LOGIN [{user}] WITH PASSWORD = '{pw}', CHECK_POLICY = OFF"])
        stmts = [f"CREATE USER [{user}] FOR LOGIN [{user}]"]
        stmts += [f"ALTER ROLE {r} ADD MEMBER [{user}]" for r in roles]
        stmts += list(grants)
        self.run(database, stmts)
        return pw

    def session_cost(self, app: str) -> dict[str, int]:
        """Server-side cost of the sessions an application name opened, while they are open."""
        rows = self.query(
            "master",
            "SELECT COALESCE(SUM(cpu_time),0), COALESCE(SUM(reads),0), COALESCE(SUM(writes),0), "
            "COALESCE(SUM(logical_reads),0), COALESCE(SUM(total_elapsed_time),0), COUNT(*) "
            "FROM sys.dm_exec_sessions WHERE program_name = %s",
            [app],
        )
        cpu, reads, writes, logical, elapsed, n = rows[0]
        return {"cpu_ms": cpu, "reads": reads, "writes": writes, "logical_reads": logical,
                "elapsed_ms": elapsed, "sessions": n}  # fmt: skip

    def write_counters(self, database: str, tables: Sequence[str]) -> dict[str, Any]:
        """Server-side evidence that nothing was changed: change counters and a content checksum."""
        out: dict[str, Any] = {}
        for t in tables:
            # user_updates counts every insert, update and delete since the server started
            upd = self.query(
                "master",
                "SELECT COALESCE(SUM(user_updates),0) FROM sys.dm_db_index_usage_stats "
                "WHERE database_id = DB_ID(%s) AND object_id = OBJECT_ID(%s)",
                [database, f"{database}.{t}"],
            )[0][0]
            rows = self.query(database, f"SELECT COUNT(*), CHECKSUM_AGG(CHECKSUM(*)) FROM {t}")[0]
            out[t] = {"user_updates": upd, "rows": rows[0], "checksum": rows[1]}
        return out

    def statement_log(self, database: str) -> list[str]:
        """Statements still in the plan cache for this database (server-side, not our own record)."""
        rows = self.query(
            "master",
            "SELECT t.text FROM sys.dm_exec_query_stats s CROSS APPLY sys.dm_exec_sql_text(s.sql_handle) t "
            "WHERE t.dbid = DB_ID(%s) OR t.dbid IS NULL",
            [database],
        )
        return [str(r[0]) for r in rows]


class RecordingDb:
    """A `DbApi` that remembers every statement it passed on."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.statements: list[tuple[float, str]] = []
        self.durations: list[float] = []  # seconds each statement took, in step with `statements`

    def execute(
        self, sql: str, params: Sequence[Any], *, fetch: int
    ) -> tuple[list[str], list[tuple[Any, ...]]]:
        t0 = time.monotonic()
        self.statements.append((t0, sql))
        try:
            out: tuple[list[str], list[tuple[Any, ...]]] = self._inner.execute(
                sql, params, fetch=fetch
            )
        finally:
            self.durations.append(time.monotonic() - t0)
        return out

    def close(self) -> None:
        self._inner.close()


_WRITE_WORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|EXEC|EXECUTE|GRANT|REVOKE|DENY|INTO)\b",
    re.I,
)


def write_statements(statements: Sequence[str]) -> list[str]:
    """Statements that contain a write keyword outside of quoted names and strings."""
    quoted = re.compile(r"'(?:[^']|'')*'|\[(?:[^\]]|\]\])*\]")
    return [s for s in statements if _WRITE_WORDS.search(quoted.sub("_", s))]


# ---- SQL Server loading ----------------------------------------------------------------------
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")


def sql_type(values: Sequence[Any]) -> str:
    """A SQL Server column type that fits the values, the way a schema designer might pick it."""
    x = [v for v in values if v is not None]
    if not x:
        return "varchar(50)"
    if all(isinstance(v, bool) for v in x):
        return "bit"
    if all(isinstance(v, int) for v in x):
        return "bigint"
    if all(isinstance(v, int | float) for v in x):
        return "decimal(18,2)"
    if all(isinstance(v, str) for v in x):
        if all(_ISO_DATE.match(v) for v in x):
            return "date"
        if all(_ISO_DT.match(v) for v in x):
            return "datetime2(0)"
        n = max(len(v) for v in x)
        if any(not v.isascii() for v in x):
            return f"nvarchar({max(n, 10)})"
        return f"varchar({max(n, 10)})"
    return "nvarchar(200)"


def _py(v: Any, typ: str) -> Any:
    if v is None:
        return None
    if typ == "date" and isinstance(v, str):
        return date.fromisoformat(v)
    if typ.startswith("datetime2") and isinstance(v, str):
        return datetime.fromisoformat(v)
    if typ.lower().startswith(("nvarchar", "varchar")) and not isinstance(v, str):
        # a multi-row VALUES list takes the type with the highest precedence, so a number
        # among text would turn the whole list numeric and fail on the first real string
        return str(v)
    return v


def load_table(
    srv: MssqlServer, database: str, schema: str, table: str, rows: list[dict[str, Any]],
    *, types: dict[str, str] | None = None, key: str | None = None, indexes: Sequence[str] = (),
    batch: int = 400,
) -> dict[str, str]:  # fmt: skip
    """Create and fill one table. Returns column -> SQL type."""
    cols = list(rows[0])
    tys = {c: (types or {}).get(c) or sql_type([r.get(c) for r in rows]) for c in cols}
    defs = ", ".join(
        f"[{c}] {tys[c]} {'NOT NULL' if c == key else 'NULL'}"
        + (" PRIMARY KEY" if c == key else "")
        for c in cols
    )
    srv.run(database, [f"CREATE TABLE [{schema}].[{table}] ({defs})"])
    for ix in indexes:
        srv.run(database, [f"CREATE INDEX [ix_{table}_{ix}] ON [{schema}].[{table}] ([{ix}])"])
    c = srv.connect(database=database)
    try:
        cur = c.cursor()
        per = max(1, min(batch, 2000 // len(cols)))
        names = ", ".join(f"[{x}]" for x in cols)
        for i in range(0, len(rows), per):
            chunk = rows[i : i + per]
            one = "(" + ", ".join("%s" for _ in cols) + ")"
            params: list[Any] = []
            for r in chunk:
                params.extend(_py(r.get(x), tys[x]) for x in cols)
            cur.execute(
                f"INSERT INTO [{schema}].[{table}] ({names}) VALUES "
                + ", ".join([one] * len(chunk)),
                params,
            )
    finally:
        c.close()
    return tys


# =============================================================================================
# Reshaping a variant for a real backend
# =============================================================================================
@dataclass
class Shaped:
    """A variant rendered for a real server: what to load, the scope to give the connector, and
    the truth under the dataset names discovery will see (a pattern, an alias, a view)."""

    variant: Variant
    scope: list[str]  # dataset names for the discovery run
    notes: list[str] = field(default_factory=list)
    load: Callable[[Any], None] = lambda srv: None
    index_scope: list[str] = field(default_factory=list)  # connector scope patterns (search)
    kinds: dict[str, str] = field(default_factory=dict)


def rename_objects(v: Variant, ren: dict[str, str]) -> Variant:
    """The same variant with some objects known under other names."""

    def r(n: str) -> str:
        return ren.get(n, n)

    return replace(
        v,
        scope=[r(n) for n in v.scope],
        keys={r(n): k for n, k in v.keys.items()},
        entity_of={r(n): e for n, e in v.entity_of.items()},
        truth={r(n): m for n, m in v.truth.items()},
        hard_fields={(r(n), f) for n, f in v.hard_fields},
        expect_transform={
            f"{r(k.split('.', 1)[0])}.{k.split('.', 1)[1]}": x
            for k, x in v.expect_transform.items()
        },
    )
