"""kg/builder.py 单元测试 — Neo4j builder mock driver."""
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _make_builder():
    from app.knowledge.kg import builder
    b = builder.KnowledgeGraphBuilder.__new__(builder.KnowledgeGraphBuilder)
    b.driver = MagicMock()
    sess = MagicMock()
    b.driver.session.return_value.__enter__.return_value = sess
    return b, sess


def test_init_creates_driver():
    from app.knowledge.kg import builder
    with patch.object(builder, "GraphDatabase") as gd:
        gd.driver.return_value = MagicMock()
        b = builder.KnowledgeGraphBuilder()
    assert b.driver is gd.driver.return_value


def test_close():
    b, _ = _make_builder()
    b.close()
    b.driver.close.assert_called_once()


def test_create_schema_runs_constraints():
    b, sess = _make_builder()
    b.create_schema()
    # 多个 ALL_NODE_LABELS → 至少 1 个 run
    assert sess.run.call_count >= 1


def test_clear_all():
    b, sess = _make_builder()
    b.clear_all()
    sess.run.assert_called_once()


def test_import_products():
    b, sess = _make_builder()
    b.import_products([{"name": "P1", "category": "Cat", "status": "active", "description": "desc"}])
    sess.run.assert_called_once()
    # 参数: name=P1
    call_args = sess.run.call_args.args
    assert call_args[1]["name"] == "P1"

def test_import_features():
    b, sess = _make_builder()
    b.import_features([{"name": "F1", "module": "M", "description": "d", "tier": "1"}])
    sess.run.assert_called_once()


def test_import_faqs():
    b, sess = _make_builder()
    b.import_faqs([{"question": "Q?", "answer": "A", "category": "C", "tags": [], "priority": 1}])
    sess.run.assert_called_once()


def test_import_error_codes():
    b, sess = _make_builder()
    b.import_error_codes([{"code": "E1", "message": "m", "severity": "high", "cause": "c", "solution": "s"}])
    sess.run.assert_called_once()


def test_import_policies():
    b, sess = _make_builder()
    b.import_policies([{"name": "P1", "category": "C", "content": "x", "effective_date": "2026-01-01", "source_url": "http://x"}])
    sess.run.assert_called_once()


def test_import_departments():
    b, sess = _make_builder()
    b.import_departments([{"name": "D1", "responsibility": "r", "contact": "c"}])
    sess.run.assert_called_once()


def test_import_restrictions():
    b, sess = _make_builder()
    b.import_restrictions([{"name": "R1", "value": 10, "unit": "u", "description": "d"}])
    sess.run.assert_called_once()


def test_import_price_plans():
    b, sess = _make_builder()
    b.import_price_plans([{"name": "PP1", "price": 99, "currency": "USD", "billing_cycle": "monthly", "user_range": "1-10"}])
    sess.run.assert_called_once()


def test_create_relations():
    b, sess = _make_builder()
    b.create_relations([
        {"from": ("Product", "P1"), "to": ("Feature", "F1"), "type": "HAS_FEATURE"},
    ])
    sess.run.assert_called_once()
    call_kwargs = sess.run.call_args.kwargs
    assert call_kwargs["from_name"] == "P1"
    assert call_kwargs["to_name"] == "F1"


def test_get_kg_builder_returns_instance():
    from app.knowledge.kg import builder
    with patch.object(builder, "GraphDatabase") as gd:
        gd.driver.return_value = MagicMock()
        b = builder.get_kg_builder()
    assert isinstance(b, builder.KnowledgeGraphBuilder)
