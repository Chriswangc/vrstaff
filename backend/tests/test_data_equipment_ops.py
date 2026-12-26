"""
================================================================
测试: S1 · L1 数据底座（迁移 + 种子幂等 + 白名单 + 口径冲突 + 状态/联锁）
================================================================
覆盖验收项：
  · Alembic 0004 在测试库实跑：eam/scada/work_order/ops 与分区表存在；
  · 种子幂等：连跑两次行数不变；最近窗口含超限读数用于演示；
  · 两个口径冲突可定位：K 单位测点、M-* ↔ EQ-* 映射、工单 asset_no 留空；
  · 查询白名单：合法命名查询可用，未知查询名显式拒绝（不执行任意 SQL）；
  · 设备状态乐观并发：过期时间戳更新抛 StateConflict；
  · 控制层联锁：高温联锁拒绝 set_load，正常温度放行；
  · 数据目录目录/血缘/冲突可读；
  · 工业包加载通过（含 6 篇文档、图谱种子在白名单内、欢迎词不塌缩）。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent


def _seed(**kwargs):
    from scripts.seed_equipment_ops import seed_equipment_ops

    return seed_equipment_ops(**kwargs)


@pytest.fixture
def seeded():
    """写入短窗口种子（2 天）供查询测试；不依赖外部模型。"""
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    counts = _seed(now=now, days=2)
    return now, counts


# ============================================================
# 迁移 / 表结构
# ============================================================


def test_migration_creates_l1_schemas_and_tables():
    from app.storage import dbx

    conn = dbx.connect()
    try:
        rows = conn.execute(
            "SELECT schemaname, tablename FROM pg_tables "
            "WHERE schemaname IN ('eam','scada','work_order','ops') "
            "ORDER BY schemaname, tablename"
        ).fetchall()
        tables = {(r[0], r[1]) for r in rows}
    finally:
        conn.close()
    for expected in (
        ("eam", "equipment"),
        ("eam", "measurement_points"),
        ("eam", "device_key_map"),
        ("scada", "readings"),
        ("scada", "alarms"),
        ("work_order", "work_orders"),
        ("work_order", "inspection_records"),
        ("ops", "device_state"),
        ("ops", "verification_events"),
    ):
        assert expected in tables, f"缺少表 {expected}; 实际: {sorted(tables)}"


def test_readings_table_is_partitioned_by_time():
    from app.storage import dbx

    conn = dbx.connect()
    try:
        part = conn.execute(
            "SELECT partstrat FROM pg_partitioned_table "
            "WHERE partrelid = 'scada.readings'::regclass"
        ).fetchone()
        assert part is not None and str(part[0]) == "r", "scada.readings 必须是 RANGE 分区表"
        children = conn.execute(
            "SELECT count(*) FROM pg_inherits WHERE inhparent = 'scada.readings'::regclass"
        ).fetchone()
        assert int(children[0]) >= 2, "至少应有月份分区 + 默认分区"
    finally:
        conn.close()


# ============================================================
# 种子数据 / 幂等 / 口径冲突
# ============================================================


def test_seed_is_idempotent_and_meets_scale():
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    first = _seed(now=now, days=2)
    second = _seed(now=now, days=2)
    assert first == second, f"连跑两次种子行数不一致: {first} vs {second}"

    assert first["eam.equipment"] >= 12
    assert first["eam.measurement_points"] >= 24
    assert first["scada.alarms"] >= 20
    assert first["work_order.work_orders"] >= 15
    # generate_series 两端都含 ⇒ days*1440 + 1 个采样点
    assert first["scada.readings"] == first["eam.measurement_points"] * (2 * 1440 + 1)


def test_seed_contains_the_two_declared_data_conflicts(seeded):
    from app.storage import dbx

    _now, counts = seeded
    conn = dbx.connect()
    try:
        k_rows = conn.execute(
            "SELECT point_code FROM eam.measurement_points WHERE unit = 'K' ORDER BY point_code"
        ).fetchall()
        k_points = [str(r[0]) for r in k_rows]
        assert k_points, "口径冲突 #1 缺失：必须有单位为 K 的温度测点"
        assert "EQ-0003-TEMP" in k_points

        # 工单使用 M-* 侧键且 asset_no 留空
        wo = conn.execute(
            "SELECT device_ref, asset_no FROM work_order.work_orders ORDER BY id LIMIT 1"
        ).fetchone()
        assert wo is not None and str(wo[0]).startswith("M-")
        assert wo[1] is None, "种子工单应保留 asset_no 为空，以体现 M-* → EQ-* 必须经映射表对齐"

        mapping = conn.execute(
            "SELECT asset_no FROM eam.device_key_map WHERE device_ref = 'M-1001'"
        ).fetchone()
        assert mapping is not None and str(mapping[0]) == "EQ-0001"
    finally:
        conn.close()
    assert counts["scada.alarms"] >= 20


def test_seed_recent_readings_trigger_over_temp_threshold(seeded):
    from app.data import db

    now, _ = seeded
    rows = db.query_readings(
        "EQ-0001-TEMP",
        from_ts=now - timedelta(minutes=30),
        to_ts=now,
        limit=100,
    )
    assert rows, "最近 30 分钟应有 EQ-0001-TEMP 读数"
    assert rows[-1]["value"] > 180.0, f"最近读数应超过 180℃ 停机阈值: {rows[-1]}"

    k_rows = db.query_readings(
        "EQ-0003-TEMP",
        from_ts=now - timedelta(minutes=30),
        to_ts=now,
        limit=100,
    )
    assert k_rows and k_rows[-1]["value"] > 453.15, "K 测点最近读数应超过 180℃(=453.15K)"


# ============================================================
# 查询白名单
# ============================================================


def test_read_whitelist_accepts_named_queries_and_rejects_unknown(seeded):
    from app.data import db

    eq = db.run_read_query("get_equipment", asset_no="EQ-0001")
    assert eq is not None and eq["name"] == "1号主循环泵"
    assert eq["measurement_points"], "设备详情应带测点列表"

    alarms = db.run_read_query("list_alarms", status="active", limit=20)
    assert len(alarms) >= 3
    assert all(a["status"] == "active" for a in alarms)

    with pytest.raises(db.ReadQueryError):
        db.run_read_query("drop_everything")

    with pytest.raises(db.ReadQueryError):
        db.run_read_query("query_readings", point_code="EQ-0001-TEMP", limit=0)

    assert "query_readings" in db.READ_QUERIES
    assert "arbitrary_sql" not in db.READ_QUERIES


def test_list_alarms_resolves_asset_no_through_key_mapping(seeded):
    from app.data import db

    by_asset = db.list_alarms(asset_or_point="EQ-0001", limit=50)
    assert by_asset, "按台账编号查报警应能经 MES 映射表解析 M-1001 的报警"
    assert any(a["device_key"] == "M-1001" for a in by_asset)


def test_latest_equipment_values_uses_catalog_unit_bindings(seeded):
    """H5: 单位→变量与换算偏移来自包声明（catalog.yaml 的 unit_bindings），L1 不硬编码。"""
    from app.data import catalog as catalog_mod
    from app.data import db

    cat = catalog_mod.get_catalog()
    binding = cat.unit_binding("K")
    assert binding is not None and binding.variable == "temperature_c"
    assert binding.offset == pytest.approx(-273.15)

    # EQ-0003 的测点单位是 K ⇒ 换算成 ℃ 后应超过 180（停机阈值口径）
    values = db.latest_equipment_values("EQ-0003")
    assert "temperature_c" in values, values
    assert values["temperature_c"] > 180.0, values
    # 未在 unit_bindings 声明的单位不产生变量（缺值，不填 0）
    assert all(v is not None for v in values.values())


def test_list_work_orders_and_inspection_records(seeded):
    from app.data import db

    orders = db.list_work_orders(device_ref="M-1001", limit=20)
    assert orders and all(o["device_ref"] == "M-1001" for o in orders)

    records = db.list_inspection_records(asset_no="EQ-0001", limit=20)
    assert isinstance(records, list)


# ============================================================
# 运行态：乐观并发 / 控制层联锁
# ============================================================


def test_device_state_optimistic_concurrency(seeded):
    from app.data import state

    initial = state.get_device_state("EQ-0001")
    assert initial is not None
    updated = state.set_device_state(
        "EQ-0001",
        "maintenance",
        last_command_id="act-test-1",
        expected_updated_at=initial["updated_at"],
    )
    assert updated["state"] == "maintenance"
    assert updated["last_command_id"] == "act-test-1"

    with pytest.raises(state.StateConflict):
        state.set_device_state(
            "EQ-0001",
            "running",
            last_command_id="act-test-stale",
            expected_updated_at=initial["updated_at"],
        )

    with pytest.raises(state.InvalidState):
        state.set_device_state("EQ-0001", "flying")

    # 恢复初始状态，避免污染后续用例（种子只补缺不覆盖）
    state.set_device_state("EQ-0001", "running", last_command_id="")


def test_control_interlocks_block_over_temp_set_load():
    from app.data import control

    interlocks = [
        {
            "id": "over_temperature_lockout",
            "when": "temperature_c > 180",
            "forbid_actions": ["set_load", "continue_run"],
            "message": "温度超过 180℃ 联锁禁止升负荷",
            "evidence": "SOP-EQ-001 §4.2",
        }
    ]
    blocked = control.submit_command(
        "EQ-0001", "set_load", values={"temperature_c": 190.0}, interlocks=interlocks
    )
    assert blocked.status == "INTERLOCKED"
    assert blocked.interlock.interlocked
    assert blocked.interlock.violated[0].id == "over_temperature_lockout"

    allowed = control.submit_command(
        "EQ-0001", "set_load", values={"temperature_c": 120.0}, interlocks=interlocks
    )
    assert allowed.status == "ALLOWED"
    assert allowed.interlock.allowed

    # 非禁行动作不受该联锁影响
    other = control.check_interlocks(
        "create_work_order", values={"temperature_c": 190.0}, interlocks=interlocks
    )
    assert other.allowed

    # 不支持的表达式：eval_condition 返回 None（不执行任意代码）
    assert control.eval_condition("__import__('os').system('x')", {"temperature_c": 190}) is None

    # ⚠️ 缺值 / 无法求值 ⇒ fail-closed（不再静默放行）
    missing = control.submit_command("EQ-0001", "set_load", values={}, interlocks=interlocks)
    assert missing.status == "UNDETERMINED"
    assert missing.interlock.allowed is False
    assert missing.interlock.undetermined == ("over_temperature_lockout",)

    bad_expr = control.submit_command(
        "EQ-0001",
        "set_load",
        values={"temperature_c": 190.0},
        interlocks=[{"id": "bad", "when": "temperature_c ~~ 1", "forbid_actions": ["set_load"]}],
    )
    assert bad_expr.status == "UNDETERMINED"
    assert bad_expr.interlock.allowed is False


# ============================================================
# 数据目录 / 血缘
# ============================================================


def test_catalog_lists_sources_lineage_and_two_conflicts():
    from app.data import catalog

    cat = catalog.get_catalog()
    source_ids = {s["id"] for s in cat.list_sources()}
    assert {"eam", "scada", "work_order", "ops"} <= source_ids
    assert cat.get_table("scada.readings") is not None
    assert cat.get_table("scada.readings").field("value") is not None

    lineage = cat.lineage_for("work_order.work_orders")
    assert any("device_key_map" in str(edge.get("from", "")) for edge in lineage)

    conflicts = cat.conflicts()
    assert len(conflicts) == 2, f"应仅保留两个声明的口径冲突: {conflicts}"
    assert {c["id"] for c in conflicts} == {
        "temp_unit_scada_to_ops",
        "device_key_eam_vs_wo",
    }


def test_catalog_missing_file_is_explicit_error(tmp_path):
    from app.data import catalog

    with pytest.raises(catalog.CatalogError):
        catalog.load_catalog(tmp_path / "nope.yaml")


# ============================================================
# 工业包骨架
# ============================================================


def test_equipment_ops_pack_loads_with_docs_and_graph():
    from app.packs import loader, models
    from app.packs.docindex import pack_doc_files
    from app.packs.models import Pack

    pack = loader.load_pack(REPO_ROOT / "packs" / "equipment_ops")
    assert isinstance(pack, Pack), f"equipment_ops 包加载失败: {pack}"
    assert pack.id == "equipment_ops"
    assert pack.welcome_title.strip() and pack.welcome_description.strip()
    assert pack.suggested_questions and len(pack.suggested_questions) == len(
        set(pack.suggested_questions)
    )
    assert pack.knowledge.docs == "knowledge"
    assert len(pack_doc_files(pack)) >= 6, "应至少有 6 篇工业知识文档"
    assert pack.knowledge.graph_schema and pack.knowledge.graph_seed

    # 图谱种子必须在 schema 白名单内
    schema = pack.knowledge.graph_schema
    assert schema == "kg/schema.yaml"

    # 安规：必须有常驻安全操作提示条款
    assert any(n.always and "安全提示" in n.text for n in pack.always_notices)
    assert pack.safety.transfer.groups, "必须有升级值班/人工接管组"

    # 脱敏自检契约
    from app.packs import redaction

    rules = redaction.compile_rules(pack.safety.redaction.rules)
    failed = redaction.verify_must_mask(rules, pack.safety.redaction.must_mask)
    assert not failed, f"脱敏测试向量未全部脱敏: {failed}"

    # S4：智能体名册（agents: 主管 + 专家）
    assert {a.id for a in pack.agents} >= {
        "ops_lead",
        "diagnostician",
        "maintenance_engineer",
        "verifier",
    }
    assert pack.supervisor_agent is not None
    assert pack.supervisor_agent.role == "supervisor"
