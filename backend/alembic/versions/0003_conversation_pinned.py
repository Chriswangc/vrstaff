"""会话置顶列: conversations.pinned

Revision ID: 0003_conversation_pinned
Revises: 0002_scenarios
Create Date: 2026-12-15

为什么单独一个 revision 而不是并进 0001?
------------------------------------
0001 已经在本机 `alembic upgrade head` 应用过了 ⇒ 改它的内容不会
让已应用的库补上缺失的列（alembic 按 revision 号记账，不看内容）。
⇒ 需要一列新列就必须**新开一个 revision**。

为什么是 boolean 列而不是单独一张置顶表?
------------------------------------
置顶是「这条会话」的属性（与 title / pending_interrupt 同层），
列表排序直接按 `pinned DESC, updated_at DESC` 表达即可；
再拆一张表等于把一条读路径拆成两次查询 + 连接，没有收益。
`IF NOT EXISTS` 让「已手工补过列」的库也能安全重跑。
"""

from __future__ import annotations

from alembic import op

revision = "0003_conversation_pinned"
down_revision = "0002_scenarios"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE conversations "
        "ADD COLUMN IF NOT EXISTS pinned BOOLEAN NOT NULL DEFAULT FALSE;"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE conversations DROP COLUMN IF EXISTS pinned;")
