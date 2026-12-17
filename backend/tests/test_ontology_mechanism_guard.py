"""
================================================================
守卫: L2 本体契约 ⇄ L3 机理规则（mechanism.yaml）⇄ 随包工具的一致性（S3）
================================================================
守什么（每条都对应一种「不会自己报错」的失效）:
  1. **跨文件引用完整性**：`ontology.yaml` 约束的 `mechanism_ref`、公式阈值
     的 `mechanism_ref`、故障树的 `related_mechanisms` 必须指向
     `mechanism.yaml` 里真实存在的机制；故障树的 `actions` 必须指向
     `ontology.yaml` 里真实存在的动作；且至少有一条约束引用了机制
     （否则「跨文件引用」这条守卫是空转的）。
  2. **证据编号有出处**：机理规则里的每个 `evidence` 编号首位必须是包内
     `knowledge/` 里真实存在的文档编号（凭空编号会把模型往编造上引）。
  3. **条件变量属于 scope 对象属性**：约束 / 联锁的 `when` 首个变量必须
     在该 scope 对象的 `attributes` 里（`temp_c` 与 `temperature_c` 漂移 ⇒
     S4 取数按属性名建 values 时恒缺变量 ⇒ fail-closed 把所有动作都拦下，
     且不会报错）。
  4. **`app/knowledge/mechanism.py` 是纯函数叶子**：只 import stdlib + yaml，
     不得 import `app.*` / 网络 / 数据库。
  5. **随包工具自足且不做动态执行**：`mechanism_server.py` 不 import `app.*`，
     源码里不得出现 `eval` / `exec` / `compile` / `__import__` 调用
     （受控表达式不是 Python eval）。
  6. **包清单登记**：`knowledge.mechanism` 指向存在的文件；`mechanism_rules`
     只读 server 已登记且脚本存在；`eval.golden_set` 指向存在的黄金集。
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

REPO_ROOT = BACKEND_ROOT.parent
APP_DIR = BACKEND_ROOT / "app"
KNOWLEDGE_DIR = APP_DIR / "knowledge"
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"
CONTRACT_PATH = PACK_DIR / "ontology.yaml"
MECH_PATH = PACK_DIR / "mechanism.yaml"
PACK_YAML = PACK_DIR / "pack.yaml"
TOOLS_DIR = PACK_DIR / "tools"

_VAR_START = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)")
_NETWORK_MODULES = frozenset(
    {"urllib", "http", "requests", "httpx", "socket", "aiohttp", "websockets"}
)
_MECH_ALLOWED_IMPORTS = frozenset(
    {
        "__future__",
        "ast",
        "math",
        "collections",
        "collections.abc",
        "dataclasses",
        "pathlib",
        "typing",
        "yaml",
    }
)
_SERVER_ALLOWED_PREFIXES = (
    "__future__",
    "ast",
    "json",
    "math",
    "os",
    "pathlib",
    "typing",
    "yaml",
    "mcp",
)
_DYNAMIC_CALL_NAMES = frozenset({"eval", "exec", "compile", "__import__"})


def _raw(path: Path) -> dict:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{path.name} 顶层必须是映射"
    return data


def _doc_codes() -> set[str]:
    return {
        p.name.split("_", 1)[0]
        for p in (PACK_DIR / "knowledge").glob("*.md")
        if p.name.split("_", 1)[0]
    }


def _imports(source: str) -> list[str]:
    tree = ast.parse(source)
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                out.append(f"relative:{node.module or ''}")
            elif node.module:
                out.append(node.module)
    return out


# ============================================================
# 1. 跨文件引用完整性
# ============================================================


def _cross_ref_violations(contract: dict, mech: dict) -> list[str]:
    bad: list[str] = []
    mech_ids = {
        str(m.get("id"))
        for m in mech.get("mechanisms") or []
        if isinstance(m, dict)
    }
    action_ids = {
        str(a.get("id"))
        for a in contract.get("actions") or []
        if isinstance(a, dict)
    }

    refs_used = 0
    for con in contract.get("constraints") or []:
        if not isinstance(con, dict):
            continue
        ref = str(con.get("mechanism_ref") or "").strip()
        if not ref:
            continue
        refs_used += 1
        if ref not in mech_ids:
            bad.append(f"constraint {con.get('id')}: mechanism_ref {ref!r} 不存在")
    if refs_used == 0:
        bad.append("契约里没有任何约束引用机制（跨文件引用是空转的）")

    for m in mech.get("mechanisms") or []:
        if not isinstance(m, dict):
            continue
        if m.get("kind") != "formula":
            continue
        mid = str(m.get("id"))
        for k, th in enumerate(m.get("thresholds") or []):
            if not isinstance(th, dict):
                continue
            ref = str(th.get("mechanism_ref") or "").strip()
            if not ref:
                continue
            if ref not in mech_ids:
                bad.append(f"mechanisms[{mid}].thresholds[{k}]: mechanism_ref {ref!r} 不存在")
            elif ref == mid:
                bad.append(f"mechanisms[{mid}].thresholds[{k}]: 不能引用自身")

    for tree in mech.get("fault_trees") or []:
        if not isinstance(tree, dict):
            continue
        tid = str(tree.get("id"))
        for ref in tree.get("related_mechanisms") or []:
            if str(ref) not in mech_ids:
                bad.append(f"fault_tree {tid}: related_mechanisms {ref!r} 不存在")
        for aid in tree.get("actions") or []:
            if str(aid) not in action_ids:
                bad.append(f"fault_tree {tid}: action {aid!r} 不存在")
    return bad


def test_shipped_mechanism_parses_with_whitelisted_expressions() -> None:
    """出厂机理规则必须能被严格解析器加载（非法表达式在解析期即被拒）。"""
    from app.knowledge.mechanism import load_mechanism_file

    doc = load_mechanism_file(MECH_PATH)
    assert doc.version == 1
    assert {m.id for m in doc.mechanisms} >= {
        "temp_high",
        "vibration_high",
        "pressure_high",
        "vibration_rms",
        "temp_rise_30min",
    }
    assert any(t.id == "bearing_overheat" for t in doc.fault_trees)


def test_cross_file_references_are_intact() -> None:
    bad = _cross_ref_violations(_raw(CONTRACT_PATH), _raw(MECH_PATH))
    assert not bad, "跨文件引用完整性被打破: " + "; ".join(bad)


def test_cross_ref_checker_can_see_planted_violations() -> None:
    contract = {
        "actions": [{"id": "a"}],
        "constraints": [{"id": "c", "mechanism_ref": "ghost_mech"}],
    }
    mech = {
        "mechanisms": [
            {"id": "m1", "kind": "threshold"},
            {
                "id": "f1",
                "kind": "formula",
                "thresholds": [{"mechanism_ref": "f1"}],
            },
        ],
        "fault_trees": [
            {"id": "t", "related_mechanisms": ["ghost2"], "actions": ["ghost_action"]}
        ],
    }
    hits = _cross_ref_violations(contract, mech)
    joined = " ".join(hits)
    assert "ghost_mech" in joined and "ghost2" in joined and "ghost_action" in joined
    assert "自身" in joined


def test_cross_ref_checker_flags_no_reference_usage() -> None:
    hits = _cross_ref_violations({"constraints": [{"id": "c"}], "actions": []}, {"mechanisms": []})
    assert any("空转" in h for h in hits), hits


# ============================================================
# 2. 证据编号有出处
# ============================================================


def _grounding_violations(mech: dict, doc_codes: set[str]) -> list[str]:
    bad: list[str] = []

    def check(ev: object, where: str) -> None:
        text = str(ev or "").strip()
        if not text:
            return
        code = text.split()[0]
        if code not in doc_codes:
            bad.append(f"{where}: 证据编号 {text!r} 指向不存在的包内文档 {code!r}")

    for m in mech.get("mechanisms") or []:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id"))
        check(m.get("evidence"), f"mechanisms[{mid}].evidence")
        for k, th in enumerate(m.get("thresholds") or []):
            if isinstance(th, dict):
                check(th.get("evidence"), f"mechanisms[{mid}].thresholds[{k}].evidence")
    for tree in mech.get("fault_trees") or []:
        if not isinstance(tree, dict):
            continue
        tid = str(tree.get("id"))
        for ref in tree.get("evidence_required") or []:
            check(ref, f"fault_tree {tid}.evidence_required")
        for k, cause in enumerate(tree.get("causes") or []):
            if isinstance(cause, dict):
                check(cause.get("evidence"), f"fault_tree {tid}.causes[{k}].evidence")
    return bad


def test_mechanism_evidence_points_to_pack_documents() -> None:
    bad = _grounding_violations(_raw(MECH_PATH), _doc_codes())
    assert not bad, "机理规则里有凭空证据编号: " + "; ".join(bad)


def test_grounding_checker_can_see_planted_bad_evidence() -> None:
    planted = {
        "mechanisms": [
            {"id": "m", "kind": "threshold", "evidence": "EQ-GHOST-001 §1.1"}
        ],
        "fault_trees": [
            {
                "id": "t",
                "evidence_required": ["EQ-GHOST-002 §2"],
                "causes": [{"name": "c", "evidence": "EQ-GHOST-003"}],
            }
        ],
    }
    hits = _grounding_violations(planted, {"EQ-SOP-001"})
    assert len(hits) == 3, hits


# ============================================================
# 3. when 变量属于 scope 对象属性
# ============================================================


def _when_var_violations(contract: dict) -> list[str]:
    bad: list[str] = []
    attrs: dict[str, set[str]] = {}
    for obj in contract.get("objects") or []:
        if not isinstance(obj, dict):
            continue
        attrs[str(obj.get("id"))] = {
            str(a.get("id"))
            for a in obj.get("attributes") or []
            if isinstance(a, dict)
        }
    for section in ("constraints", "interlocks"):
        for item in contract.get(section) or []:
            if not isinstance(item, dict):
                continue
            scope = str(item.get("scope") or "")
            when = str(item.get("when") or "")
            m = _VAR_START.match(when)
            if not m:
                bad.append(f"{section} {item.get('id')}: when 缺少变量: {when!r}")
                continue
            var = m.group(1)
            if scope in attrs and var not in attrs[scope]:
                bad.append(
                    f"{section} {item.get('id')}: when 变量 {var!r} 不是 scope {scope!r} 的属性"
                )
    return bad


def test_when_variables_belong_to_scope_object() -> None:
    bad = _when_var_violations(_raw(CONTRACT_PATH))
    assert not bad, "契约条件变量与对象属性脱节: " + "; ".join(bad)


def test_when_var_checker_can_see_planted_mismatch() -> None:
    planted = {
        "objects": [{"id": "equipment", "attributes": [{"id": "temperature_c"}]}],
        "constraints": [
            {"id": "c", "scope": "equipment", "when": "temp_c > 180"}
        ],
        "interlocks": [],
    }
    hits = _when_var_violations(planted)
    assert hits and "temp_c" in hits[0], hits


# ============================================================
# 4. mechanism.py 纯函数叶子
# ============================================================


def _purity_violations(source: str) -> list[str]:
    bad: list[str] = []
    for module in _imports(source):
        root = module.split(".", 1)[0]
        if module.startswith("relative:") or root == "app":
            bad.append(module)
            continue
        if root in _NETWORK_MODULES:
            bad.append(module)
            continue
        if module not in _MECH_ALLOWED_IMPORTS:
            bad.append(module)
    return sorted(set(bad))


def test_mechanism_module_is_pure_leaf() -> None:
    source = (KNOWLEDGE_DIR / "mechanism.py").read_text(encoding="utf-8")
    bad = _purity_violations(source)
    assert not bad, f"mechanism.py 出现非白名单依赖: {bad}"


def test_purity_checker_can_see_planted_imports() -> None:
    planted = "import app.data.db\nimport requests\nimport subprocess\n"
    hits = _purity_violations(planted)
    assert {"app.data.db", "requests", "subprocess"} <= set(hits), hits


# ============================================================
# 5. 随包工具自足 + 不做动态执行
# ============================================================


def _server_violations(source: str) -> list[str]:
    bad: list[str] = []
    for module in _imports(source):
        if module.startswith("relative:") or module.split(".", 1)[0] == "app":
            bad.append(module)
            continue
        root = module.split(".", 1)[0]
        if root in _NETWORK_MODULES:
            bad.append(module)
            continue
        if not any(module == p or module.startswith(p + ".") for p in _SERVER_ALLOWED_PREFIXES):
            bad.append(module)
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in _DYNAMIC_CALL_NAMES:
                bad.append(f"dynamic:{node.func.id}")
    return sorted(set(bad))


def test_mechanism_server_is_self_contained_without_dynamic_eval() -> None:
    script = TOOLS_DIR / "mechanism_server.py"
    assert script.is_file(), "机理规则工具脚本不存在"
    bad = _server_violations(script.read_text(encoding="utf-8"))
    assert not bad, "mechanism_server.py 越过自足/安全边界: " + "; ".join(bad)


def test_server_scanner_can_see_planted_violations() -> None:
    planted = (
        "import app.knowledge.mechanism\n"
        "import subprocess\n"
        "def f(x):\n"
        "    return eval(x, {})\n"
    )
    hits = _server_violations(planted)
    joined = " ".join(hits)
    assert "app.knowledge.mechanism" in joined and "subprocess" in joined
    assert "dynamic:eval" in joined


# ============================================================
# 6. 包清单登记
# ============================================================


def test_pack_yaml_registers_mechanism_eval_and_readonly_servers() -> None:
    import yaml

    data = yaml.safe_load(PACK_YAML.read_text(encoding="utf-8"))
    knowledge = data.get("knowledge") or {}
    assert knowledge.get("mechanism") == "mechanism.yaml"
    assert (PACK_DIR / knowledge["mechanism"]).is_file()

    ev = data.get("eval") or {}
    assert ev.get("golden_set") == "eval/golden.yaml"
    assert (PACK_DIR / ev["golden_set"]).is_file(), "声明的黄金集不存在"

    servers = {
        str(s.get("id")): s
        for s in ((data.get("tools") or {}).get("mcp_servers") or [])
        if isinstance(s, dict)
    }
    for sid, script in (
        ("ontology_semantic", "ontology_server.py"),
        ("mechanism_rules", "mechanism_server.py"),
    ):
        assert sid in servers, f"未登记 {sid}"
        assert servers[sid].get("risk") == "READ", f"{sid} 必须是 READ 档"
        args = " ".join(str(a) for a in ((servers[sid].get("stdio") or {}).get("args")) or [])
        assert script in args, f"{sid} 未指向 {script}: {args}"
        assert (TOOLS_DIR / script).is_file()
    for employee in data.get("employees") or []:
        tools = employee.get("tools") or []
        assert "mechanism_rules" in tools, f"员工 {employee.get('id')} 未绑定机理规则工具"
