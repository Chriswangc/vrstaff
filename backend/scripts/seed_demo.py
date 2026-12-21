"""幂等演示数据入口：同时准备设备运维与客户经营两条主线。

所有记录均为合成数据，可重复执行。脚本只写本地/测试数据库，生产部署不要调用。
运行：cd backend && python scripts/seed_demo.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from scripts.seed_crm import seed_crm  # noqa: E402
from scripts.seed_equipment_ops import seed_equipment_ops  # noqa: E402


def seed_demo() -> dict[str, object]:
    """写入或刷新演示记录；不创建账号，也不修改生产业务配置。"""
    equipment = seed_equipment_ops()
    customer = seed_crm()
    return {"equipment_ops": equipment, "customer_operations": customer}


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(seed_demo(), ensure_ascii=False, indent=2))
