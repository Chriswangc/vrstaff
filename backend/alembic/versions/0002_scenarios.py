"""补一张业务表: scenarios（教学场景清单）

Revision ID: 0002_scenarios
Revises: 0001_baseline
Create Date: 2026-12-10

为什么单独一个 revision 而不是并进 0001?
------------------------------------
0001 已经在本机 `alembic upgrade head` 应用过了 ⇒ 改它的内容不会
让已应用的库补上缺失的表（alembic 按 revision 号记账，不看内容）。
⇒ 需要一张新表就必须**新开一个 revision**。

⭐ 这张表的来路
--------------
SQLite 时代 `backend/data/seed_data.py::import_scenarios()` 往
`scenarios` 表写 6 个 L3/L4 演示场景。它写的是**硬编码的相对路径**
（`backend/data/conversations.db`）—— 那个文件早就不是真正的业务库了
（真库在数据根下），所以这张表实际上**没有读者**。
但它仍然是 seed 流程的一环（`seed_data.main()` 会调用）⇒
迁到 PG 而不是删掉：删除会悄悄缩小 seed 的能力范围。

表结构与 SQLite 时代逐字一致（除列类型映射）：
  id TEXT PK / level TEXT / paradigm TEXT / title TEXT / input TEXT /
  description TEXT / expected_tools TEXT / expected_steps INTEGER
（`expected_tools` 在 SQLite 时代存的是 JSON **字符串**，这里保持 text，
不改成 jsonb —— 迁移期不做没必要的类型变更，语义完全不变。）
"""

from __future__ import annotations

from alembic import op

revision = "0002_scenarios"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS scenarios (
            id TEXT PRIMARY KEY,
            level TEXT NOT NULL,
            paradigm TEXT NOT NULL,
            title TEXT NOT NULL,
            input TEXT NOT NULL,
            description TEXT,
            expected_tools TEXT,
            expected_steps INTEGER
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS scenarios;")
