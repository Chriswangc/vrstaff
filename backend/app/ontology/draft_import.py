"""
================================================================
模块名: app/ontology/draft_import.py
作用: L2 契约的 **AO 离线初稿导入** —— 拉取 AO 术语/规则 → 生成草案 + diff
级别: L2 · 本体契约层
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.4 / S2
================================================================

设计思路:
  1. ⭐ **只产草案，绝不覆盖正式契约**：草案落
     `<数据根>/ontology/drafts/draft_*.yaml` + 同名 `.json` 元数据，并附
     diff 摘要；正式写入只能由人工审阅后走 `PUT /api/ontology/contract`。
  2. ⭐ **AO 只在这条离线路径上被调用**（运行时只读契约、不连 AO）。
     传输层复用 `app/ontology/client.py`（凭据只进 header、不进日志）。
  3. ⚠️ **显式校验响应，不假装解决上游限制**：
     · 非 2xx / 401/403 / 非 JSON / 结构不符合预期 ⇒ 抛明确异常（带端点与
       状态码），**不静默当成空列表**；
     · AO 的 `/ingest`/`/semantic/reset` 非阻塞、connector 缺失时静默跳过、
       重编译是否覆盖人工编辑未核实 ⇐ 写在 `UPSTREAM_LIMITATIONS` 里随
       草案元数据返回，供人工复核时知情。
  4. ⭐ **相似度候选永不自动等价**：术语 → 对象属性的候选对齐按
     `alignment.propose_alignment` 生成（置信度 × 0.8、review=pending、
     类型非 equivalent）。

抽象映射:
  `import_draft(client, contract=..., base_version=..., draft_root=...)`
    ──▶ 拉取 `/api/terms` + `/api/rules`
    ──▶ 映射为草案契约（仅新增候选，不改既有条目）
    ──▶ 结构 diff + 落盘草案

运行方式: 由 `app/ontology/service.py::draft_import` / API 调用。
================================================================
"""

from __future__ import annotations

import copy
import difflib
import json
import logging
import re
import time
import uuid
from pathlib import Path
from typing import Any, Mapping

from app.ontology import alignment as alignment_mod
from app.ontology.contract import (
    SEVERITIES,
    Contract,
    ContractError,
    parse_contract,
)

logger = logging.getLogger(__name__)

#: 自动候选对齐的最低相似度阈值（低于它归入 unmapped_terms）
CANDIDATE_MIN_SIMILARITY = 0.75

#: 草案相比正式契约**只增不改**（人工可在审阅后自行调整）
_DIFF_SECTIONS: tuple[str, ...] = (
    "objects",
    "relations",
    "constraints",
    "actions",
    "states",
    "alignments",
    "interlocks",
)

#: 已知的 AO 上游限制（随草案返回；**不假装解决**）
UPSTREAM_LIMITATIONS: tuple[str, ...] = (
    "AO 的 /ingest、/ingest/delete、/semantic/reset 是非阻塞的：VRstaff 只能保证按顺序发出，不能保证 AO 侧按顺序执行。",
    "AO 在 connector 找不到时会静默跳过（响应仍可能是 200）—— 本导入只做显式结构与状态校验，不把 200 当作「全部语义已覆盖」。",
    "AO 重新编译是否会覆盖人工编辑至今未核实 ⇒ 导入前请先自行导出快照；本导入不会触发 AO 生成/重建。",
)


class DraftImportError(RuntimeError):
    """草案导入失败的基类。"""


class DraftNotConfigured(DraftImportError):
    """AO 未配置（缺 AO_BASE_URL / AO_API_TOKEN）⇒ API 映射 503。"""


class DraftUpstreamError(DraftImportError):
    """AO 返回非 2xx / 凭据被拒 ⇒ API 映射 502。"""

    def __init__(self, message: str, *, endpoint: str = "", status: int = 0) -> None:
        super().__init__(message)
        self.endpoint = endpoint
        self.status = status


class DraftResponseError(DraftImportError):
    """AO 返回 2xx 但响应体不是预期 JSON 结构 ⇒ 显式失败（不静默空列表）。"""

    def __init__(self, message: str, *, endpoint: str = "") -> None:
        super().__init__(message)
        self.endpoint = endpoint


# ============================================================
# AO 拉取（每条响应都显式校验）
# ============================================================


def _get_json(client: Any, path: str, *, params: Mapping[str, Any] | None = None) -> Any:
    from app.ontology.client import AoNotConfigured, AoUpstreamError

    try:
        resp = client.get(path, params=dict(params or {}), timeout=20.0)
    except AoNotConfigured as exc:
        raise DraftNotConfigured(str(exc)) from exc
    except AoUpstreamError as exc:
        raise DraftUpstreamError(
            f"AO 不可达（{path}）: {exc}", endpoint=path, status=int(getattr(exc, "status", 0) or 0)
        ) from exc

    status = int(getattr(resp, "status", 0) or 0)
    if status in (401, 403):
        raise DraftUpstreamError(
            "AO 拒绝了服务账号凭据（检查 AO_API_TOKEN）", endpoint=path, status=status
        )
    if not (200 <= status < 300):
        raise DraftUpstreamError(
            f"AO 返回 {status}（{path}）", endpoint=path, status=status
        )

    content_type = ""
    if hasattr(resp, "content_type"):
        content_type = str(resp.content_type() or "")
    if content_type and "json" not in content_type.lower():
        raise DraftResponseError(
            f"AO 响应不是 JSON（{path}, content-type={content_type!r}）", endpoint=path
        )
    try:
        return resp.json()
    except ValueError as exc:
        raise DraftResponseError(
            f"AO 响应不是合法 JSON（{path}）: {exc}", endpoint=path
        ) from exc


def _extract_list(payload: Any, *, keys: tuple[str, ...], endpoint: str) -> list[Any]:
    """从 AO 响应体里取列表；结构不符 ⇒ `DraftResponseError`（不静默空列表）。"""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, Mapping):
        for key in keys:
            value = payload.get(key)
            if isinstance(value, list):
                return value
        data = payload.get("data")
        if isinstance(data, list):
            return data
        if isinstance(data, Mapping):
            for key in keys:
                value = data.get(key)
                if isinstance(value, list):
                    return value
    raise DraftResponseError(
        f"AO 响应结构不符合预期（{endpoint}）：需要包含 {list(keys)} 列表",
        endpoint=endpoint,
    )


def fetch_terms(client: Any) -> list[Any]:
    payload = _get_json(client, "/api/terms", params={"limit": 200})
    return _extract_list(payload, keys=("terms", "items"), endpoint="/api/terms")


def fetch_rules(client: Any) -> list[Any]:
    payload = _get_json(client, "/api/rules")
    return _extract_list(payload, keys=("rules", "items"), endpoint="/api/rules")


# ============================================================
# 映射：AO → 草案候选
# ============================================================


def _slug(value: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    if not out:
        out = "x"
    if out[0].isdigit():
        out = f"n_{out}"
    return out


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def _candidate_targets(draft: Mapping[str, Any]) -> list[tuple[str, str]]:
    targets: list[tuple[str, str]] = []
    for obj in draft.get("objects") or []:
        if not isinstance(obj, Mapping):
            continue
        oid = str(obj.get("id") or "")
        for attr in obj.get("attributes") or []:
            if isinstance(attr, Mapping) and attr.get("id"):
                targets.append((oid, str(attr["id"])))
    return targets


def _unique_id(base: str, existing: set[str]) -> str:
    candidate = base
    n = 2
    while candidate in existing:
        candidate = f"{base}_{n}"
        n += 1
    existing.add(candidate)
    return candidate


def _map_terms(
    draft: dict[str, Any],
    terms: list[Any],
    *,
    warnings: list[str],
) -> tuple[int, list[dict[str, Any]]]:
    """把 AO 术语映射为**待复核**对齐候选（只追加，不改既有）。"""
    existing = {str(a.get("id")) for a in draft.get("alignments") or [] if isinstance(a, Mapping)}
    existing_pairs = {
        (str(a.get("from")), str(a.get("to")))
        for a in draft.get("alignments") or []
        if isinstance(a, Mapping)
    }
    targets = _candidate_targets(draft)
    mapped = 0
    unmapped: list[dict[str, Any]] = []
    for idx, term in enumerate(terms):
        if not isinstance(term, Mapping):
            warnings.append(f"忽略第 {idx + 1} 个术语：不是对象")
            continue
        term_id = str(term.get("id") or term.get("term_id") or term.get("name") or "").strip()
        name = str(term.get("name") or term_id).strip()
        if not term_id or not name:
            warnings.append(f"忽略第 {idx + 1} 个术语：缺少 id/name")
            continue
        # 候选属性：显式指定（table/column 或 attribute）优先，否则按名称相似度
        explicit_target = str(term.get("attribute") or "").strip()
        raw_similarity = term.get("similarity")
        has_raw_similarity = isinstance(raw_similarity, (int, float)) and not isinstance(
            raw_similarity, bool
        )
        needle = _norm(name)
        ratios: dict[tuple[str, str], float] = {}
        for obj_id, attr_id in targets:
            ratios[(obj_id, attr_id)] = round(
                difflib.SequenceMatcher(None, needle, _norm(attr_id)).ratio(), 3
            )
        best_target: tuple[str, str] | None = None
        if explicit_target:
            for pair in ratios:
                if explicit_target in (f"{pair[0]}.{pair[1]}", pair[1]):
                    best_target = pair
                    break
        if best_target is None and ratios:
            best_target = max(ratios, key=lambda pair: ratios[pair])
        if has_raw_similarity and isinstance(raw_similarity, (int, float)):
            best_similarity = max(0.0, min(1.0, float(raw_similarity)))
        else:
            best_similarity = ratios.get(best_target, 0.0) if best_target is not None else 0.0
        if best_target is None or best_similarity < CANDIDATE_MIN_SIMILARITY:
            unmapped.append(
                {
                    "term": term_id,
                    "name": name,
                    "similarity": best_similarity,
                    "reason": f"没有相似度 >= {CANDIDATE_MIN_SIMILARITY} 的对象属性",
                }
            )
            continue
        obj_id, attr_id = best_target
        from_ref = f"ao.term:{term_id}"
        to_ref = f"{obj_id}.{attr_id}"
        if (from_ref, to_ref) in existing_pairs:
            warnings.append(f"术语 {term_id} 的对齐候选已存在（{to_ref}），跳过")
            continue
        kind = str(term.get("mapping_type") or "alias").strip().lower()
        if kind == "equivalent" or kind not in ("conversion", "conditional", "alias", "aggregate"):
            warnings.append(
                f"术语 {term_id} 的 mapping_type={kind!r} 不合法，改用 alias（自动候选不得等价）"
            )
            kind = "alias"
        condition = str(term.get("condition") or "").strip() or (
            f"AO 术语 {name}（{term_id}）候选映射到 {obj_id}.{attr_id}，需人工确认语义与单位"
        )
        base_id = f"ao_term_{_slug(term_id)}_{_slug(obj_id)}_{_slug(attr_id)}"
        al_id = _unique_id(base_id, existing)
        try:
            proposal = alignment_mod.propose_alignment(
                alignment_id=al_id,
                from_ref=from_ref,
                to_ref=to_ref,
                similarity=best_similarity,
                kind=kind,
                condition=condition,
                source=str(term.get("source") or "AO 初稿（离线导入）"),
                description=str(term.get("description") or ""),
            )
        except ValueError as exc:
            warnings.append(f"术语 {term_id} 未纳入初稿: {exc}")
            continue
        draft.setdefault("alignments", []).append(proposal)
        existing_pairs.add((from_ref, to_ref))
        mapped += 1
    return mapped, unmapped


def _map_rules(
    draft: dict[str, Any],
    rules: list[Any],
    *,
    warnings: list[str],
) -> tuple[int, list[dict[str, Any]]]:
    """把结构化的 AO 规则映射为约束候选；结构不足的显式记入 unmapped。"""
    object_ids = {
        str(o.get("id")) for o in draft.get("objects") or [] if isinstance(o, Mapping)
    }
    existing = {str(c.get("id")) for c in draft.get("constraints") or [] if isinstance(c, Mapping)}
    mapped = 0
    unmapped: list[dict[str, Any]] = []
    for idx, rule in enumerate(rules):
        if not isinstance(rule, Mapping):
            warnings.append(f"忽略第 {idx + 1} 条规则：不是对象")
            continue
        rule_id = str(rule.get("id") or rule.get("rule_id") or rule.get("name") or "").strip()
        if not rule_id:
            warnings.append(f"忽略第 {idx + 1} 条规则：缺少 id")
            continue
        scope = str(rule.get("scope") or "").strip()
        when = str(rule.get("when") or rule.get("expression") or "").strip()
        forbid = rule.get("forbid_actions") or []
        require = rule.get("require_actions") or []
        if isinstance(forbid, str):
            forbid = [forbid]
        if isinstance(require, str):
            require = [require]
        structured = (
            bool(scope)
            and bool(when)
            and isinstance(forbid, list)
            and isinstance(require, list)
            and bool(forbid or require)
        )
        if not structured:
            unmapped.append(
                {
                    "rule": rule_id,
                    "reason": "规则缺少结构化字段（scope / when / forbid_actions 或 require_actions），需人工改写为约束",
                }
            )
            continue
        if scope not in object_ids:
            warnings.append(f"规则 {rule_id} 未纳入初稿: scope {scope!r} 不是已声明对象")
            continue
        severity = str(rule.get("severity") or "block_action").strip()
        if severity not in SEVERITIES:
            warnings.append(f"规则 {rule_id} 的 severity={severity!r} 不合法，按 block_action 处理")
            severity = "block_action"
        candidate = {
            "id": _unique_id(f"ao_rule_{_slug(rule_id)}", existing),
            "scope": scope,
            "when": when,
            "effect": {"forbid_actions": [str(x) for x in forbid], "require_actions": [str(x) for x in require]},
            "severity": severity,
            "message": str(rule.get("message") or rule.get("name") or rule_id),
            "evidence": str(rule.get("evidence") or f"AO rule:{rule_id}"),
        }
        if rule.get("mechanism_ref"):
            candidate["mechanism_ref"] = str(rule["mechanism_ref"])
        trial = copy.deepcopy(draft)
        trial["constraints"] = list(trial.get("constraints") or []) + [candidate]
        try:
            parse_contract(trial)
        except ContractError as exc:
            warnings.append(f"规则 {rule_id} 未纳入初稿（校验不通过）: {exc}")
            existing.discard(candidate["id"])
            continue
        draft["constraints"] = trial["constraints"]
        mapped += 1
    return mapped, unmapped


# ============================================================
# 结构 diff
# ============================================================


def _index_section(section: str, data: Any) -> dict[str, Any]:
    if section == "states":
        if isinstance(data, Mapping):
            return {str(k): v for k, v in data.items()}
        return {}
    if not isinstance(data, list):
        return {}
    out: dict[str, Any] = {}
    for item in data:
        if isinstance(item, Mapping) and item.get("id") is not None:
            out[str(item["id"])] = item
    return out


def diff_contracts(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[dict[str, Any]]:
    """纯结构 diff（按 section + id 对比；states 按对象 id 对比）。"""
    diffs: list[dict[str, Any]] = []
    for section in _DIFF_SECTIONS:
        old_items = _index_section(section, old.get(section))
        new_items = _index_section(section, new.get(section))
        for key in sorted(set(new_items) - set(old_items)):
            diffs.append({"section": section, "id": key, "change": "added"})
        for key in sorted(set(old_items) - set(new_items)):
            diffs.append({"section": section, "id": key, "change": "removed"})
        for key in sorted(set(old_items) & set(new_items)):
            if old_items[key] != new_items[key]:
                o = old_items[key] if isinstance(old_items[key], Mapping) else {}
                n = new_items[key] if isinstance(new_items[key], Mapping) else {}
                fields = sorted(
                    k
                    for k in set(o) | set(n)
                    if o.get(k) != n.get(k)
                )
                diffs.append(
                    {"section": section, "id": key, "change": "changed", "fields": fields}
                )
    return diffs


# ============================================================
# 入口
# ============================================================


def _default_client() -> Any:
    from app.config import settings
    from app.ontology.client import AoClient

    return AoClient(
        base_url=settings.AO_BASE_URL,
        ingestion_url=settings.AO_INGESTION_URL,
        api_token=settings.AO_API_TOKEN,
        user_id=settings.AO_USER_ID,
        timeout_s=settings.AO_TIMEOUT_S,
    )


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{uuid.uuid4().hex[:8]}")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def import_draft(
    *,
    contract: Contract,
    base_version: str,
    draft_root: str | Path,
    client: Any = None,
    database_name: str = "",
) -> dict[str, Any]:
    """拉 AO 初稿并生成草案（**不改正式契约**）。"""
    active_client = client if client is not None else _default_client()
    if not getattr(active_client, "configured", False):
        raise DraftNotConfigured(
            "AO 未配置（AO_BASE_URL / AO_API_TOKEN 至少缺一个）—— 无法导入初稿"
        )

    terms = fetch_terms(active_client)
    rules = fetch_rules(active_client)

    current = contract.to_dict()
    draft = copy.deepcopy(current)
    warnings: list[str] = []
    if database_name:
        warnings.append(f"database_name={database_name!r} 仅作记录：本导入按 AO 全局术语/规则拉取")
    mapped_terms, unmapped_terms = _map_terms(draft, terms, warnings=warnings)
    mapped_rules, unmapped_rules = _map_rules(draft, rules, warnings=warnings)

    # 草案必须仍然是合法契约（候选只应是可加载的初稿；否则显式失败）
    try:
        parse_contract(draft)
    except ContractError as exc:
        raise DraftImportError(f"AO 初稿映射结果不合法: {exc}") from exc

    diff = diff_contracts(current, draft)
    try:
        import yaml
    except Exception as exc:  # pragma: no cover - pyyaml 是运行依赖
        raise DraftImportError(f"YAML 序列化不可用: {exc}") from exc
    draft_yaml = yaml.safe_dump(draft, allow_unicode=True, sort_keys=False)

    stamp = time.strftime("%Y%m%dT%H%M%S", time.localtime())
    draft_id = f"draft_{stamp}_{uuid.uuid4().hex[:8]}"
    root = Path(draft_root)
    yaml_path = root / f"{draft_id}.yaml"
    meta_path = root / f"{draft_id}.json"
    _atomic_write(yaml_path, draft_yaml)
    metadata: dict[str, Any] = {
        "draft_id": draft_id,
        "created_at": time.time(),
        "base_version": base_version,
        "source": {"terms": len(terms), "rules": len(rules)},
        "mapped": {"terms": mapped_terms, "rules": mapped_rules},
        "unmapped_terms": unmapped_terms,
        "unmapped_rules": unmapped_rules,
        "diff": diff,
        "warnings": warnings,
        "limitations": list(UPSTREAM_LIMITATIONS),
        "yaml_file": yaml_path.name,
    }
    _atomic_write(meta_path, json.dumps(metadata, ensure_ascii=False, indent=2))

    logger.info(
        "[ontology.draft_import] 草案 %s 已生成（terms=%d→%d, rules=%d→%d, diff=%d）",
        draft_id,
        len(terms),
        mapped_terms,
        len(rules),
        mapped_rules,
        len(diff),
    )
    return {
        "draft_id": draft_id,
        "base_version": base_version,
        "draft_yaml": draft_yaml,
        "diff": diff,
        "warnings": warnings,
        "unmapped_terms": unmapped_terms,
        "unmapped_rules": unmapped_rules,
        "limitations": list(UPSTREAM_LIMITATIONS),
        "saved_to": str(yaml_path),
        "metadata_path": str(meta_path),
    }
