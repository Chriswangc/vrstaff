"""
============================================================
模块名: evidence_injection.py
作用: 检索证据态(healthy / none / unreliable)的**测试注入点** —— 唯一真相源
级别: L1 测试基础设施(生产不启用; 不设环境变量时行为与注入前逐字一致)
对应约定: AGENTS.md 关键约定 #14 / #14.1.1(检索证据三态)

------------------------------------------------------------
为什么要有这个模块(2026-11-23 · 浏览器级反证用例的前置)
------------------------------------------------------------
证据三态(app/agents/retrieval_truth.py)是产品行为的分水岭:

    healthy    命中且相关性被校验过 → 直答
    none       没有证据             → 取证 / 追问
    unreliable 有命中但没被校验过   → 取证 + 说真话说明

浏览器级要验一条**反证**:「检索健康 ⇒ 回答里不出现『语义检索不可用』」。
但真实环境的证据态由运行环境决定(本机读不出 bge-m3 权重 ⇒ 向量路必然失败
⇒ 恒为半残态),这条反证在真实环境里永远跑不出来,只能靠注入点把证据态钉死。

------------------------------------------------------------
为什么落在「检索结果」这一层, 而不是判定函数那一层
------------------------------------------------------------
1. 判定函数(app/agents/retrieval_truth.py)是**纯函数**。往里塞 env/header
   依赖会让它不再纯 —— 而它有 6 个调用点, 一旦不纯, 判定就有两份真相。
2. 检索结果这一层是所有下游共用的**唯一事实**: failed_paths / is_high_risk /
   merged 三件套同时决定了三态、说明文案、追问分支。改这一处, 下游一行都不用动。
3. 注入是「改写检索事实」, 不是「假装检索成功」:
   · healthy 档只把「语义路故障」这个标记摘掉, **不伪造命中**
     (完全没命中时仍然是 none —— 空检索不是健康检索);
   · unreliable 档只保留弱路(BM25)命中; 弱路一条都没有 ⇒ **不生效**并告警
     (没有弱证据就没有「弱证据」这回事, 硬造出来就是拿假状态骗测试);
   · none 档把命中清空, failed_paths 保持真值(不伪造故障)。

------------------------------------------------------------
安全边界(为什么生产不受影响)
------------------------------------------------------------
· 注入默认关闭: 环境变量没设 ⇒ 一行注入代码都不走, 检索结果原样返回。
· 请求级通道必须由环境变量**显式打开**(E2E_RETRIEVAL_EVIDENCE=request),
  否则任何客户端都能用请求头把「半残」洗成「健康」、把说真话的说明抹掉。
  ⇒ 生产(不设该变量)连请求头都不读。
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.agents.retrieval_truth import WEAK_PATHS

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 逐字契约(QA / 前端 / 运维按这三个常量写用例, 别在别处再抄一份)
# ---------------------------------------------------------------------------

#: 进程级环境变量名(逐字)。取值见 VALID_STATES / MODE_REQUEST。
ENV_VAR = "E2E_RETRIEVAL_EVIDENCE"

#: 请求级 HTTP 头名(逐字)。**只有** ENV_VAR=request 时才被读。
HEADER_NAME = "X-E2E-Retrieval-Evidence"

#: 三个证据档位(逐字, 大小写不敏感)。
STATE_HEALTHY = "healthy"
STATE_NONE = "none"
STATE_UNRELIABLE = "unreliable"
VALID_STATES = (STATE_HEALTHY, STATE_NONE, STATE_UNRELIABLE)

#: ENV_VAR 取这个值 = 打开「请求级通道」(进程级不强制任何档位)。
MODE_REQUEST = "request"

#: state 里的键名(逐字)。请求级档位随 state 走 ⇒ HITL 二次回复保持同一档。
STATE_KEY = "e2e_retrieval_evidence"

#: 日志前缀字面量(QA 按它 grep 后端日志)。
LOG_PREFIX = "[E2E-EVIDENCE]"

#: 语义向量路的召回路径名(判定「语义路是否故障」用它, 别处不许再抄一份)。
SEMANTIC_PATH = "vector"


@dataclass(frozen=True)
class EvidenceOverride:
    """一次生效的注入: 档位 + 生效范围 + 来源。"""

    state: str  # healthy / none / unreliable
    scope: str  # process / request
    source: str  # env / header


def _norm(value: Any) -> str:
    """归一化: 去空白 + 转小写。None / 非字符串 → 空串。"""
    if value is None:
        return ""
    return str(value).strip().lower()


def process_mode() -> str:
    """进程级模式: 一个档位 / MODE_REQUEST / 空串(未开启)。

    ⚠️ 非法取值 = 关闭注入 + 一条 WARN(而不是静默猜一个档位)。
    """
    raw = _norm(os.environ.get(ENV_VAR))
    if raw in VALID_STATES or raw == MODE_REQUEST:
        return raw
    if raw:
        logger.warning(
            "%s 环境变量取值非法, 已忽略(注入关闭): %s=%r 合法值=%s|%s",
            LOG_PREFIX,
            ENV_VAR,
            raw,
            "/".join(VALID_STATES),
            MODE_REQUEST,
        )
    return ""


def request_state(state: Any) -> str:
    """从 state 里取请求级档位。

    state 的这个键由 chat 入口从请求头写入(app/api/chat.py),
    这样档位随 state 走完这一轮(含 HITL 二次回复), 不依赖 contextvar ——
    LangGraph 的同步节点可能跑在线程池里, contextvar 不一定跟得过去。
    """
    if not isinstance(state, Mapping):
        return ""
    return _norm(state.get(STATE_KEY))


def resolve_evidence_override(state: Any = None) -> EvidenceOverride | None:
    """解析本轮生效的注入档位; None = 不注入(走真实判定)。

    优先级:
      1. ENV_VAR=request ⇒ 请求级通道开: 看 state 里的档位(来自请求头);
         没有档位 ⇒ 本轮不注入(走真实判定), **不回落到进程级**。
      2. ENV_VAR ∈ 三档 ⇒ 进程级强制该档(请求头被忽略)。
      3. 其余(未设 / 空 / 非法)⇒ 注入关闭, 请求头也不读。
    """
    mode = process_mode()
    if mode == MODE_REQUEST:
        req = request_state(state)
        if req in VALID_STATES:
            return EvidenceOverride(state=req, scope="request", source="header")
        if req:
            logger.warning(
                "%s 请求级档位非法, 已忽略(本轮走真实判定): %s=%r",
                LOG_PREFIX,
                STATE_KEY,
                req,
            )
        return None
    if mode in VALID_STATES:
        return EvidenceOverride(state=mode, scope="process", source="env")
    return None


def apply_evidence_override(
    retrieval: Any,
    override: EvidenceOverride | None,
    *,
    port: str = "",
) -> Any:
    """把注入档位落到检索结果上, 返回**改写后**的检索结果。

    参数:
        retrieval: grounded_retrieve / hybrid_retrieve 的原始返回
        override: 生效的注入; None = 不注入
        port: 检索口名字(grounded / hybrid), 只进日志

    ⚠️ 不注入时**原样返回原对象**(不拷贝、不改字段)—— 默认路径零开销、零副作用。
    """
    if override is None or override.state not in VALID_STATES:
        return retrieval
    if not isinstance(retrieval, Mapping):
        return retrieval

    state = override.state
    out = dict(retrieval)
    failed = [str(p) for p in (retrieval.get("failed_paths") or []) if p]
    merged = [i for i in (retrieval.get("merged") or []) if isinstance(i, Mapping)]

    if state == STATE_HEALTHY:
        # 语义路视为没故障。**不伪造命中**: has_results / is_high_risk /
        # merged / context_text 一律保持真值 —— 没命中仍然是 none。
        out["failed_paths"] = [p for p in failed if p != SEMANTIC_PATH]

    elif state == STATE_UNRELIABLE:
        weak = [i for i in merged if str(i.get("source") or "") in WEAK_PATHS]
        if not weak:
            # 没有弱路命中 = 没有「弱证据」这回事。硬造一条就是拿假状态骗测试。
            logger.warning(
                "%s 档位 %s 不可达(本次检索没有弱路命中), 本次注入不生效",
                LOG_PREFIX,
                state,
            )
            return retrieval
        out["failed_paths"] = [SEMANTIC_PATH] + [p for p in failed if p != SEMANTIC_PATH]
        out["merged"] = weak
        out["has_results"] = True
        out["is_high_risk"] = False
        # 上下文必须跟 merged 同源: 引用编号 [n] ↔ merged 下标的契约不能断。
        out["context_text"] = _rebuild_context(weak)

    elif state == STATE_NONE:
        # 检索没给出任何证据。failed_paths 保持真值(不伪造故障)。
        out["merged"] = []
        out["context_text"] = ""
        out["has_results"] = False
        out["is_high_risk"] = True
        out["vector_results"] = []
        out["bm25_results"] = []

    logger.info(
        "%s state=%s scope=%s source=%s port=%s has_results=%s failed_paths=%s",
        LOG_PREFIX,
        state,
        override.scope,
        override.source,
        port or "-",
        out.get("has_results"),
        out.get("failed_paths"),
    )
    return out


def _rebuild_context(items: list[Mapping[str, Any]]) -> str:
    """按过滤后的命中重建上下文字符串(与检索层同一套拼装逻辑)。

    ⚠️ 用检索层自己的 build_context_text, 不自己拼一遍 ——
       编号 [n] 的规则在那边, 这里重写一遍就是第二真相源。
    """
    from app.retrieval.context_index import build_context_text

    try:
        return build_context_text([dict(i) for i in items])
    except Exception as exc:  # pragma: no cover - 拼装失败不该把检索打挂
        logger.warning("%s 上下文重建失败, 退回原上下文: %s", LOG_PREFIX, type(exc).__name__)
        return ""
