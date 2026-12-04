"""
================================================================
守卫: 高风险早退分支必须回传检索结果
(SPEC orchestration-review-fix-spec S3 · B1)
================================================================

历史缺陷: business/claim 的高风险早退分支只回传 agent_outputs, 不回传
retrieval_results —— safety 的 context_text 与 citations 侧车都从后者取,
于是这两条路径上引用侧车**恒空**; knowledge 是三处里唯一回传的, 口径分裂。

为什么必须回传: 检索**已经执行过了**(高风险判定本身就是检索的产物),
回传的是事实不是新开销。安全层拿不到它 = "有证据但一条都没引"的回环
升级判据永远失明, 溯源面板在这条路径上撒谎。

能红证明: 删掉 business.py / claim.py 高风险分支的 "retrieval_results" 行
→ 本文件红 (登记于 scripts/dev/verify_e2e_catches_regressions.py)。
================================================================
"""

import os
import sys

import pytest
from langchain_core.messages import HumanMessage

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

_HIGH_RISK_RETRIEVAL = {
    "merged": [], "context_text": "", "has_results": False,
    "is_high_risk": True, "vector_results": [], "bm25_results": [],
    "graph_results": [], "weknora_results": [], "reranked": False,
    "failed_paths": [],
}


def _high_risk_state():
    return {"messages": [HumanMessage(content="无关问题")], "entities": []}


@pytest.mark.parametrize(
    ("module_name", "agent_cls_name"),
    [
        ("business", "BusinessAgent"),
        ("claim", "ClaimAgent"),
    ],
    ids=["business", "claim"],
)
def test_highrisk_early_exit_returns_retrieval(module_name, agent_cls_name):
    """高风险早退分支的返回 state 必须含非空 retrieval_results(对齐 knowledge)。"""
    import importlib

    mod = importlib.import_module(f"app.agents.{module_name}")
    agent = getattr(mod, agent_cls_name)()

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(mod, "grounded_retrieve", lambda *a, **kw: dict(_HIGH_RISK_RETRIEVAL))
        out = agent(_high_risk_state())

    retrieval = out.get("retrieval_results")
    assert retrieval, (
        f"{agent_cls_name} 高风险早退分支没回传 retrieval_results —— "
        f"citations 侧车在该路径恒空(SPEC S3 · B1 回潮)"
    )
    assert retrieval.get("is_high_risk") is True
    # 早退分支不产答案, 但产出者记录照旧要有(不影响既有 attribution 守卫)
    assert out.get("agent_outputs"), "早退分支仍要产出兜底答案"


def test_knowledge_still_returns_retrieval_highrisk():
    """knowledge 是口径基准: 它的高风险分支必须继续回传(防顺手删基准)。"""
    from app.agents import knowledge as kn_mod
    from app.agents.knowledge import KnowledgeAgent

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(kn_mod, "grounded_retrieve", lambda *a, **kw: dict(_HIGH_RISK_RETRIEVAL))
        out = KnowledgeAgent()(_high_risk_state())

    retrieval = out.get("retrieval_results")
    assert retrieval and retrieval.get("is_high_risk") is True
