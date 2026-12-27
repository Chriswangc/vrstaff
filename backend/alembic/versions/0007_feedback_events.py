"""用户反馈（赞 / 踩）持久化 —— 此前只打日志，承诺的「踩的回答回流评测集」没有落点。

Revision ID: 0007_feedback_events
Revises: 0006_crm_leads_normalized
对应 SPEC: specs/agent-quality-loop-spec.md §4.2 M2-c（决策 D14）
"""

from __future__ import annotations

from alembic import op

revision = "0007_feedback_events"
down_revision = "0006_crm_leads_normalized"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 与既有业务表（operation_logs / notifications / approvals）同在 public schema。
    # 单表、无外键：message_id 是前端的消息标识，不强制引用 messages 表
    # （反馈可以在消息被删除之后仍然有复盘价值）。
    op.execute(
        """CREATE TABLE IF NOT EXISTS feedback_events (
            id BIGSERIAL PRIMARY KEY,
            user_id TEXT NOT NULL,
            message_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL DEFAULT '',
            rating TEXT NOT NULL,
            comment TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_feedback_events_rating CHECK (rating IN ('up', 'down'))
        )"""
    )
    # triage 入口是「最近被踩的」⇒ (rating, created_at DESC)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_feedback_events_rating_created "
        "ON feedback_events(rating, created_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS feedback_events")
