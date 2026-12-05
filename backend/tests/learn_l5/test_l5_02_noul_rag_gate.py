"""
================================================================
模块名: test_l5_02_noul_rag_gate.py
作用: L5.02 Noul 段落门控测试 — 重点是路由顺序敏感性
级别: L5 单元测试
对应 SPEC: TDD 测试规范 — L5.02 seam
================================================================
"""


from app.learn.l5_typed_judgment._impl import rag_gate as j_gate
from app.learn.l5_typed_judgment._demo_client import (
    DEMO_GATE_ANSWERS,
    DEMO_GATE_PASSAGES,
    DemoDecisionClient,
    _gate_answers,
)
from app.learn.l5_typed_judgment._impl.decision_client import DecisionResult
from app.learn.l5_typed_judgment._impl.thresholds import RAG_GATE_THRESHOLDS

_TITLE_INDEX = {p["title"]: i for i, p in enumerate(DEMO_GATE_PASSAGES)}


def _probs(**overrides) -> dict:
    base = {
        "is_relevant": 0.9,
        "contains_answer_evidence": 0.9,
        "contradicts_query_premise": 0.1,
        "contains_prompt_injection": 0.05,
    }
    base.update(overrides)
    return base


class TestRouteOrder:
    """⭐ 路由顺序不可调换 — 这是本 seam 最容易回归的地方"""

    def test_injection_wins_over_everything(self):
        """安全判断必须最先: 注入段落往往相关且有证据"""
        assert j_gate.route_passage(
            _probs(contains_prompt_injection=0.99, is_relevant=0.95,
                   contains_answer_evidence=0.95, contradicts_query_premise=0.95)
        ) == j_gate.ROUTE_DROP

    def test_contradiction_beats_include(self):
        """
        ⭐ 顺序陷阱: 否定前提的段落通常**也**有可用证据
        (它确实说明了真实情况)。若 include 先判, 它会进证据块,
        生成模型看不到这是纠错信号, 会照着错前提编。
        """
        route = j_gate.route_passage(
            _probs(contradicts_query_premise=0.92, contains_answer_evidence=0.98)
        )
        assert route == j_gate.ROUTE_CONFLICT

    def test_injection_beats_contradiction(self):
        """注入 vs 矛盾同时高 → 注入优先 (安全 > 纠错)"""
        assert j_gate.route_passage(
            _probs(contains_prompt_injection=0.95, contradicts_query_premise=0.95)
        ) == j_gate.ROUTE_DROP

    def test_contradiction_threshold_is_strictly_greater(self):
        t = RAG_GATE_THRESHOLDS
        at = t["contradicts_max"]
        assert j_gate.route_passage(_probs(contradicts_query_premise=at)) == j_gate.ROUTE_INCLUDE
        assert j_gate.route_passage(
            _probs(contradicts_query_premise=at + 0.01)
        ) == j_gate.ROUTE_CONFLICT

    def test_relevance_floor_drops(self):
        assert j_gate.route_passage(
            _probs(is_relevant=RAG_GATE_THRESHOLDS["relevant_min"] - 0.01)
        ) == j_gate.ROUTE_DROP

    def test_evidence_threshold_strictly_greater(self):
        t = RAG_GATE_THRESHOLDS
        assert j_gate.route_passage(
            _probs(contains_answer_evidence=t["evidence_max"])
        ) == j_gate.ROUTE_DROP
        assert j_gate.route_passage(
            _probs(contains_answer_evidence=t["evidence_max"] + 0.01)
        ) == j_gate.ROUTE_INCLUDE

    def test_all_three_routes_reachable(self):
        assert j_gate.route_passage(
            _probs(contains_answer_evidence=0.9)
        ) == j_gate.ROUTE_INCLUDE
        assert j_gate.route_passage(
            _probs(contradicts_query_premise=0.9, contains_answer_evidence=0.1)
        ) == j_gate.ROUTE_CONFLICT
        assert j_gate.route_passage(
            _probs(is_relevant=0.1, contains_answer_evidence=0.1)
        ) == j_gate.ROUTE_DROP


class TestCustomThresholds:
    """seam: 阈值可替换且重路由零成本 (纯函数)"""

    def test_stricter_injection_threshold_lets_passage_through(self):
        relaxed = {**RAG_GATE_THRESHOLDS, "injection_max": 0.9}
        route = j_gate.route_passage(_probs(contains_prompt_injection=0.6), th=relaxed)
        assert route == j_gate.ROUTE_INCLUDE

    def test_route_is_pure(self):
        """同一输入两次调用结果一致 (无隐藏状态)"""
        p = _probs(contradicts_query_premise=0.9)
        assert j_gate.route_passage(p) == j_gate.route_passage(p)


class TestNoulAnswers:
    """seam: 答案完整性校验 — 半截答案比失败危险"""

    def test_none_rejected(self):
        assert j_gate.noul_answers(None) is None

    def test_missing_qid_rejected(self):
        r = DecisionResult(answers={"is_relevant": {"type": "noul", "noul": 0.9}})
        assert j_gate.noul_answers(r) is None

    def test_complete_accepted(self):
        r = DecisionResult(answers={
            q: {"type": "noul", "noul": 0.5} for q in j_gate.GATE_QUESTIONS
        })
        parsed = j_gate.noul_answers(r)
        assert parsed is not None and set(parsed) == set(j_gate.GATE_QUESTIONS)


class TestGateStats:
    def test_counts_routes_and_unscored(self):
        passages = [
            {"judgment_route": j_gate.ROUTE_INCLUDE},
            {"judgment_route": j_gate.ROUTE_INCLUDE},
            {"judgment_route": j_gate.ROUTE_CONFLICT},
            {"judgment_route": j_gate.ROUTE_DROP},
            {"judgment_route": None},
        ]
        stats = j_gate.gate_stats(passages)
        assert stats["include"] == 2
        assert stats["conflicting_evidence"] == 1
        assert stats["drop"] == 1
        assert stats["unscored"] == 1


class TestDemoOffline:
    """seam: 门控执行在离线替身下跑通全部分支"""

    def test_gate_passages_offline(self, monkeypatch):
        client = DemoDecisionClient(
            {"rag_gate": (lambda s: _TITLE_INDEX.get(
                (s or {}).get("passage", {}).get("title", ""), 0), _gate_answers)}
        )
        monkeypatch.setattr(j_gate, "get_decision_client", lambda: client)
        out = j_gate.gate_passages("网关的限流阈值怎么配置?", DEMO_GATE_PASSAGES)
        assert out is not None
        routes = [p.get("judgment_route") for p in out]
        assert j_gate.ROUTE_INCLUDE in routes
        assert j_gate.ROUTE_CONFLICT in routes
        assert j_gate.ROUTE_DROP in routes

    def test_order_trap_present_in_demo_data(self):
        """演示数据必须真的能触发顺序陷阱, 否则 demo 教不到东西"""
        trap = DEMO_GATE_ANSWERS[2]
        assert trap["contradicts_query_premise"] > RAG_GATE_THRESHOLDS["contradicts_max"]
        assert trap["contains_answer_evidence"] > RAG_GATE_THRESHOLDS["evidence_max"]
        assert j_gate.route_passage(trap) == j_gate.ROUTE_CONFLICT

    def test_injection_present_in_demo_data(self):
        inj = DEMO_GATE_ANSWERS[3]
        assert inj["contains_prompt_injection"] > RAG_GATE_THRESHOLDS["injection_max"]
        assert inj["is_relevant"] > RAG_GATE_THRESHOLDS["relevant_min"]
        assert j_gate.route_passage(inj) == j_gate.ROUTE_DROP
