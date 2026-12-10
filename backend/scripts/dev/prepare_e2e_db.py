"""
================================================================
模块名: scripts/dev/prepare_e2e_db.py
作用: 为 **E2E**（浏览器级 / 后端 E2E）准备**隔离的 PostgreSQL 库**
================================================================
为什么需要它（切片 5 的直接后果）:
  → 业务表 / 向量表 / checkpointer 现在**同在 PostgreSQL** ⇒ "库文件路径"这个
    概念不存在了 ⇒ E2E 的数据库隔离必须从"换路径"变成"**换库**"。
  → SQLite 时代 E2E 靠"临时 .db 文件"天然隔离；PG 时代若不换库，
    E2E 起的**完整 app**（种子 admin / 会话 / 任务 / 审批 / trace）会
    **直接写进生产库** —— 而 admin.spec.ts 还会改 admin 密码。
  ⇒ 库名从生产库名派生（`<生产库名>_e2e`）⇒ 绝不会撞上生产库，
    也与单元测试的 `<生产库名>_test` 分开（两边同时跑不互相踩唯一键）。

做什么:
  1. 建库（不存在时）
  2. `alembic upgrade head`（业务表 + 向量表；checkpointer 的表由 saver 自建）
  3. `--print-dsn` 时把 DSN 打到 stdout（调用方据此注入子进程 env）

运行方式:
    python scripts/dev/prepare_e2e_db.py               # 只准备
    python scripts/dev/prepare_e2e_db.py --print-dsn   # 准备 + 打印 DSN
================================================================
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--print-dsn",
        action="store_true",
        help="把准备好的 DSN 打到 stdout（调用方据此注入子进程 env）",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help=(
            "先删库再建（每轮 E2E 从空库开始）"
            "—— admin 种子是'已存在就跳过'⇒ 旧库里那个 admin 带着上一轮的"
            "随机密码 ⇒ 本轮登录 401（症状是'服务不可用'）"
        ),
    )
    args = parser.parse_args()

    from tests_e2e._isolated_server import e2e_pg_dsn, ensure_e2e_database

    dsn = e2e_pg_dsn()
    ok = ensure_e2e_database(dsn, reset=args.reset)
    if args.print_dsn:
        # ⚠️ DSN 里带凭据 ⇒ 只打给调用方（子进程 env），**不要**打印到用户可见日志。
        print(dsn)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
