"""M11/M14 幂等 CRM 种子：客户、线索、商机、跟进、任务、合同回款与设备关联。"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.storage import dbx  # noqa: E402


def seed_crm() -> dict[str, int]:
    now = datetime.now(UTC)
    conn = dbx.connect()
    counts = {"customers": 4, "leads": 6, "assets": 12}
    try:
        owner = conn.execute(
            "SELECT id, team_id FROM users WHERE username = 'admin' LIMIT 1"
        ).fetchone()
        owner_id, team_id = (owner[0], owner[1]) if owner else ("user_admin", "team_default")
        customers = [
            (
                "crm_seed_customer_1",
                "华东精密制造有限公司",
                "华东精密制造有限公司",
                "机械制造",
                "A",
            ),
            ("crm_seed_customer_2", "北方能源装备集团", "北方能源装备集团", "能源装备", "A"),
            (
                "crm_seed_customer_3",
                "江南泵业股份有限公司",
                "江南泵业股份有限公司",
                "流体设备",
                "B",
            ),
            ("crm_seed_customer_4", "西部化工材料公司", "西部化工材料公司", "化工材料", "B"),
        ]
        for cid, name, normalized, industry, level in customers:
            conn.execute(
                "INSERT INTO crm.customers (id,name,normalized_name,owner_user_id,team_id,industry,level,status,phone,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?, 'active', '', ?, ?) ON CONFLICT DO NOTHING",
                (cid, name, normalized, owner_id, team_id, industry, level, now, now),
            )
        for index in range(1, 7):
            conn.execute(
                "INSERT INTO crm.leads (id,name,company,contact_name,phone,email,source,status,owner_user_id,team_id,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                (
                    f"crm_seed_lead_{index}",
                    f"种子线索 {index}",
                    f"潜在客户 {index}",
                    f"联系人 {index}",
                    f"1380000{index:04d}",
                    f"lead{index}@example.com",
                    "seed",
                    ["NEW", "ASSIGNED", "FOLLOWING", "QUALIFIED", "NEW", "INVALID"][index - 1],
                    owner_id,
                    team_id,
                    now,
                    now,
                ),
            )
        stages = ["QUALIFICATION", "PROPOSAL", "NEGOTIATION", "WON", "LOST", "QUALIFICATION"]
        amounts = [
            Decimal("120000.00"),
            Decimal("260000.00"),
            Decimal("480000.00"),
            Decimal("320000.00"),
            Decimal("80000.00"),
            Decimal("180000.00"),
        ]
        for index in range(1, 7):
            conn.execute(
                "INSERT INTO crm.opportunities (id,name,customer_id,stage,amount,currency,owner_user_id,team_id,created_at,updated_at) "
                "VALUES (?,?,?,?,?, 'CNY', ?,?,?,?) ON CONFLICT DO NOTHING",
                (
                    f"crm_seed_opportunity_{index}",
                    f"种子商机 {index}",
                    f"crm_seed_customer_{(index - 1) % 4 + 1}",
                    stages[index - 1],
                    amounts[index - 1],
                    owner_id,
                    team_id,
                    now,
                    now,
                ),
            )
        activity_subjects = [
            "确认循环泵年度检修窗口",
            "核对换热器备件报价",
            "回访空压机运行情况",
            "沟通年度维保合同续签",
            "安排冷却塔巡检",
            "确认首期回款到账",
            "检查服务工单关闭情况",
            "准备循环水阀检修方案",
        ]
        for index, subject in enumerate(activity_subjects, start=1):
            conn.execute(
                "INSERT INTO crm.activities (id,customer_id,type,subject,content,occurred_at,owner_user_id,team_id,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT (id) DO UPDATE SET subject = EXCLUDED.subject, "
                "content = EXCLUDED.content, occurred_at = EXCLUDED.occurred_at",
                (
                    f"crm_seed_activity_{index}",
                    f"crm_seed_customer_{(index - 1) % 4 + 1}",
                    "call",
                    subject,
                    "演示记录：已与客户沟通设备维保计划与下一步负责人。",
                    now - timedelta(days=index),
                    owner_id,
                    team_id,
                    now,
                    now,
                ),
            )
        for index in range(1, 7):
            conn.execute(
                "INSERT INTO crm.tasks (id,title,description,due_at,priority,status,owner_user_id,team_id,created_at,updated_at) "
                "VALUES (?,?,?,?, 'medium', 'open', ?,?,?,?) ON CONFLICT DO NOTHING",
                (
                    f"crm_seed_task_{index}",
                    f"客户回访任务 {index}",
                    "确认续约与设备运行情况",
                    now + timedelta(days=index),
                    owner_id,
                    team_id,
                    now,
                    now,
                ),
            )
        for index in range(1, 13):
            customer_id = f"crm_seed_customer_{(index - 1) % 4 + 1}"
            conn.execute(
                "INSERT INTO crm.customer_assets (customer_id,asset_no,created_at) VALUES (?,?,?) "
                "ON CONFLICT (asset_no) DO NOTHING",
                (customer_id, f"EQ-{index:04d}", now),
            )
        for index in range(1, 4):
            conn.execute(
                "INSERT INTO crm.quotes (id,quote_no,customer_id,title,amount,currency,status,revision,owner_user_id,team_id,created_at,updated_at) "
                "VALUES (?,?,?,?,?, 'CNY', ?, 1, ?,?,?,?) ON CONFLICT DO NOTHING",
                (
                    f"crm_seed_quote_{index}",
                    f"QT-SEED-{index:03d}",
                    f"crm_seed_customer_{index}",
                    f"设备维保报价 {index}",
                    Decimal("88000.00") * index,
                    "approved" if index == 1 else "draft",
                    owner_id,
                    team_id,
                    now,
                    now,
                ),
            )
        conn.execute(
            "INSERT INTO crm.contracts (id,contract_no,customer_id,title,amount,currency,status,revision,owner_user_id,team_id,created_at,updated_at) "
            "VALUES ('crm_seed_contract_1','CT-SEED-001','crm_seed_customer_1','年度设备维保合同',288000.00,'CNY','approved',1,?,?,?,?) ON CONFLICT DO NOTHING",
            (owner_id, team_id, now, now),
        )
        conn.execute(
            "INSERT INTO crm.payments (id,contract_id,amount,currency,status,note,owner_user_id,team_id,created_at) "
            "VALUES ('crm_seed_payment_1','crm_seed_contract_1',96000.00,'CNY','posted','首期款',?,?,?) ON CONFLICT DO NOTHING",
            (owner_id, team_id, now),
        )
        conn.commit()
        return counts
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    print(seed_crm())
