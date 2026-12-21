"""DocCRM 对齐评审修复：crm.leads 补 normalized_name（去重与重复检查依赖它）。

Revision ID: 0006_crm_leads_normalized
Revises: 0005_doccrm_modules
对应 SPEC: specs/doccrm-alignment-refactor-spec.md · M11（评审修复轮，§13.2 轮次 22）
"""

from __future__ import annotations

from alembic import op

revision = "0006_crm_leads_normalized"
down_revision = "0005_doccrm_modules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ⭐ 2026-12-21 评审修复: 0005 的 crm.leads 漏了 normalized_name, 而
    #   create_record 写入、duplicates 查询都依赖它。放在 0006 而不是改 0005:
    #   已在 0005 的开发/测试库不会重跑 0005。
    op.execute(
        "ALTER TABLE crm.leads ADD COLUMN IF NOT EXISTS normalized_name TEXT NOT NULL DEFAULT ''"
    )
    # 存量行回填（与 service.normalize_name 同口径的 SQL 近似：NFKC 由应用侧负责）
    op.execute(
        "UPDATE crm.leads SET normalized_name = lower(regexp_replace(name, '[\\s\\-_·.,，。]+', '', 'g')) "
        "WHERE normalized_name = ''"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_crm_leads_normalized "
        "ON crm.leads(normalized_name) WHERE deleted_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS crm.uq_crm_leads_normalized")
    op.execute("ALTER TABLE crm.leads DROP COLUMN IF EXISTS normalized_name")
