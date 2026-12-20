"""M02：从 FastAPI 导出唯一 OpenAPI 快照到 frontend/openapi.json。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
OUTPUT = REPO_ROOT / "frontend" / "openapi.json"


def render() -> str:
    sys.path.insert(0, str(BACKEND_ROOT))
    from app.main import app

    return json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> int:
    OUTPUT.write_text(render(), encoding="utf-8")
    print(f"已写出 {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
