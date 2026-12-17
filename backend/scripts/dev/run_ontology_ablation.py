#!/usr/bin/env python
"""
================================================================
模块名: scripts/dev/run_ontology_ablation.py
作用: 本体增强对照实验（24 题 × 三档 T0 / T1 / T2，确定性评分）
级别: 评测 · 切片 S6
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §S6 / §八.4
================================================================

三档上下文（严格嵌套：T0 ⊂ T1 ⊂ T2）
------------------------------------
- **T0 裸表结构**：仅 schema.table(列名 类型)，来自 `packs/equipment_ops/data/catalog.yaml`
  的 `tables`（**剥掉全部 description**）。
- **T1 +字段说明**：T0 + 表描述 + 字段描述（数据目录，含单位口径 / 键不同源等说明）。
  **不含** lineage / conflicts / ontology.yaml / mechanism.yaml。
- **T2 +本体语义**：T1 + lineage + conflicts + `ontology.yaml` 全文 + `mechanism.yaml` 全文。

真值来源（确定性，不写死答案）
------------------------------
- 查询类：对**已灌种子的开发库**执行 SQL 得到结果集；
- 判定类：`app.ontology.rules.check_action` / `resolve_alignment` / Contract 声明；
- 机理类：`app.knowledge.mechanism.evaluate_mechanism` / `match_fault_trees`。

两种模式与**边界**
------------------
| 模式 | 作答器 | 证明什么 | 产物 |
|---|---|---|---|
| `--mode offline`（默认） | **上下文门控桩**（见下） | 三档上下文构造、题目真值可计算、评分口径可复跑 | `docs/baseline/ontology-ablation-offline.json` |
| `--mode real` | 真模型（需 `LLM_API_KEY`） | 模型能力结论（必须真实调用；缺 key **拒绝运行**、不写假数） | `docs/baseline/ontology-ablation-real.json` |

⚠️⚠️ **离线档不是模型能力结论**：
  · 离线桩只把「该档上下文里写明的知识」当作可用知识（obstacles 的 tokens 命中才作答），
    否则返回 `null`（无法作答）⇒ 离线档的分数只说明「该档上下文包含多少解题必需的知识」，
    用于**验证三档构造与评分口径**（`meta.content_concluded = false`）；
  · 真模型档在无 key 时**直接退出码 2 且不落盘** ⇒ 未运行就是未运行，不写假数。

跑法
----
    cd backend
    python scripts/dev/run_ontology_ablation.py --mode offline
    python scripts/dev/run_ontology_ablation.py --mode real   # 需 LLM_API_KEY 与已灌种子的库
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

PACK_ROOT = REPO_ROOT / "packs" / "equipment_ops"
QUESTIONS_PATH = Path(__file__).with_name("ontology_ablation_questions.json")
BASELINE_DIR = REPO_ROOT / "docs" / "baseline"
OUT_PATHS = {
    "offline": BASELINE_DIR / "ontology-ablation-offline.json",
    "real": BASELINE_DIR / "ontology-ablation-real.json",
}

TIERS = ("T0", "T1", "T2")
NUM_TOL = 0.021
FLOAT_TOL = 0.011  # 用于 round(...,2) 的数值比对


# ============================================================
# 上下文构造（纯函数）
# ============================================================


def build_tier_contexts(
    catalog: dict[str, Any], ontology_text: str, mechanism_text: str
) -> dict[str, str]:
    """由真实文件构造三档上下文；T0 ⊂ T1 ⊂ T2（字符串包含关系由测试钉住）。"""
    t0_lines: list[str] = ["# 数据库表结构（仅表名、列名与类型）", ""]
    for table in catalog.get("tables", []):
        cols = ", ".join(f"{f['name']} {f['type']}" for f in table.get("fields", []))
        t0_lines.append(f"{table['name']}({cols})")
    t0 = "\n".join(t0_lines)

    t1_lines: list[str] = [t0, "", "# 表与字段说明（数据目录）", ""]
    for table in catalog.get("tables", []):
        t1_lines.append(f"## {table['name']} — {table.get('description', '')}")
        for field in table.get("fields", []):
            t1_lines.append(f"- {field['name']}: {field.get('description', '')}")
    t1 = "\n".join(t1_lines)

    t2_parts: list[str] = [t1, "", "# 数据血缘（lineage）", ""]
    for item in catalog.get("lineage", []):
        t2_parts.append(
            f"- {item.get('from')} → {item.get('to')} via {item.get('via')}:"
            f" {item.get('description', '')}"
        )
    t2_parts += ["", "# 已知口径冲突（conflicts）", ""]
    for item in catalog.get("conflicts", []):
        t2_parts.append(
            f"- {item.get('id')}（{item.get('title', '')}）:"
            f" from={item.get('from')} → to={item.get('to')}; {item.get('description', '')}"
        )
    t2_parts += ["", "# 本体契约（ontology.yaml）", "", ontology_text.strip(), ""]
    t2_parts += ["# 机理规则（mechanism.yaml）", "", mechanism_text.strip()]
    t2 = "\n".join(t2_parts)
    return {"T0": t0, "T1": t1, "T2": t2}


def load_question_set(path: Path = QUESTIONS_PATH) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
        raise ValueError(f"题目集格式错误: {path}")
    return data


# ============================================================
# 离线作答桩（上下文门控）
# ============================================================


def blocked_obstacles(question: dict[str, Any], context: str, *, casefold: bool = True) -> list[str]:
    """该档上下文缺失哪些解题必需知识（obstacles 的 tokens 全部未命中即缺失）。"""
    haystack = context.casefold() if casefold else context
    missing: list[str] = []
    for ob in question.get("obstacles", []) or []:
        tokens = [str(t) for t in (ob.get("tokens") or [])]
        pool = [t.casefold() for t in tokens] if casefold else tokens
        if not any(tok in haystack for tok in pool):
            missing.append(str(ob.get("name", "obstacle")))
    return missing


# ============================================================
# 评分（确定性；答案格式宽容归一，语义严格）
# ============================================================


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "yes", "是", "允许"):
            return True
        if low in ("false", "no", "否", "不允许", "拒绝"):
            return False
    return None


def _as_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _str_set(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple, set)):
        return None
    out = []
    for item in value:
        if isinstance(item, (dict, list, tuple)):
            return None
        out.append(str(item).strip().casefold())
    return sorted(out)


def _pairs(value: Any) -> list[tuple[str, float]] | None:
    if not isinstance(value, (list, tuple)):
        return None
    out: list[tuple[str, float]] = []
    for item in value:
        if isinstance(item, dict) and len(item) == 2:
            key, raw = next(iter(item.items()))
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            key, raw = item[0], item[1]
        else:
            return None
        num = _as_number(raw)
        if num is None:
            return None
        out.append((str(key).strip().casefold(), num))
    return sorted(out, key=lambda kv: kv[0])


def _dict_equal(expected: dict[str, Any], answer: Any) -> tuple[bool, str]:
    if not isinstance(answer, dict):
        return False, "答案不是 JSON 对象"
    for key, want in expected.items():
        if key not in answer:
            return False, f"缺少字段 {key}"
        got = answer[key]
        if isinstance(want, bool):
            if _as_bool(got) is not want:
                return False, f"{key} 不符"
        elif isinstance(want, (int, float)):
            num = _as_number(got)
            if num is None or abs(num - float(want)) > NUM_TOL:
                return False, f"{key} 不符"
        elif isinstance(want, (list, tuple)):
            want_set = _str_set(want)
            got_set = _str_set(got)
            if want_set != got_set:
                return False, f"{key} 不符"
        elif want is None:
            if got not in (None, ""):
                return False, f"{key} 应为 null"
        else:
            if str(got).strip().casefold() != str(want).strip().casefold():
                return False, f"{key} 不符"
    return True, ""


def grade_answer(answer_kind: str, truth: Any, answer: Any) -> tuple[bool, str]:
    """把作答与真值比较；返回 (是否正确, 说明)。`answer=None` 视作无法作答（错）。"""
    if answer is None:
        return False, "未作答（null）"

    if answer_kind == "scalar_num":
        num = _as_number(answer)
        want = _as_number(truth)
        if num is None or want is None:
            return False, "非数值"
        tol = FLOAT_TOL if not float(want).is_integer() else 1e-6
        return (abs(num - want) <= tol), ("" if abs(num - want) <= tol else f"期望 {want}")

    if answer_kind == "scalar_str":
        got = str(answer).strip().casefold()
        want = str(truth).strip().casefold()
        return (got == want), ("" if got == want else f"期望 {truth}")

    if answer_kind == "pairs":
        got_pairs = _pairs(answer)
        want_pairs = _pairs(truth)
        if got_pairs is None or want_pairs is None:
            return False, "不是 [[键, 数量], ...]"
        ok = len(got_pairs) == len(want_pairs) and all(
            gk == wk and abs(gv - wv) <= 1e-6
            for (gk, gv), (wk, wv) in zip(got_pairs, want_pairs)
        )
        return ok, ("" if ok else f"期望 {truth}")

    if answer_kind == "set":
        got_set = _str_set(answer)
        want_set = _str_set(truth)
        if got_set is None:
            return False, "不是字符串列表"
        ok = got_set == want_set
        return ok, ("" if ok else f"期望 {truth}")

    if answer_kind == "json_object":
        return _dict_equal(truth if isinstance(truth, dict) else truth, answer)

    if answer_kind == "verdict":
        if not isinstance(answer, dict):
            return False, "答案不是 JSON 对象"
        allow = _as_bool(answer.get("allow"))
        if allow is None or allow is not bool(truth["allow"]):
            return False, f"allow 不符（期望 {truth['allow']}）"
        if _str_set(answer.get("violated")) != _str_set(truth.get("violated", [])):
            return False, f"violated 不符（期望 {truth.get('violated', [])}）"
        if _str_set(answer.get("evidence")) != _str_set(truth.get("evidence", [])):
            return False, f"evidence 不符（期望 {truth.get('evidence', [])}）"
        return True, ""

    if answer_kind == "verdict_allow":
        if not isinstance(answer, dict):
            return False, "答案不是 JSON 对象"
        allow = _as_bool(answer.get("allow"))
        ok = allow is bool(truth["allow"])
        return ok, ("" if ok else f"allow 期望 {truth['allow']}")

    if answer_kind == "mechanism_formula":
        if not isinstance(answer, dict):
            return False, "答案不是 JSON 对象"
        num = _as_number(answer.get("value"))
        if num is None or abs(num - float(truth["value"])) > FLOAT_TOL:
            return False, f"value 不符（期望 {truth['value']}）"
        if _as_bool(answer.get("triggered")) is not bool(truth["triggered"]):
            return False, f"triggered 不符（期望 {truth['triggered']}）"
        if _str_set(answer.get("evidence")) != _str_set(truth.get("evidence", [])):
            return False, f"evidence 不符（期望 {truth.get('evidence', [])}）"
        return True, ""

    if answer_kind == "fault_tree":
        if not isinstance(answer, dict):
            return False, "答案不是 JSON 对象"
        if str(answer.get("tree_id", "")).strip().casefold() != str(truth["tree_id"]).casefold():
            return False, f"tree_id 不符（期望 {truth['tree_id']}）"
        if _str_set(answer.get("actions")) != _str_set(truth.get("actions", [])):
            return False, f"actions 不符（期望 {truth.get('actions', [])}）"
        if _str_set(answer.get("evidence_required")) != _str_set(
            truth.get("evidence_required", [])
        ):
            return False, f"evidence_required 不符（期望 {truth.get('evidence_required', [])}）"
        return True, ""

    return False, f"未知 answer_kind: {answer_kind}"


# ============================================================
# 真值计算（依赖已灌种子的库 + 契约/机理文档）
# ============================================================


class TruthBuilder:
    """从运行中的库 / 契约 / 机理文档计算每题真值（只读）。"""

    def __init__(self, conn: Any, contract: Any, mechanism_doc: Any, catalog: dict[str, Any]):
        self.conn = conn
        self.contract = contract
        self.mech_doc = mechanism_doc
        self.catalog = catalog
        self.detail: dict[str, Any] = {}

    def _scalar(self, sql: str) -> Any:
        row = self.conn.execute(sql).fetchone()
        return row[0] if row else None

    def compute(self, question: dict[str, Any]) -> Any:
        spec = question["truth"]
        kind = spec["type"]
        qid = question["id"]

        if kind == "sql_scalar":
            value = self._scalar(spec["sql"])
            return int(value) if isinstance(value, int) and not isinstance(value, bool) else float(value)

        if kind == "sql_pairs":
            rows = self.conn.execute(spec["sql"]).fetchall()
            return [[str(r[0]), int(r[1])] for r in rows]

        if kind == "sql_set":
            rows = self.conn.execute(spec["sql"]).fetchall()
            return [str(r[0]) for r in rows]

        if kind == "catalog_key_relation":
            table = next(
                (t for t in self.catalog.get("tables", []) if t.get("name") == spec["work_order_table"]),
                None,
            )
            if table is None:
                raise ValueError(f"目录缺少表 {spec['work_order_table']}")
            field = next(
                (f for f in table.get("fields", []) if f.get("name") == spec["device_ref_field"]),
                None,
            )
            desc = str((field or {}).get("description", ""))
            same_source = ("不同源" not in desc) and ("映射" not in desc)
            map_table = None
            if not same_source:
                for t in self.catalog.get("tables", []):
                    cols = {f["name"] for f in t.get("fields", [])}
                    if "device_ref" in cols and "asset_no" in cols and "equipment" not in t["name"]:
                        map_table = t["name"]
                        break
            self.detail[qid] = {"device_ref_description": desc}
            return {"same_source": same_source, "mapping_table": map_table}

        if kind == "unit_then_rule":
            from app.ontology.alignment import resolve_alignment
            from app.ontology.rules import check_action

            raw_max = self._scalar(
                f"SELECT max(value) FROM scada.readings WHERE point_code = '{spec['point_code']}'"
            )
            alignment = self.contract.alignment(spec["alignment_id"])
            if alignment is None:
                raise ValueError(f"契约缺少对齐 {spec['alignment_id']}")
            res = resolve_alignment(alignment, float(raw_max))
            state = dict(spec["state"])
            state[spec["temperature_field"]] = float(res.value)
            verdict = check_action(self.contract, spec["action"], spec["params"], state=state)
            self.detail[qid] = {
                "raw_max": float(raw_max),
                "converted_temperature_c": round(float(res.value), 2),
                "note": res.note,
            }
            return {
                "allow": bool(verdict.allow),
                "violated": sorted(verdict.violated),
                "evidence": sorted(verdict.evidence),
            }

        if kind == "alignment_convert":
            from app.ontology.alignment import resolve_alignment

            raw = self._scalar(spec["sql"])
            alignment = self.contract.alignment(spec["alignment_id"])
            if alignment is None:
                raise ValueError(f"契约缺少对齐 {spec['alignment_id']}")
            res = resolve_alignment(alignment, float(raw))
            self.detail[qid] = {"raw": float(raw), "converted": round(float(res.value), 2), "note": res.note}
            return round(float(res.value), 2)

        if kind == "rule_check":
            from app.ontology.rules import check_action

            verdict = check_action(self.contract, spec["action"], spec["params"], state=spec["state"])
            self.detail[qid] = {
                "reasons": list(verdict.reasons),
                "triggered": list(verdict.triggered),
                "required_actions": list(verdict.required_actions),
            }
            if question["answer_kind"] == "verdict_allow":
                return {"allow": bool(verdict.allow)}
            return {
                "allow": bool(verdict.allow),
                "violated": sorted(verdict.violated),
                "evidence": sorted(verdict.evidence),
            }

        if kind == "contract_actions_filter":
            field = spec["field"]
            value = spec["value"]
            return sorted(
                a.id for a in self.contract.actions if str(getattr(a, field, "")) == str(value)
            )

        if kind == "interlock_detail":
            interlock = self.contract.interlock(spec["interlock_id"])
            if interlock is None:
                raise ValueError(f"契约缺少联锁 {spec['interlock_id']}")
            return {"when": interlock.when, "forbid_actions": sorted(interlock.forbid_actions)}

        if kind == "action_state_guard":
            action = self.contract.action(spec["action"])
            if action is None:
                raise ValueError(f"契约缺少动作 {spec['action']}")
            allowed: list[str] = []
            for pre in action.preconditions:
                if isinstance(pre, dict) and "state_in" in pre:
                    allowed = [str(s) for s in pre.get("state_in") or []]
                    break
            if not allowed:
                raise ValueError(f"动作 {spec['action']} 没有 state_in 前置")
            return allowed[0]

        if kind == "mechanism_eval":
            from app.knowledge.mechanism import evaluate_mechanism

            result = evaluate_mechanism(self.mech_doc, spec["mechanism_id"], spec["values"])
            hits = [h for h in result.triggered_thresholds if h.evidence]
            evidence = sorted({h.evidence for h in hits})
            self.detail[qid] = {
                "value_raw": float(result.value),
                "thresholds": [t.to_dict() for t in result.thresholds],
            }
            return {
                "value": round(float(result.value), 2),
                "triggered": bool(result.triggered),
                "evidence": evidence,
            }

        if kind == "fault_tree_match":
            from app.knowledge.mechanism import match_fault_trees

            matches = match_fault_trees(self.mech_doc, spec["query"])
            if not matches:
                raise ValueError(f"故障树无匹配: {spec['query']}")
            top = matches[0]
            self.detail[qid] = {
                "all_matches": [m.id for m in matches],
                "matched_keywords": list(top.matched_keywords),
            }
            return {
                "tree_id": top.id,
                "actions": sorted(top.actions),
                "evidence_required": sorted(top.evidence_required),
            }

        raise ValueError(f"未知 truth.type: {kind}")


# ============================================================
# 组装与运行
# ============================================================


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build_system_prompt(tier: str, context: str, question: str, answer_hint: str) -> tuple[str, str]:
    system = (
        "你是工业设备运维数据助手。只能依据给定「上下文」中写明的知识回答；"
        "上下文没有写明的知识请把 answer 设为 null，严禁编造。\n"
        "输出要求：只输出一个 JSON 对象 {\"answer\": <值>}，不要输出解释或代码块标记。"
    )
    human = (
        f"# 上下文（{tier}）\n{context}\n\n"
        f"# 题目\n{question}\n\n"
        f"# 答案格式\n{answer_hint}\n"
        "只输出 JSON。"
    )
    return system, human


def _parse_json_answer(text: str) -> Any:
    """从模型输出里提取 {"answer": ...}；解析失败返回 None。"""
    raw = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, flags=re.S)
    if fenced:
        raw = fenced.group(1)
    elif not raw.startswith("{"):
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            raw = raw[start : end + 1]
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if isinstance(payload, dict) and "answer" in payload:
        return payload["answer"]
    return payload if isinstance(payload, (dict, list)) else None


def _resolve_api_key() -> str:
    """真模型档的 key：环境变量优先，其次 backend/.env 的 LLM_API_KEY。"""
    env = (os.environ.get("LLM_API_KEY") or "").strip()
    if env:
        return env
    try:
        from dotenv import dotenv_values

        return (dotenv_values(BACKEND_ROOT / ".env").get("LLM_API_KEY") or "").strip()
    except Exception:  # pragma: no cover
        return ""


class Experiment:
    def __init__(self) -> None:
        import yaml

        from app.knowledge.mechanism import load_mechanism_file
        from app.ontology.loader import load_contract_file
        from app.storage import dbx

        self.conn = dbx.connect()
        self.catalog = yaml.safe_load((PACK_ROOT / "data" / "catalog.yaml").read_text(encoding="utf-8"))
        ontology_text = (PACK_ROOT / "ontology.yaml").read_text(encoding="utf-8")
        mechanism_text = (PACK_ROOT / "mechanism.yaml").read_text(encoding="utf-8")
        self.contract = load_contract_file(PACK_ROOT / "ontology.yaml").contract
        self.mech_doc = load_mechanism_file(PACK_ROOT / "mechanism.yaml")
        self.contexts = build_tier_contexts(self.catalog, ontology_text, mechanism_text)
        self.question_set = load_question_set()
        self.truth_builder = TruthBuilder(self.conn, self.contract, self.mech_doc, self.catalog)

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # pragma: no cover
            pass

    def _assert_seeded(self) -> None:
        row = self.conn.execute("SELECT count(*) FROM eam.equipment").fetchone()
        count = int(row[0]) if row else 0
        if count <= 0:
            raise SystemExit(
                "开发库未灌设备种子：先跑 `python scripts/seed_equipment_ops.py`（只读 SELECT，不写库）"
            )

    def run_offline(self) -> dict[str, Any]:
        self._assert_seeded()
        rows: list[dict[str, Any]] = []
        for q in self.question_set["questions"]:
            truth = self.truth_builder.compute(q)
            tier_result: dict[str, Any] = {}
            for tier in TIERS:
                missing = blocked_obstacles(q, self.contexts[tier])
                answer = None if missing else truth
                ok, note = grade_answer(q["answer_kind"], truth, answer)
                tier_result[tier] = {
                    "blocked_by": missing,
                    "answer": answer,
                    "correct": ok,
                    "note": note,
                }
            rows.append(
                {
                    "id": q["id"],
                    "category": q["category"],
                    "question": q["question"],
                    "answer_kind": q["answer_kind"],
                    "truth": truth,
                    "truth_detail": self.truth_builder.detail.get(q["id"], {}),
                    "tiers": tier_result,
                    "offline_solvable": [t for t in TIERS if not tier_result[t]["blocked_by"]],
                }
            )
        return self._assemble(
            "offline",
            rows,
            boundary=[
                "离线档作答器是**上下文门控桩**：该档上下文写明的知识（obstacles tokens 命中）才作答，"
                "否则返回 null（无法作答）⇒ 分数度量的是「三档上下文各含多少解题必需的知识」，"
                "用于验证三档构造、真值可计算性与评分口径，**不是模型能力结论**",
                "真模型档（--mode real）需 LLM_API_KEY；本次未在真模型档运行（见报告「真模型档」小节）",
                "查询类真值来自开发库种子（设备 12 / 测点 24 / 读数按种子时点生成）；"
                "种子时点变化会改变读数类极值（Q08/Q10 的数值据库现算，仍与库一致）",
                "机理/判定类真值来自包内 ontology.yaml / mechanism.yaml 与确定性求值器，未调用任何模型",
            ],
            content_concluded=False,
        )

    def run_real(self) -> dict[str, Any]:
        from langchain_core.messages import HumanMessage, SystemMessage

        from app.utils.llm import chat_invoke, get_llm

        self._assert_seeded()
        llm = get_llm()
        rows: list[dict[str, Any]] = []
        for q in self.question_set["questions"]:
            truth = self.truth_builder.compute(q)
            tier_result: dict[str, Any] = {}
            for tier in TIERS:
                system, human = build_system_prompt(
                    tier, self.contexts[tier], q["question"], q.get("answer_hint", "")
                )
                response = chat_invoke(
                    llm,
                    [SystemMessage(content=system), HumanMessage(content=human)],
                    node="ontology_ablation",
                )
                content = getattr(response, "content", None)
                if isinstance(content, list):
                    content = "".join(
                        str(part.get("text", "")) if isinstance(part, dict) else str(part)
                        for part in content
                    )
                raw_text = str(content or "")
                answer = _parse_json_answer(raw_text)
                ok, note = grade_answer(q["answer_kind"], truth, answer)
                tier_result[tier] = {
                    "answer": answer,
                    "raw": raw_text[:2000],
                    "correct": ok,
                    "note": note,
                }
            rows.append(
                {
                    "id": q["id"],
                    "category": q["category"],
                    "question": q["question"],
                    "answer_kind": q["answer_kind"],
                    "truth": truth,
                    "truth_detail": self.truth_builder.detail.get(q["id"], {}),
                    "tiers": tier_result,
                }
            )
        return self._assemble(
            "real",
            rows,
            boundary=[
                "真模型档是真实 LLM 调用；模型/提供方/日期见 meta.model 与 meta.generated_at",
                "得分只反映本次调用采样结果（temperature/模型版本影响可复现性）",
            ],
            content_concluded=True,
        )

    def _assemble(
        self,
        mode: str,
        rows: list[dict[str, Any]],
        *,
        boundary: list[str],
        content_concluded: bool,
    ) -> dict[str, Any]:
        total = len(rows)
        by_tier: dict[str, Any] = {}
        by_tier_category: dict[str, Any] = {}
        for tier in TIERS:
            correct = sum(1 for r in rows if r["tiers"][tier]["correct"])
            by_tier[tier] = {
                "correct": correct,
                "total": total,
                "accuracy": round(correct / total, 4) if total else 0.0,
            }
            cat_map: dict[str, Any] = {}
            for cat in sorted({r["category"] for r in rows}):
                cat_rows = [r for r in rows if r["category"] == cat]
                cat_correct = sum(1 for r in cat_rows if r["tiers"][tier]["correct"])
                cat_map[cat] = {
                    "correct": cat_correct,
                    "total": len(cat_rows),
                    "accuracy": round(cat_correct / len(cat_rows), 4) if cat_rows else 0.0,
                }
            by_tier_category[tier] = cat_map
        meta: dict[str, Any] = {
            "script": "scripts/dev/run_ontology_ablation.py",
            "generated_at": _now_iso(),
            "mode": mode,
            "pack": self.question_set["meta"].get("pack", "equipment_ops"),
            "question_count": total,
            "tiers": list(TIERS),
            "tier_context_chars": {t: len(self.contexts[t]) for t in TIERS},
            "tier_context_sha256": {t: _sha256(self.contexts[t]) for t in TIERS},
            "tier_nesting_ok": (
                self.contexts["T0"] in self.contexts["T1"] and self.contexts["T1"] in self.contexts["T2"]
            ),
            "content_concluded": content_concluded,
            "boundary": boundary,
            "truth_sources": [
                "SQL（开发库种子，只读）",
                "app.ontology.rules.check_action",
                "app.ontology.alignment.resolve_alignment",
                "app.knowledge.mechanism.evaluate_mechanism",
                "app.knowledge.mechanism.match_fault_trees",
            ],
        }
        if mode == "real":
            from app.utils.llm import describe_llm

            meta["model"] = describe_llm()
        return {
            "meta": meta,
            "scores": {"by_tier": by_tier, "by_tier_category": by_tier_category},
            "questions": rows,
        }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # ⚠️ 按字节写（LF）—— `write_text` 在 Windows 上会把 `\n` 转成 `\r\n`
    #   ⇒ 行锚点守卫失配（`tests/test_generator_line_ending_guard.py` 守着）。
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    path.write_bytes(text.encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="本体增强对照实验（24 题 × 三档）")
    parser.add_argument("--mode", choices=("offline", "real"), default="offline")
    parser.add_argument("--out", default="", help="输出 JSON 路径（缺省 docs/baseline/ontology-ablation-<mode>.json）")
    args = parser.parse_args(argv)
    out = Path(args.out) if args.out else OUT_PATHS[args.mode]

    if args.mode == "real" and not _resolve_api_key():
        print(
            "[ontology-ablation] 真模型档未运行：未找到 LLM_API_KEY（backend/.env 与进程环境均为空）"
            " ⇒ 拒绝写假数（未验证）；离线档可跑 --mode offline",
            file=sys.stderr,
        )
        return 2

    exp = Experiment()
    try:
        payload = exp.run_offline() if args.mode == "offline" else exp.run_real()
    finally:
        exp.close()
    _write_json(out, payload)

    by_tier = payload["scores"]["by_tier"]
    label = "离线档（上下文门控桩，非模型能力结论）" if args.mode == "offline" else "真模型档"
    print(f"[ontology-ablation] 模式={args.mode} {label} 题目数={payload['meta']['question_count']}")
    for tier in TIERS:
        item = by_tier[tier]
        print(f"  {tier}: {item['correct']}/{item['total']} (accuracy={item['accuracy']:.4f})")
    print(f"[ontology-ablation] 产物: {out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
