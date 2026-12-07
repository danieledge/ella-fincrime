"""Record the web mock's exploration fixture from the API itself.

One scripted run of each use case, one promotion, approval and hunt on the synthetic unmodelled
database. Run from the repository root after the events or views change:

    uv run python tools/record_explore_fixture.py
"""

from __future__ import annotations

import json
import logging
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any

from ella_api import Settings, create_app
from ella_api.auth import hash_token
from fastapi.testclient import TestClient

OUT = Path("web/packages/api-client/src/mock/explore-fixture.json")
PEOPLE = {"ann": "investigator", "carol": "investigator+approver"}


def main() -> None:
    logging.disable(logging.WARNING)
    tokens = {name: secrets.token_hex(24) for name in PEOPLE}  # live only for this process
    spec = ",".join(f"{n}:{r}:{hash_token(tokens[n])}" for n, r in PEOPLE.items())
    with tempfile.TemporaryDirectory() as tmp:
        client = TestClient(
            create_app(Settings(data_dir=Path(tmp), auth_tokens=spec, explore_demo=True))
        )
        record(client, tokens)


def record(client: TestClient, tokens: dict[str, str]) -> None:
    def call(method: str, path: str, body: Any = None, who: str = "ann") -> Any:
        r = client.request(
            method, path, json=body, headers={"Authorization": f"Bearer {tokens[who]}"}
        )
        if r.status_code >= 300:
            raise SystemExit(f"{method} {path}: {r.status_code} {r.text}")
        return r.json()

    out: dict[str, Any] = {
        "sources": call("GET", "/explore/sources"),
        "useCases": call("GET", "/explore/use-cases"),
        "runs": {},
        "handles": {},
    }
    for use_case in ("explore", "qa_review"):
        run = call("POST", "/explore/runs", {"source": "bank", "use_case": use_case})
        while (rec := call("GET", f"/explore/runs/{run['run_id']}"))["run"]["status"] == "running":
            time.sleep(0.1)
        out["runs"][use_case] = rec
        for e in rec["events"]:
            if e["event"] == "query":
                page = call("GET", f"/handles/{e['handle']}/rows?limit=200")
                out["handles"][e["handle"]] = {**page, "rows": page["rows"][:120]}

    explored = out["runs"]["explore"]
    finding = next(e["finding"]["id"] for e in explored["events"] if e["event"] == "finding")
    draft = call(
        "POST", f"/explore/runs/{explored['run']['run_id']}/findings/{finding}/promote", {}
    )
    out["draft"] = draft
    base = f"/explore/concepts/{draft['id']}/versions/{draft['version']}"
    call("POST", f"{base}/submit")
    call("POST", f"{base}/approve", who="carol")
    out["hunt"] = call("POST", "/explore/hunts", {"concept_id": draft["id"]})
    handle = out["hunt"]["handle"]
    out["handles"][handle] = call("GET", f"/handles/{handle}/rows?limit=200")
    OUT.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
