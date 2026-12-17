"""
================================================================
守卫: L2 本体契约层的架构不变量（S2）
================================================================
守什么（每条都对应一种「不会自己报错」的失效）:
  1. **出厂契约必须合法**：`packs/equipment_ops/ontology.yaml` 能通过
     `parse_contract_yaml`（引用完整性 / 字段校验 / 闸门）。
  2. **`equivalent` 闸门独立重算**：不调用 `alignment.gate_errors`，
     直接读原始 YAML 复算「confidence >= 0.95 且 review == approved」；
     两个刻意保留的口径冲突必须是 pending + confidence < 0.95 且非 equivalent。
  3. **引用完整性独立复算**：约束/动作/状态机/联锁之间引用的 id 必须存在
     （独立于 contract.py，防共因失效）。
  4. **纯函数零 I/O**：`rules.py` / `alignment.py` 不得 import 数据库/网络/上层。
  5. **运行时只读契约不连 AO**：运行时链路的 `service.py` / `loader.py` /
     `contract.py` / `rules.py` / `alignment.py` 不得 import
     `app.ontology.client` 或任何网络客户端库。
  6. **随包工具自足**：`packs/equipment_ops/tools/*.py` 不得 import `app.*`
     或网络客户端库（包可整体搬走；运行期只读本地契约）。
  7. **包清单登记**：`pack.yaml` 声明 `ontology.contract` 与本包只读语义工具
     server（READ，脚本存在）。

每条判据都自带「合成样本能报出来」的反向自检（防恒绿）。
探针: `scripts/dev/probe_ontology_contract_red.py`（每条守卫必须能自证红）。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
APP_DIR = BACKEND_ROOT / "app"
ONTOLOGY_DIR = APP_DIR / "ontology"
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"
CONTRACT_PATH = PACK_DIR / "ontology.yaml"
PACK_YAML = PACK_DIR / "pack.yaml"
TOOLS_DIR = PACK_DIR / "tools"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

#: 允许出现在纯函数/运行时读契约链路的模块（app 内部）
_NETWORK_MODULES = frozenset(
    {"urllib", "http", "requests", "httpx", "socket", "aiohttp", "websockets"}
)
_IO_APP_PREFIXES: tuple[str, ...] = (
    "app.data",
    "app.storage",
    "app.api",
    "app.agent",
    "app.knowledge",
    "app.agent.actions",
    "app.agent.tasks",
    "app.agent.kernel",
    "app.packs",
    "app.config",
)
_PACK_TOOL_SCRIPT_SENTINEL = "ontology_server.py"


def _imports(source: str) -> list[tuple[str, int]]:
    """AST 里的 import 模块名（含相对 import 的层级）。"""
    tree = ast.parse(source)
    out: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append((alias.name, 0))
        elif isinstance(node, ast.ImportFrom):
            out.append((node.module or "", node.level or 0))
    return out


def _has_prefix(module: str, prefixes: tuple[str, ...]) -> bool:
    return any(module == p or module.startswith(p + ".") for p in prefixes)


def _raw_contract() -> dict:
    import yaml

    data = yaml.safe_load(CONTRACT_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "ontology.yaml 顶层必须是映射"
    return data


# ============================================================
# 1. 出厂契约合法
# ============================================================


def test_shipped_contract_loads_and_validates() -> None:
    """出厂契约必须能被 contract.py 严格解析（引号/字段/闸门全过）。"""
    from app.ontology.contract import parse_contract_yaml

    contract = parse_contract_yaml(CONTRACT_PATH.read_text(encoding="utf-8"))
    assert contract.version >= 1
    assert len(contract.objects) >= 4, "对象数量过少，契约可能不完整"
    assert len(contract.actions) >= 5, "动作数量过少，契约可能不完整"


# ============================================================
# 2. equivalent 闸门（独立重算，不调用 alignment.gate_errors）
# ============================================================


def _gate_violations(data: dict) -> list[str]:
    """独立复算：equivalent 必须 confidence >= 0.95 且 review == approved。"""
    bad: list[str] = []
    for al in data.get("alignments") or []:
        if not isinstance(al, dict):
            bad.append(f"对齐条目不是映射: {al!r}")
            continue
        aid = str(al.get("id") or "?")
        atype = al.get("type")
        conf = al.get("confidence")
        review = al.get("review")
        if not str(al.get("source") or "").strip():
            bad.append(f"{aid}: 缺少 source")
        if atype == "equivalent":
            if isinstance(conf, bool) or not isinstance(conf, (int, float)):
                bad.append(f"{aid}: equivalent 缺少数值 confidence（{conf!r}）")
            elif float(conf) < 0.95:
                bad.append(f"{aid}: equivalent 置信度 {conf} < 0.95")
            if review != "approved":
                bad.append(f"{aid}: equivalent 未人工批准（review={review!r}）")
    return bad


def test_shipped_alignments_respect_equivalent_gate() -> None:
    """⭐ 出厂对齐映射：equivalent 只能人工批准且置信度达标；两处冲突保持 pending。"""
    data = _raw_contract()
    bad = _gate_violations(data)
    assert not bad, "对齐闸门被打破: " + "; ".join(bad)

    by_id = {str(a.get("id")): a for a in data.get("alignments") or [] if isinstance(a, dict)}
    for cid in ("temp_unit_scada_to_ops", "device_key_eam_vs_wo"):
        assert cid in by_id, f"出厂契约缺少冲突对齐映射 {cid}"
        item = by_id[cid]
        assert item.get("review") == "pending", f"{cid} 应保持待人工复核"
        assert float(item.get("confidence") or 0.0) < 0.95, f"{cid} 置信度不得达到等价门槛"
        assert item.get("type") != "equivalent", f"{cid} 不得标为 equivalent"


def test_equivalent_gate_scanner_can_see_violation() -> None:
    """反向自检：合成违规样本必须被这条独立判据报出来。"""
    planted = {
        "alignments": [
            {
                "id": "bad_equiv",
                "type": "equivalent",
                "confidence": 0.736,
                "review": "pending",
                "source": "x",
            }
        ]
    }
    hits = _gate_violations(planted)
    assert hits, "闸门判据对已知违规样本不报错 ⇒ 判据被摘掉了"


# ============================================================
# 3. 引用完整性（独立重算）
# ============================================================


def _reference_violations(data: dict) -> list[str]:
    bad: list[str] = []
    objects = {str(o.get("id")) for o in data.get("objects") or [] if isinstance(o, dict)}
    actions = {str(a.get("id")) for a in data.get("actions") or [] if isinstance(a, dict)}
    constraints = {
        str(c.get("id")) for c in data.get("constraints") or [] if isinstance(c, dict)
    }
    alignments = {str(a.get("id")) for a in data.get("alignments") or [] if isinstance(a, dict)}
    interlocks = {str(i.get("id")) for i in data.get("interlocks") or [] if isinstance(i, dict)}
    states = data.get("states") or {}
    if not isinstance(states, dict):
        states = {}

    for obj in data.get("objects") or []:
        if not isinstance(obj, dict):
            continue
        oid = str(obj.get("id"))
        ref = str(obj.get("states_ref") or "")
        if ref and ref not in states:
            bad.append(f"object {oid}: states_ref {ref!r} 不存在")
        for alias in obj.get("aliases") or []:
            if str(alias) not in alignments:
                bad.append(f"object {oid}: alias {alias!r} 不存在")
        for attr in obj.get("attributes") or []:
            if isinstance(attr, dict) and attr.get("mapped_by"):
                if str(attr["mapped_by"]) not in alignments:
                    bad.append(f"object {oid}.{attr.get('id')}: mapped_by 不存在")

    for con in data.get("constraints") or []:
        if not isinstance(con, dict):
            continue
        cid = str(con.get("id"))
        if str(con.get("scope")) not in objects:
            bad.append(f"constraint {cid}: scope 不存在")
        effect = con.get("effect") or {}
        for key in ("forbid_actions", "require_actions"):
            for aid in effect.get(key) or []:
                if str(aid) not in actions:
                    bad.append(f"constraint {cid}: {key} 引用不存在的动作 {aid!r}")

    for act in data.get("actions") or []:
        if not isinstance(act, dict):
            continue
        aid = str(act.get("id"))
        scope = str(act.get("scope"))
        if scope not in objects:
            bad.append(f"action {aid}: scope 不存在")
        for pre in act.get("preconditions") or []:
            if isinstance(pre, str) and pre not in constraints:
                bad.append(f"action {aid}: 前置约束 {pre!r} 不存在")
        for key, target in (act.get("effects") or {}).items():
            if key != f"{scope}.state":
                bad.append(f"action {aid}: effect 键 {key!r} 不属于 scope")
            sm = states.get(scope)
            if not isinstance(sm, dict) or target not in (sm.get("states") or []):
                bad.append(f"action {aid}: 目标状态 {target!r} 不在状态机 {scope} 中")
        for ref in act.get("interlock_refs") or []:
            if str(ref) not in interlocks:
                bad.append(f"action {aid}: 联锁 {ref!r} 不存在")

    for obj_id, sm in states.items():
        if not isinstance(sm, dict):
            continue
        names = set(sm.get("states") or [])
        for tr in sm.get("transitions") or []:
            if not isinstance(tr, dict):
                continue
            if tr.get("from") not in names or tr.get("to") not in names:
                bad.append(f"states.{obj_id}: 转移端点不在 states 中")
            for aid in tr.get("via") or []:
                if str(aid) not in actions:
                    bad.append(f"states.{obj_id}: via 引用不存在的动作 {aid!r}")

    for inter in data.get("interlocks") or []:
        if not isinstance(inter, dict):
            continue
        iid = str(inter.get("id"))
        if str(inter.get("scope")) not in objects:
            bad.append(f"interlock {iid}: scope 不存在")
        for aid in inter.get("forbid_actions") or []:
            if str(aid) not in actions:
                bad.append(f"interlock {iid}: forbid_actions 引用不存在的动作 {aid!r}")
    return bad


def test_shipped_contract_has_no_broken_references() -> None:
    """⭐ 引用完整性独立复算：出厂契约里没有指向空气的 id。"""
    bad = _reference_violations(_raw_contract())
    assert not bad, "契约引用完整性被打破: " + "; ".join(bad)


def test_reference_checker_can_see_a_planted_broken_ref() -> None:
    """反向自检：合成断引用必须被报出来。"""
    planted = {
        "objects": [{"id": "o", "attributes": []}],
        "actions": [],
        "constraints": [
            {
                "id": "c",
                "scope": "o",
                "effect": {"forbid_actions": ["ghost_action"], "require_actions": []},
            }
        ],
        "states": {},
        "alignments": [],
        "interlocks": [],
    }
    hits = _reference_violations(planted)
    assert any("ghost_action" in h for h in hits), hits


# ============================================================
# 4. 规则/对齐模块纯函数零 I/O
# ============================================================


def _io_violations(source: str) -> list[str]:
    bad: list[str] = []
    for module, level in _imports(source):
        if level > 0:
            continue
        if module in _NETWORK_MODULES or module.split(".", 1)[0] in _NETWORK_MODULES:
            bad.append(module)
        elif _has_prefix(module, _IO_APP_PREFIXES):
            bad.append(module)
    return sorted(set(bad))


def test_rules_and_alignment_are_pure_no_io() -> None:
    """⭐ 规则判定与对齐换算必须是纯函数：不得 import DB/网络/上层/配置。"""
    offenders: list[str] = []
    for name in ("rules.py", "alignment.py"):
        source = (ONTOLOGY_DIR / name).read_text(encoding="utf-8")
        bad = _io_violations(source)
        if bad:
            offenders.append(f"{name}: {bad}")
    assert not offenders, "纯函数模块出现了 I/O 或上层依赖: " + "; ".join(offenders)


def test_io_scanner_can_see_a_planted_import() -> None:
    planted = "import app.data.db\nimport urllib.request\nfrom app.config import settings\n"
    hits = _io_violations(planted)
    assert "app.data.db" in hits, hits
    assert "urllib.request" in hits, hits
    assert "app.config" in hits, hits


# ============================================================
# 5. 运行时只读契约、不连 AO
# ============================================================


def _ao_reach_violations(source: str) -> list[str]:
    bad: list[str] = []
    for module, level in _imports(source):
        if level > 0:
            continue
        if module == "app.ontology.client" or module.startswith("app.ontology.client."):
            bad.append(module)
        elif module.split(".", 1)[0] in _NETWORK_MODULES or module in _NETWORK_MODULES:
            bad.append(module)
    return sorted(set(bad))


def test_runtime_contract_chain_does_not_reach_ao() -> None:
    """⭐ 运行期链路（读契约/判定/修订）不得 import AO 客户端或网络库。"""
    offenders: list[str] = []
    for name in ("service.py", "loader.py", "contract.py", "rules.py", "alignment.py"):
        source = (ONTOLOGY_DIR / name).read_text(encoding="utf-8")
        bad = _ao_reach_violations(source)
        if bad:
            offenders.append(f"{name}: {bad}")
    assert not offenders, (
        "运行期契约链路连上了 AO/网络（AO 只能出现在离线 draft_import/client）: "
        + "; ".join(offenders)
    )


def test_ao_reach_scanner_can_see_a_planted_import() -> None:
    planted = "from app.ontology.client import AoClient\nimport httpx\n"
    hits = _ao_reach_violations(planted)
    assert "app.ontology.client" in hits, hits
    assert "httpx" in hits, hits


# ============================================================
# 6. 随包工具自足
# ============================================================


def _pack_tool_violations(source: str) -> list[str]:
    bad: list[str] = []
    for module, level in _imports(source):
        if level > 0:
            bad.append(f"relative:{module}")
            continue
        if module == "app" or module.startswith("app."):
            bad.append(module)
        elif module.split(".", 1)[0] in _NETWORK_MODULES or module in _NETWORK_MODULES:
            bad.append(module)
    return sorted(set(bad))


def test_pack_tool_scripts_are_self_contained() -> None:
    """⭐ 包内 MCP 脚本必须自足：不 import app.*，不发网络请求。"""
    scripts = sorted(p for p in TOOLS_DIR.glob("*.py") if p.name != "__init__.py")
    assert scripts, f"包内没有任何工具脚本: {TOOLS_DIR}"
    assert any(p.name == _PACK_TOOL_SCRIPT_SENTINEL for p in scripts), scripts
    offenders: list[str] = []
    for path in scripts:
        bad = _pack_tool_violations(path.read_text(encoding="utf-8"))
        if bad:
            offenders.append(f"{path.name}: {bad}")
    assert not offenders, "随包工具不满足自足边界: " + "; ".join(offenders)


def test_pack_tool_scanner_can_see_a_planted_import() -> None:
    planted = "from app.ontology.service import ContractService\nimport requests\n"
    hits = _pack_tool_violations(planted)
    assert "app.ontology.service" in hits, hits
    assert "requests" in hits, hits


# ============================================================
# 7. 包清单登记
# ============================================================


def test_pack_yaml_declares_contract_and_readonly_ontology_server() -> None:
    import yaml

    data = yaml.safe_load(PACK_YAML.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    ontology = data.get("ontology") or {}
    assert ontology.get("contract") == "ontology.yaml", (
        "pack.yaml 必须通过 ontology.contract 指向 ontology.yaml"
    )
    servers = (data.get("tools") or {}).get("mcp_servers") or []
    declared = {str(s.get("id")): s for s in servers if isinstance(s, dict)}
    assert "ontology_semantic" in declared, f"未登记本体语义工具 server: {sorted(declared)}"
    server = declared["ontology_semantic"]
    assert server.get("risk") == "READ", "本体语义工具必须是 READ 档（只读）"
    args = ((server.get("stdio") or {}).get("args")) or []
    joined = " ".join(str(a) for a in args)
    assert "ontology_server.py" in joined, f"server stdio 未指向包内脚本: {args}"
    assert (TOOLS_DIR / "ontology_server.py").is_file(), "声明的工具脚本不存在"
    for employee in data.get("employees") or []:
        assert "ontology_semantic" in (employee.get("tools") or []), (
            f"员工 {employee.get('id')} 没有绑定本体语义工具"
        )
