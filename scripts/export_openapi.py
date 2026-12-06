"""Write the API's OpenAPI document to a file, or check that a file is current.

    uv run python scripts/export_openapi.py web/packages/api-client/openapi.json
    uv run python scripts/export_openapi.py --check web/packages/api-client/openapi.json

The document comes from the app object, not from a running server, so it needs no token and
the schema routes stay switched off in a real deployment. Key order is fixed so the file only
changes when the API does.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path


def build() -> str:
    from ella_api import Settings, create_app

    with tempfile.TemporaryDirectory() as tmp:
        # Any authentication method will do; the document does not depend on it.
        app = create_app(Settings(data_dir=Path(tmp), insecure_dev=True))
        return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    check = "--check" in argv
    paths = [a for a in argv if not a.startswith("--")]
    if len(paths) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    target = Path(paths[0])
    text = build()
    if check:
        if not target.exists() or target.read_text(encoding="utf-8") != text:
            print(f"{target} is stale. Run scripts/gen_api_client.sh and commit the result.")
            return 1
        return 0
    target.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
