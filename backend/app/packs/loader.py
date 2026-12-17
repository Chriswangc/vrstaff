"""
================================================================
模块名: app/packs/loader.py
作用: 领域包的加载与**字段级**校验（纯函数接缝，不碰 DB / 不调 LLM）
================================================================
设计思路:
  1. ⭐ **纯函数接缝**：输入目录路径，输出只读包对象或字段级错误清单。
     没有任何 I/O 之外的副作用（不写库、不起服务、不读 .env）⇒
     可以在测试里用**临时目录里的夹具包**直接测它，
     这正是"接入验收守卫"的四个接缝之一（规约决策 45）。

  2. ⭐ **不静默降级**（ADR-0006 决定 2）：
     领域画像类配置不参与静默降级 —— 清单不合法就**拒绝启动**。
     旧实现（app/domain/loader.py）的纪律是"失败即抛"；
     这里改成"返回错误对象"，是为了**一次报全部错误**而不是
     修一个跑一次。调用方必须把它当致命错误处理（见 `assert_valid_pack`）。

  3. ⚠️ **凭据只经环境变量**（ADR-0006 决定 8）：
     清单里写 `${VAR}` 占位，loader 从进程环境取值。
     解析出来的值**不进日志、不进错误信息**（错误信息里只出现变量名）。

  4. ⚠️ 字段级错误必须说清"哪个字段、期望什么、实际是什么"：
     只说"包非法"的话，实施人员得自己回去找哪一行写错了。
================================================================
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from app.packs.models import (
    AGENT_ROLES,
    AgentSpec,
    FieldError,
    KnowledgeSpec,
    McpServerDecl,
    Notice,
    OntologySpec,
    Pack,
    PackErrors,
    PackLoadError,
    RedactionRule,
    RedactionSpec,
    SafetySpec,
    ToolDecl,
    TransferGroup,
    TransferSpec,
)

#: 仓库根（`backend/app/packs/loader.py` → `VRstaff/`）
#:
#: ⚠️ 层级别数错：`parents[0]=app/packs`、`parents[1]=app`、`parents[2]=backend`、
#:   `parents[3]=<repo root>`。包目录 `packs/` 在**仓库根**，不在 backend 下。
REPO_ROOT = Path(__file__).resolve().parents[3]

#: 后端根（测试夹具在 `backend/tests/fixtures/packs/`）
BACKEND_ROOT = Path(__file__).resolve().parents[2]

#: 内置 schema 文件
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.json"

#: `${VAR}` 占位符
_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

#: 允许的包 id 形态（与 schema 的 pattern 一致）
_PACK_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


#: `PackLoadError` 直接来自 `models`（见 models.PackLoadError 的说明：
#: 必须是同一个类对象，否则 `except PackLoadError` 在不同 import 路径下
#: 抓到不同的类 —— conftest 会重载 app.* 模块，类身份不一致会让守卫莫名其妙红）。
#: 本模块只是把它**再导出**（`from app.packs.loader import PackLoadError` 仍可用）。


# ============================================================
# YAML 载入
# ============================================================


def _load_yaml(path: Path) -> dict[str, Any]:
    """读 YAML 清单。

    ⚠️ 用 `yaml.safe_load` —— `yaml.load` 能构造任意 Python 对象，
    而包清单是**配置**（ADR-0006 决定 10：领域包是受信任配置，
    但受信任不等于该用能执行代码的载入方式）。
    """
    try:
        import yaml
    except ImportError as e:  # pragma: no cover - 依赖缺失是环境问题
        raise PackLoadError(
            "缺少 PyYAML 依赖 —— 请在 backend/requirements.txt 里显式声明 "
            "`PyYAML>=6`（venv 里碰巧有不是契约）"
        ) from e

    if not path.exists():
        raise PackLoadError(f"包清单不存在: {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise PackLoadError(f"包清单读取失败: {path} ({e})") from e

    try:
        data = yaml.safe_load(text)
    except Exception as e:  # noqa: BLE001 - yaml 的异常类型不统一
        raise PackLoadError(f"包清单不是合法 YAML: {path} ({e})") from e

    if not isinstance(data, dict):
        raise PackLoadError(f"包清单顶层必须是映射（dict），实际是 {type(data).__name__}: {path}")
    return data


def _load_schema() -> dict[str, Any]:
    if not SCHEMA_PATH.exists():
        raise PackLoadError(f"内置 schema 文件缺失: {SCHEMA_PATH}")
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


# ============================================================
# schema 校验 → 字段级错误
# ============================================================


def _pointer(path: str, key: str | int) -> str:
    """字段路径。

    ⚠️ 数组下标**不带点**：`employees[0].handoff_to[0]`，
    不是 `employees.[0].handoff_to.[0]` —— 前者能直接粘进 YAML 里定位，
    后者看着像拼错了。
    """
    if isinstance(key, int):
        return f"{path}[{key}]" if path else f"[{key}]"
    return f"{path}.{key}" if path else str(key)


def _schema_errors(data: Any, schema: dict[str, Any]) -> list[FieldError]:
    """跑 JSON Schema，把每条错误翻译成字段级错误。

    ⚠️ 用 jsonschema 而不是手写 if —— 规则的**单一真相源**是 schema.json，
    手写一份 Python 校验器等于多一个真相源，两边必然漂。

    ⚠️⚠️ jsonschema 对 `required` / `additionalProperties` 这两条，
    报错的 `absolute_path` 停在**父对象**上（"welcome: 'description' is a
    required property"）—— 实施人员看到这句话得自己再找一层。
    ⇒ 这里把这两条**下钻到具体子字段**（`welcome.description`）。
    """
    try:
        import jsonschema
    except ImportError as e:  # pragma: no cover - 依赖缺失是环境问题
        raise PackLoadError(
            "缺少 jsonschema 依赖 —— 请在 backend/requirements.txt 里显式声明 "
            "`jsonschema>=4`（venv 里碰巧有不是契约）"
        ) from e

    validator = jsonschema.Draft202012Validator(schema)
    errors: list[FieldError] = []
    for err in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path)):
        path = ""
        for part in err.absolute_path:
            path = _pointer(path, part)

        # ---- `required`：下钻到缺失的那个子字段 ----
        if err.validator == "required" and isinstance(err.instance, dict):
            missing = [
                name
                for name in (err.validator_value or [])
                if name not in err.instance
            ]
            for name in missing:
                errors.append(
                    FieldError(
                        field=_pointer(path, name),
                        message=f"缺少必填字段（期望 {json.dumps(err.validator_value, ensure_ascii=False)}）",
                    )
                )
            if missing:
                continue

        # ---- `additionalProperties`：指出多余的那个键 ----
        if err.validator == "additionalProperties" and isinstance(err.instance, dict):
            allowed = set(err.schema.get("properties") or {})
            extra = sorted(set(err.instance) - allowed)
            for name in extra:
                errors.append(
                    FieldError(
                        field=_pointer(path, name),
                        message="清单里有这个字段，但 schema 不认（多余字段会让拼错的键被静默忽略）",
                    )
                )
            if extra:
                continue

        errors.append(
            FieldError(
                field=path or "<root>",
                message=f"{err.message}（期望 {json.dumps(err.validator, ensure_ascii=False)}）",
            )
        )
    return errors


# ============================================================
# 语义校验（schema 管不到的）
# ============================================================


def _semantic_errors(data: dict[str, Any]) -> list[FieldError]:
    """schema 之外的语义校验。

    ⚠️ 这些是"schema 表达不了"的关系型约束：id 唯一、引用存在、
    条件条款必须有 keywords、`${VAR}` 必须能在环境里找到。
    """
    errors: list[FieldError] = []

    # ---- notice id 唯一 ----
    notices = (data.get("safety") or {}).get("notices") or []
    seen_notice: set[str] = set()
    for i, n in enumerate(notices):
        nid = n.get("id")
        if nid in seen_notice:
            errors.append(
                FieldError(
                    field=_pointer("safety", f"notices[{i}].id"),
                    message=f"条款 id 重复: {nid!r}（合规层按 id 去重，重复会互相覆盖）",
                )
            )
        seen_notice.add(nid)
        # 条件条款必须有 keywords，否则没有任何兜底路径
        if n.get("always", True) is False and not (n.get("keywords") or []):
            errors.append(
                FieldError(
                    field=_pointer("safety", f"notices[{i}].keywords"),
                    message="条件条款必须给 keywords —— 否则模型没附上时没有任何兜底路径",
                )
            )

    # ---- 脱敏关联的条款 id 必须存在 ----
    notice_ids = {n.get("id") for n in notices}
    redaction_raw = (data.get("safety") or {}).get("redaction") or {}
    notice_id = redaction_raw.get("notice_id")
    if notice_id and notice_id not in notice_ids:
        errors.append(
            FieldError(
                field="safety.redaction.notice_id",
                message=(
                    f"指向的条款 {notice_id!r} 不存在（已声明: {sorted(x for x in notice_ids if x)}）"
                    " —— 脱敏发生后就没有可附的说明"
                ),
            )
        )

    # ---- 智能体名册（agents）：唯一主管 + 分派白名单 + 工具来源存在 ----
    agents = data.get("agents") or []
    agent_ids = [a.get("id") for a in agents]
    seen_agents: set[str] = set()
    declared_servers = set(((data.get("tools") or {}).get("builtin") or []))
    for s in ((data.get("tools") or {}).get("mcp_servers")) or []:
        declared_servers.add(s.get("id"))
    for i, a in enumerate(agents):
        aid = a.get("id")
        ap = _pointer("agents", i)
        if aid in seen_agents:
            errors.append(
                FieldError(field=_pointer(ap, "id"), message=f"智能体 id 重复: {aid!r}")
            )
        seen_agents.add(aid)
        role = a.get("role", "specialist")
        if role not in AGENT_ROLES:
            errors.append(
                FieldError(
                    field=_pointer(ap, "role"),
                    message=f"role 必须是 {list(AGENT_ROLES)} 之一，实际 {role!r}",
                )
            )
        if role != "supervisor" and (a.get("can_dispatch") or []):
            errors.append(
                FieldError(
                    field=_pointer(ap, "can_dispatch"),
                    message="只有 supervisor 可以声明 can_dispatch（委派深度上限 1）",
                )
            )
        for j, target in enumerate(a.get("can_dispatch") or []):
            if target == aid:
                errors.append(
                    FieldError(
                        field=_pointer(_pointer(ap, "can_dispatch"), j),
                        message=f"智能体 {aid!r} 不能分派给自己",
                    )
                )
            elif target not in agent_ids:
                errors.append(
                    FieldError(
                        field=_pointer(_pointer(ap, "can_dispatch"), j),
                        message=(
                            f"分派目标 {target!r} 不存在（已声明: {sorted(x for x in agent_ids if x)}）"
                        ),
                    )
                )
        for j, sid in enumerate(a.get("tools") or []):
            if sid not in declared_servers:
                errors.append(
                    FieldError(
                        field=_pointer(_pointer(ap, "tools"), j),
                        message=(
                            f"工具来源 {sid!r} 未在 tools 中声明"
                            f"（可用: {sorted(x for x in declared_servers if x)}）"
                        ),
                    )
                )
    supervisors = [a for a in agents if a.get("role", "specialist") == "supervisor"]
    if agents and len(supervisors) != 1:
        errors.append(
            FieldError(
                field="agents",
                message=f"必须恰好声明一个 role=supervisor 的主管（实际 {len(supervisors)} 个）",
            )
        )

    # ---- MCP server id 唯一 + 风险档合法 ----
    servers = ((data.get("tools") or {}).get("mcp_servers")) or []
    seen_srv: set[str] = set()
    for i, s in enumerate(servers):
        sid = s.get("id")
        if sid in seen_srv:
            errors.append(
                FieldError(
                    field=_pointer("tools", f"mcp_servers[{i}].id"),
                    message=f"server id 重复: {sid!r}",
                )
            )
        seen_srv.add(sid)

    # ---- 每个 server 的工具声明：名称唯一 / 权限码非空 / approval 合法 ----
    for i, s in enumerate(servers):
        seen_tools: set[str] = set()
        for j, t in enumerate(s.get("tools") or []):
            tp = _pointer(_pointer("tools", f"mcp_servers[{i}].tools"), j)
            tname = t.get("name")
            if not tname:
                errors.append(FieldError(field=_pointer(tp, "name"), message="工具名不能为空"))
            elif tname in seen_tools:
                errors.append(
                    FieldError(field=_pointer(tp, "name"), message=f"工具名重复: {tname!r}")
                )
            seen_tools.add(tname)
            if not str(t.get("permission") or "").strip():
                errors.append(
                    FieldError(
                        field=_pointer(tp, "permission"),
                        message="必须声明 permission（RBAC 权限码，如 equipment:read）",
                    )
                )
            approval = str(t.get("approval") or "").strip()
            if approval and approval not in ("auto", "required"):
                errors.append(
                    FieldError(
                        field=_pointer(tp, "approval"),
                        message=f"approval 必须是 auto / required，实际 {approval!r}",
                    )
                )

    # ---- `${VAR}` 必须能在环境里找到 ----
    for i, s in enumerate(servers):
        env = ((s.get("stdio") or {}).get("env")) or {}
        for key, value in env.items():
            m = _ENV_PATTERN.fullmatch(value)
            if m and not os.environ.get(m.group(1)):
                errors.append(
                    FieldError(
                        field=_pointer("tools", f"mcp_servers[{i}].stdio.env.{key}"),
                        message=(
                            f"环境变量 {m.group(1)!r} 未设置 —— "
                            "机器相关值与密钥只从环境变量取（不在清单里写明文）"
                        ),
                    )
                )

    # ---- 知识目录必须存在 ----
    docs = (data.get("knowledge") or {}).get("docs")
    if docs:
        # 目录存在性在 resolve 阶段查（需要包根路径），这里只查"不能是绝对路径"
        if Path(docs).is_absolute():
            errors.append(
                FieldError(
                    field="knowledge.docs",
                    message="必须是相对包根的路径（绝对路径会让包无法被搬走）",
                )
            )

    # ---- 本体契约路径必须是包根内相对路径 ----
    ontology = data.get("ontology") or {}
    contract_rel = str(ontology.get("contract") or "").strip()
    if contract_rel:
        rel_path = Path(contract_rel.replace("\\", "/"))
        if rel_path.is_absolute() or ".." in rel_path.parts:
            errors.append(
                FieldError(
                    field="ontology.contract",
                    message="契约路径必须是包根内相对路径（不允许绝对路径或 ..）",
                )
            )

    return errors


def _resolve_env(value: str, errors: list[FieldError], field: str) -> str:
    """把 `${VAR}` 换成进程环境里的值。

    ⚠️ 解析出来的值**不进错误信息** —— 错误信息里只出现变量名，
    否则日志里会出现密钥。
    """
    if not _ENV_PATTERN.fullmatch(value):
        return value
    name = _ENV_PATTERN.fullmatch(value).group(1)  # type: ignore[union-attr]
    resolved = os.environ.get(name)
    if resolved is None:
        errors.append(
            FieldError(field=field, message=f"环境变量 {name!r} 未设置")
        )
        return ""
    return resolved


def _build_pack(data: dict[str, Any], root: Path) -> tuple[Pack | None, list[FieldError]]:
    """把已通过 schema 校验的清单转成 Pack 对象。

    ⚠️ 这里**只做转换**，语义校验已在 `_semantic_errors` 里做完。
    转换期的错误（例如某个字段类型不对）归入 errors —— 但正常情况下
    schema 已经拦住了它们，所以这里的错误基本不该出现。
    """
    errors: list[FieldError] = []

    safety_raw = data.get("safety") or {}
    notices: list[Notice] = []
    for n in safety_raw.get("notices") or []:
        notices.append(
            Notice(
                id=n.get("id", ""),
                text=n.get("text", ""),
                always=bool(n.get("always", True)),
                keywords=tuple(n.get("keywords") or ()),
                when=n.get("when", ""),
            )
        )

    redaction_raw = safety_raw.get("redaction") or {}
    rules: list[RedactionRule] = []
    for r in redaction_raw.get("rules") or []:
        rules.append(
            RedactionRule(
                name=r.get("name", ""),
                pattern=r.get("pattern", ""),
                mask=r.get("mask", "***"),
            )
        )
    redaction = RedactionSpec(
        rules=tuple(rules),
        must_mask=tuple(redaction_raw.get("must_mask") or ()),
        notice_id=redaction_raw.get("notice_id", ""),
    )

    transfer_raw = safety_raw.get("transfer") or {}
    groups: list[TransferGroup] = []
    for g in transfer_raw.get("groups") or []:
        groups.append(
            TransferGroup(id=g.get("id", ""), name=g.get("name", ""), when=g.get("when", ""))
        )
    transfer = TransferSpec(
        keywords=tuple(transfer_raw.get("keywords") or ()),
        unresolved_keywords=tuple(transfer_raw.get("unresolved_keywords") or ()),
        hotline=transfer_raw.get("hotline", ""),
        hours=transfer_raw.get("hours", ""),
        groups=tuple(groups),
        handoff_text=transfer_raw.get("handoff_text", ""),
    )

    confidential_raw = safety_raw.get("confidential") or {}
    safety = SafetySpec(
        notices=tuple(notices),
        redaction=redaction,
        transfer=transfer,
        confidential=tuple(confidential_raw.get("keywords") or ()),
        confidential_notice=confidential_raw.get("notice", ""),
    )

    knowledge_raw = data.get("knowledge") or {}
    graph_raw = knowledge_raw.get("graph") or {}
    knowledge = KnowledgeSpec(
        docs=knowledge_raw.get("docs", ""),
        graph_schema=graph_raw.get("schema", ""),
        graph_seed=graph_raw.get("seed", ""),
        mechanism=knowledge_raw.get("mechanism", ""),
    )

    agents: list[AgentSpec] = []
    for a in data.get("agents") or []:
        agents.append(
            AgentSpec(
                id=a.get("id", ""),
                name=a.get("name", ""),
                role=a.get("role", "specialist"),
                title=a.get("title", ""),
                description=a.get("description", ""),
                persona=a.get("persona", ""),
                duties=tuple(a.get("duties") or ()),
                instructions=a.get("instructions", ""),
                tools=tuple(a.get("tools") or ()),
                can_dispatch=tuple(a.get("can_dispatch") or ()),
                max_tool_steps=int(a.get("max_tool_steps") or 0),
            )
        )

    servers: list[McpServerDecl] = []
    tools_raw = data.get("tools") or {}
    for i, s in enumerate(tools_raw.get("mcp_servers") or []):
        stdio = s.get("stdio") or {}
        http = s.get("http") or {}
        env = {}
        for key, value in (stdio.get("env") or {}).items():
            env[key] = _resolve_env(
                value, errors, _pointer("tools", f"mcp_servers[{i}].stdio.env.{key}")
            )
        servers.append(
            McpServerDecl(
                id=s.get("id", ""),
                name=s.get("name", ""),
                description=s.get("description", ""),
                risk=s.get("risk", "READ"),
                command=stdio.get("command", ""),
                args=tuple(stdio.get("args") or ()),
                env=env,
                url=http.get("url", ""),
                tools=tuple(
                    ToolDecl(
                        name=t.get("name", ""),
                        description=t.get("description", ""),
                        input_schema=dict(t.get("input_schema") or {}),
                        output_schema=dict(t.get("output_schema") or {}),
                        permission=str(t.get("permission") or "").strip(),
                        action=str(t.get("action") or "").strip(),
                        approval=str(t.get("approval") or "").strip(),
                    )
                    for t in (s.get("tools") or [])
                ),
            )
        )

    welcome = data.get("welcome") or {}
    eval_raw = data.get("eval") or {}
    ontology_raw = data.get("ontology") or {}
    ontology = OntologySpec(
        contract=str(ontology_raw.get("contract") or "").strip(),
    )

    pack = Pack(
        id=data.get("id", ""),
        name=data.get("name", ""),
        description=data.get("description", ""),
        persona=data.get("persona", ""),
        welcome_title=welcome.get("title", ""),
        welcome_description=welcome.get("description", ""),
        suggested_questions=tuple(welcome.get("suggested_questions") or ()),
        knowledge=knowledge,
        safety=safety,
        ontology=ontology,
        agents=tuple(agents),
        builtin_tools=tuple(tools_raw.get("builtin") or ()),
        mcp_servers=tuple(servers),
        eval_golden_set=eval_raw.get("golden_set", ""),
        root=str(root),
    )
    return pack, errors


# ============================================================
# 公开入口
# ============================================================


def _resolve_root(path: str | Path) -> Path:
    """把包路径解析成绝对路径。

    ⚠️ 相对路径的解析顺序：**仓库根 → 后端根**。
    仓库根放正式包（`packs/it_support`），后端根放测试夹具
    （`tests/fixtures/packs/invalid_pack`）。
    两个根都试，是为了让「正式包」与「夹具包」用**同一个入口** ——
    夹具走的是同一条解析路径，才测得到真的解析逻辑。
    """
    p = Path(path)
    if p.is_absolute():
        return p.resolve()
    for base in (REPO_ROOT, BACKEND_ROOT):
        candidate = (base / p).resolve()
        if candidate.exists():
            return candidate
    # 都不存在 ⇒ 返回仓库根下的那个，让后续报"清单不存在"（错误信息里带完整路径）
    return (REPO_ROOT / p).resolve()


def load_pack(path: str | Path) -> Pack | PackErrors:
    """加载并校验一个领域包。

    参数:
        path: 包目录（相对仓库根 / 后端根，或绝对路径）。目录里必须有 `pack.yaml`。

    返回:
        `Pack`（合法）或 `PackErrors`（不合法）。

    ⚠️ **不抛异常**：不合法时返回 `PackErrors`（一次报全部字段级原因）。
    调用方用 `assert_valid_pack()` 把它变成致命错误。
    """
    root = _resolve_root(path)
    manifest = root / "pack.yaml"
    try:
        data = _load_yaml(manifest)
    except PackLoadError as e:
        return PackErrors(
            field_errors=(FieldError(field="pack.yaml", message=str(e)),),
            pack_id=root.name,
        )

    # ⭐ 2026-12-16 评审修复: 顶层不是映射 (yaml 解出 list/str/None) 时下面全部
    #   `data.get(...)` 都会 AttributeError ⇒ 先按契约返回 PackErrors (不抛)。
    if not isinstance(data, dict):
        return PackErrors(
            field_errors=(
                FieldError(field="pack.yaml", message="清单顶层必须是映射 (key: value)"),
            ),
            pack_id=root.name,
        )

    errors: list[FieldError] = []
    errors.extend(_schema_errors(data, _load_schema()))
    if not errors:
        # ⭐ 2026-12-16 评审修复: schema 不过时**不跑**语义校验 ——
        #   _semantic_errors 假设字段类型正确, 容器类型不对 (如 safety: "oops")
        #   会抛 AttributeError, 违反 load_pack「不抛异常, 返回 PackErrors」的契约。
        errors.extend(_semantic_errors(data))

    # 包 id 与目录名一致 —— 否则存储命名空间会与包目录对不上
    pack_id = data.get("id")
    if isinstance(pack_id, str) and pack_id and pack_id != root.name:
        errors.append(
            FieldError(
                field="id",
                message=(
                    f"包 id {pack_id!r} 与目录名 {root.name!r} 不一致 —— "
                    "存储命名空间由 id 决定，两处不一致会让人以为切了包其实没切"
                ),
            )
        )

    if errors:
        return PackErrors(field_errors=tuple(errors), pack_id=pack_id or root.name)

    pack, build_errors = _build_pack(data, root)
    if build_errors:
        return PackErrors(field_errors=tuple(build_errors), pack_id=pack_id or root.name)
    if pack is None:  # pragma: no cover - _build_pack 只会返回 None+errors
        return PackErrors(
            field_errors=(FieldError(field="<root>", message="包转换失败"),),
            pack_id=pack_id or root.name,
        )
    return pack


def assert_valid_pack(pack: Pack | PackErrors) -> Pack:
    """把 `PackErrors` 变成致命错误。

    ⚠️ 用法：`pack = assert_valid_pack(load_pack(...))`。
    领域画像类配置**不参与静默降级**（ADR-0006 决定 2）——
    启动期拿到的 `PackErrors` 必须让进程起不来，而不是退回默认包。
    """
    if isinstance(pack, PackErrors):
        raise PackLoadError(str(pack))
    return pack


def available_packs() -> tuple[str, ...]:
    """仓库里已安装的包 id（供报错信息与文档使用）。

    ⚠️ 只列 `packs/` 下的**一级目录**，且要求里面有 `pack.yaml`。
    """
    packs_dir = REPO_ROOT / "packs"
    if not packs_dir.is_dir():
        return ()
    return tuple(
        sorted(
            p.name
            for p in packs_dir.iterdir()
            if p.is_dir() and (p / "pack.yaml").exists()
        )
    )
