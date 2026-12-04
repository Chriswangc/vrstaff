"""
================================================================
模块名: retrieval_args.py
作用: 检索调用的**参数装配**单一真相源 (业务 4 agent + 员工路径共用)
级别: L0 工业基线 (与 app/agents/answer_prompt.py 同级)
对应 SPEC: specs/auth-permissions-spec.md (权限过滤语义)
对应审计: deliverables/engineering-assurance/optimization-audit-2026-10-21.md §17 (D-6)

设计思路:
  1. ⭐ 为什么"装配"要单源, 而"调用"要**注入**?
     → 此前 5 个调用点(knowledge/business/claim/troubleshoot/employees)各自
       写一遍参数, 且**把同一段三态语义注释抄了 5 遍**:
           permitted_doc_ids=state.get("permitted_doc_ids"),
           user_id=state.get("user_id") or None,
           user_roles=state.get("user_roles") or None,
       三态语义是**安全关键**的:
           None = 不过滤(内部调用) / [] = 零权限(过滤掉全部) / [..] = 白名单
       而 `[] or None` 会把"零权限"改写成"不过滤" —— 方向与直觉相反:
       最该被拦住的零权限用户反而拿到全量语料, 且不报错、不告警。
       (这不是假想: `app/agents/employees.py` 上原样复活过一次。)
       ⇒ 参数装配只有一份; 三态注释也只有一份。

  2. ⭐ 为什么**不**让本模块自己去 import grounded_retrieve?
     → 因为现有测试把 `grounded_retrieve` 作为**各 agent 模块的属性**来替身
       (monkeypatch.setattr(kn_mod, "grounded_retrieve", fake)), 依赖的是
       "调用发生在哪个模块的全局名字空间"。
       如果本模块自己 import, 那些替身**全部失效** ⇒ 测试会打到真检索链路,
       症状是"测试变红/变慢"甚至"打真服务", 而根因离症状极远。
     → 所以: **被调函数由调用方在自己的全局里解析后传进来**
       (retrieve=grounded_retrieve), 本模块只负责**装配参数**。
       这与 D-1 的教训同款: "必须在调用时解析, 不能在 import 期捕获"。
     → 附带好处: 替身与真身的签名差异会被立刻暴露(少一个参数就 TypeError),
       而不是被"替身比生产宽容"悄悄吃掉。

  3. 为什么 top_k 由本模块统一给 5?
     → 真身签名 `grounded_retrieve(question, linked_entities, top_k=5, ...)`,
       员工路径此前**不传** top_k(吃默认值), 业务 4 agent 显式传 5 ——
       行为等价, 但形状不一致。现在统一显式传, 少一个"靠默认值"的隐式依赖。
================================================================
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

#: 检索调用的可调用形态(与 app.retrieval.graph_rag.grounded_retrieve 同形)
RetrieveFn = Callable[..., dict]


def retrieve_for_answer(
    state: Any,
    *,
    question: str,
    retrieve: RetrieveFn,
    top_k: int = 5,
) -> dict:
    """按统一形状调一次检索, 返回 grounded_retrieve 的结果字典。

    参数:
        state: AgentState(或任何含 entities/permitted_doc_ids/... 的映射)
        question: 用户问题原文 —— **由调用方决定怎么取**
                  ⚠️ 业务 4 agent 取 `state["messages"][-1].content`,
                  员工路径取"反向扫描的最后一条非空消息" —— 两者**不等价**
                  (员工那条更抗尾部空消息), 所以问题文本**不**由本模块统一,
                  否则会把其中一个路径的行为悄悄改成另一个。
        retrieve: **由调用方在自己的模块全局里解析**的检索函数
                  (如 `retrieve=grounded_retrieve`)。必须是同名模块属性,
                  测试才能用 monkeypatch 把它替掉。
        top_k: 取回条数, 与真身默认值一致(显式写出来, 不吃隐式默认)

    ⚠️⚠️ 三态语义 —— **本函数是全仓唯一**的装配点, 改这里等于改全仓:
        permitted_doc_ids:
            None  = 无权限上下文的内部调用(不过滤)
            []    = 该用户对**所有**文档都无权 ⇒ 检索层过滤掉全部文档
            [..]  = 白名单
        ⭐ `[] or None` 会把"零权限"改写成"不过滤", 方向与直觉相反:
          最该被拦住的零权限用户反而拿到全量语料, 且不报错、不告警。
          ⇒ 这里**必须**原样透传 `state.get("permitted_doc_ids")`,
            任何 `or None` 都是活跃越权漏洞。
          可执行定义见 tests/test_permissions_semantics.py。

    ⚠️ entities 必须是**列表**: state.get("entities") 在"键存在但值为 None"
      时返回 None, 直接透传会让下游 `for entity in linked_entities` 抛
      'NoneType is not iterable'。AGENTS.md §11.2; 守卫:
      tests/test_state_get_default_trap.py。
    """
    # ⚠️ 检索证据态注入点(2026-11-23 · E2E 反证用例的前置):
    #   这里是**全仓唯一的检索装配口**(5 个 agent + 员工路径都走它),
    #   所以"把证据态钉死"只需要改这一处 —— 下游的判定、直答/追问分支、
    #   说真话说明**一行都不用改**, 它们读的就是这里返回的那份结果。
    #   注入默认关闭(不设 E2E_RETRIEVAL_EVIDENCE ⇒ 原样返回, 零副作用);
    #   契约见 app/agents/evidence_injection.py。
    from app.agents.evidence_injection import (
        apply_evidence_override,
        resolve_evidence_override,
    )

    entities = state.get("entities") or []
    result = retrieve(
        question=question,
        linked_entities=entities,
        top_k=top_k,
        # ⚠️ 不能 `or None`: [] = 零权限, None = 不过滤 (见上文三态语义)
        permitted_doc_ids=state.get("permitted_doc_ids"),
        user_id=state.get("user_id") or None,
        user_roles=state.get("user_roles") or None,
    )
    override = resolve_evidence_override(state)
    if override is None:
        return result
    return apply_evidence_override(result, override, port="grounded")
