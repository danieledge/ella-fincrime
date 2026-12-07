"""Record one scripted run of each use case, one promotion and one hunt through the API, as the
web mock's fixture. Run from the repository root."""
import json, sys, tempfile, time, logging
from pathlib import Path
sys.path.insert(0, "services/api/tests")
sys.path.insert(0, ".")
logging.disable(logging.WARNING)
from conftest import SPEC, hdr
from ella_api import Settings, create_app
from fastapi.testclient import TestClient

c = TestClient(create_app(Settings(data_dir=Path(tempfile.mkdtemp()), auth_tokens=SPEC, explore_demo=True)))
get = lambda p, w="ann": c.get(p, headers=hdr(w)).json()
def post(p, b=None, w="ann"):
    r = c.post(p, json=b, headers=hdr(w)); assert r.status_code < 300, r.text; return r.json()
out = {"sources": get("/explore/sources"), "useCases": get("/explore/use-cases"), "runs": {}, "handles": {}}
for uc in ("explore", "qa_review"):
    run = post("/explore/runs", {"source": "bank", "use_case": uc})
    while True:
        rec = get(f"/explore/runs/{run['run_id']}")
        if rec["run"]["status"] != "running": break
        time.sleep(0.1)
    out["runs"][uc] = rec
    for e in rec["events"]:
        if e["event"] == "query":
            page = get(f"/handles/{e['handle']}/rows?limit=200")
            out["handles"][e["handle"]] = {**page, "rows": page["rows"][:120]}
rid = out["runs"]["explore"]["run"]["run_id"]
fid = next(e["finding"]["id"] for e in out["runs"]["explore"]["events"] if e["event"] == "finding")
draft = post(f"/explore/runs/{rid}/findings/{fid}/promote", {})
out["draft"] = draft
base = f"/explore/concepts/{draft['id']}/versions/{draft['version']}"
post(base + "/submit"); post(base + "/approve", w="carol")
hunt = post("/explore/hunts", {"concept_id": draft["id"]})
out["hunt"] = hunt
page = get(f"/handles/{hunt['handle']}/rows?limit=200")
out["handles"][hunt["handle"]] = page
Path("web/packages/api-client/src/mock/explore-fixture.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
