"""retrieval/text2cypher.py 单元测试 — generate + validate + execute."""
import os
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_generate_cypher_basic():
    from app.knowledge.retrieval.text2cypher import generate_cypher
    llm = MagicMock()
    llm.invoke.return_value.content = "MATCH (n:Product) RETURN n LIMIT 10"
    out = generate_cypher(llm, "查询所有产品", "Schema info here")
    assert "MATCH" in out
    assert "Product" in out
    # 必须调用 llm.invoke
    llm.invoke.assert_called_once()


def test_generate_cypher_strips_markdown():
    from app.knowledge.retrieval.text2cypher import generate_cypher
    llm = MagicMock()
    llm.invoke.return_value.content = "\x60\x60\x60cypher\nMATCH (n:FAQ) RETURN n\n\x60\x60\x60"
    out = generate_cypher(llm, "FAQ", "Schema")
    # 必须去掉 ```cypher 标记
    assert out.startswith("MATCH"), f"out={out!r}"
    assert "MATCH" in out


def test_generate_cypher_none_response():
    from app.knowledge.retrieval.text2cypher import generate_cypher
    llm = MagicMock()
    llm.invoke.return_value.content = "NONE"
    out = generate_cypher(llm, "随机问题", "Schema")
    assert out == "NONE"


def test_validate_valid_cypher():
    from app.knowledge.retrieval.text2cypher import validate_cypher
    ok, err = validate_cypher("MATCH (n:Product) RETURN n LIMIT 10")
    assert ok is True
    assert err == ""


def test_validate_unauthorized_label():
    from app.knowledge.retrieval.text2cypher import validate_cypher
    ok, err = validate_cypher("MATCH (n:EvilNode) RETURN n")
    assert ok is False
    assert "未授权" in err or "EvilNode" in err


def test_validate_unauthorized_relation():
    from app.knowledge.retrieval.text2cypher import validate_cypher
    ok, err = validate_cypher("MATCH (a)-[r:HACKED]->(b) RETURN a,b")
    assert ok is False


def test_validate_forbidden_create():
    from app.knowledge.retrieval.text2cypher import validate_cypher
    ok, err = validate_cypher("CREATE (n:Product {name: 'x'}) RETURN n")
    assert ok is False
    assert "CREATE" in err


def test_validate_forbidden_delete():
    from app.knowledge.retrieval.text2cypher import validate_cypher
    ok, err = validate_cypher("MATCH (n:Product) DELETE n")
    assert ok is False
    assert "DELETE" in err


def test_validate_must_start_with_match():
    from app.knowledge.retrieval.text2cypher import validate_cypher
    ok, err = validate_cypher("RETURN 1")
    assert ok is False
    assert "MATCH" in err


def test_validate_must_have_return():
    from app.knowledge.retrieval.text2cypher import validate_cypher
    ok, err = validate_cypher("MATCH (n:Product)")
    assert ok is False
    assert "RETURN" in err


def test_validate_too_long():
    from app.knowledge.retrieval.text2cypher import validate_cypher
    long_cypher = "MATCH (n:Product) " + "x" * 1100 + " RETURN n"
    ok, err = validate_cypher(long_cypher)
    assert ok is False
    assert "过长" in err or "1000" in err


def test_validate_known_funcs_allowed():
    from app.knowledge.retrieval.text2cypher import validate_cypher
    ok, err = validate_cypher("MATCH (n:Product) RETURN toLower(n.name), count(n) LIMIT 10")
    assert ok is True, err


def test_execute_readonly_cypher_success():
    from app.knowledge.retrieval.text2cypher import execute_readonly_cypher
    driver = MagicMock()
    record = MagicMock()
    # record 必须可 dict() 化
    record.__iter__ = lambda self: iter([("n", {"id": 1, "name": "A"})])
    sess = MagicMock()
    sess.run.return_value = [record]
    driver.session.return_value = sess
    # `with driver.session() as session:` 要求 __enter__ 返回 sess
    sess.__enter__ = lambda *args: sess
    sess.__exit__ = lambda *args: False
    out = execute_readonly_cypher(driver, "MATCH (n:Product) RETURN n LIMIT 10")
    assert isinstance(out, list)
    assert len(out) == 1


def test_execute_readonly_cypher_invalid_raises():
    from app.knowledge.retrieval.text2cypher import execute_readonly_cypher
    driver = MagicMock()
    with pytest.raises(ValueError) as exc:
        execute_readonly_cypher(driver, "RETURN 1")
    assert "安全校验" in str(exc.value)
    # 失败时不应调用 driver
    driver.session.assert_not_called()


def test_execute_readonly_cypher_with_params():
    from app.knowledge.retrieval.text2cypher import execute_readonly_cypher
    driver = MagicMock()
    sess = MagicMock()
    sess.run.return_value = []
    driver.session.return_value = sess
    # `with driver.session() as session:` 要求 __enter__ 返回 sess
    sess.__enter__ = lambda *args: sess
    sess.__exit__ = lambda *args: False
    execute_readonly_cypher(driver, "MATCH (n:Product {id: $pid}) RETURN n LIMIT 10", {"pid": 5})
    # 校验 params 传到 session.run
    sess.run.assert_called_once()
    args_tuple, kwargs = sess.run.call_args
    params_arg = args_tuple[1] if len(args_tuple) > 1 else kwargs.get("params", {})
    assert params_arg.get("pid") == 5
