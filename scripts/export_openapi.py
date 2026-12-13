"""Write the OpenAPI document to docs/openapi.json (evidence artefact)."""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def main() -> int:
    settings = Settings(database_url="sqlite+pysqlite:///:memory:")
    app = create_app(settings=settings)
    spec = app.openapi()
    target = ROOT / "docs" / "openapi.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("openapi paths=" + str(len(spec["paths"])))
    print("openapi schemas=" + str(len(spec["components"]["schemas"])))
    print("written=" + target.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
