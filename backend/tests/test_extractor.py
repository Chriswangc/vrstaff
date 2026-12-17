"""ingestion/extractor.py 单元测试 — _validate + extract_from_chunks (LLM mock)."""
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _make_response(content: str):
    r = MagicMock()
    r.content = content
    return r


def test_validate_keeps_valid_labels():
    from app.knowledge.ingestion.extractor import _validate
    result = _validate({
        "entities": [
            {"name": "支付网关", "label": "Product", "description": "x"},
            {"name": "支付回调", "label": "Feature", "description": "y"},
        ],
        "relations": [],
    })
    assert len(result["entities"]) == 2


def test_validate_drops_invalid_labels():
    from app.knowledge.ingestion.extractor import _validate
    result = _validate({
        "entities": [
            {"name": "X", "label": "Product"},
            {"name": "Y", "label": "InvalidLabel"},
            {"name": "Z", "label": "Feature"},
        ],
        "relations": [],
    })
    labels = [e["label"] for e in result["entities"]]
    assert "InvalidLabel" not in labels
    assert len(result["entities"]) == 2


def test_validate_demotes_invalid_relation_types():
    from app.knowledge.ingestion.extractor import _validate
    from app.knowledge.kg.schema import RelationType
    result = _validate({
        "entities": [],
        "relations": [
            {"from": "A", "to": "B", "type": "INVALID_TYPE"},
        ],
    })
    assert result["relations"][0]["type"] == RelationType.RELATES_TO


def test_validate_keeps_valid_relation_types():
    from app.knowledge.ingestion.extractor import _validate
    result = _validate({
        "entities": [],
        "relations": [
            {"from": "A", "to": "B", "type": "HAS_FEATURE"},
        ],
    })
    assert result["relations"][0]["type"] == "HAS_FEATURE"


def test_validate_skips_non_dict_entities():
    from app.knowledge.ingestion.extractor import _validate
    result = _validate({
        "entities": [
            "not a dict",
            {"name": "X", "label": "Product"},
        ],
        "relations": [],
    })
    assert len(result["entities"]) == 1


def test_extract_from_chunk_parses_json():
    from app.knowledge.ingestion import extractor
    llm = MagicMock()
    llm.invoke.return_value = _make_response(
        '{"entities": [{"name": "网关", "label": "Product", "description": "d"}], "relations": []}'
    )
    with patch.object(extractor, "get_llm", return_value=llm):
        out = extractor.extract_from_chunk("text")
    assert len(out["entities"]) == 1
    assert out["entities"][0]["name"] == "网关"


def test_extract_from_chunk_strips_markdown_fence():
    from app.knowledge.ingestion import extractor
    llm = MagicMock()
    llm.invoke.return_value = _make_response(
        '```json\n{"entities": [{"name": "X", "label": "Product", "description": "d"}], "relations": []}\n```'
    )
    with patch.object(extractor, "get_llm", return_value=llm):
        out = extractor.extract_from_chunk("text")
    assert len(out["entities"]) == 1


def test_extract_from_chunk_returns_empty_on_invalid_json():
    from app.knowledge.ingestion import extractor
    llm = MagicMock()
    llm.invoke.return_value = _make_response("not json at all")
    with patch.object(extractor, "get_llm", return_value=llm):
        out = extractor.extract_from_chunk("text")
    assert out == {"entities": [], "relations": []}


def test_extract_from_chunk_returns_empty_on_llm_exception():
    from app.knowledge.ingestion import extractor
    llm = MagicMock()
    llm.invoke.side_effect = Exception("API down")
    with patch.object(extractor, "get_llm", return_value=llm):
        out = extractor.extract_from_chunk("text")
    assert out == {"entities": [], "relations": []}


def test_extract_from_chunk_returns_empty_on_non_dict():
    from app.knowledge.ingestion import extractor
    llm = MagicMock()
    llm.invoke.return_value = _make_response('[1, 2, 3]')  # 不是 dict
    with patch.object(extractor, "get_llm", return_value=llm):
        out = extractor.extract_from_chunk("text")
    assert out == {"entities": [], "relations": []}


def test_extract_from_chunks_deduplicates_entities():
    from app.knowledge.ingestion import extractor
    llm = MagicMock()
    llm.invoke.return_value = _make_response(
        '{"entities": [{"name": "X", "label": "Product", "description": "d"}], "relations": []}'
    )
    with patch.object(extractor, "get_llm", return_value=llm):
        out = extractor.extract_from_chunks(["chunk1", "chunk2", "chunk1"])
    assert len(out["entities"]) == 1


def test_extract_from_chunks_skips_invalid_label():
    from app.knowledge.ingestion import extractor
    llm = MagicMock()
    llm.invoke.return_value = _make_response(
        '{"entities": [{"name": "X", "label": "BAD"}, {"name": "Y", "label": "Feature"}], "relations": []}'
    )
    with patch.object(extractor, "get_llm", return_value=llm):
        out = extractor.extract_from_chunks(["chunk"])
    assert len(out["entities"]) == 1
    assert out["entities"][0]["name"] == "Y"


def test_extract_from_chunks_skips_relation_missing_fields():
    from app.knowledge.ingestion import extractor
    llm = MagicMock()
    llm.invoke.return_value = _make_response(
        '{"entities": [], "relations": [{"from": "", "to": "B"}, {"from": "A", "to": "", "type": "HAS_FEATURE"}, {"from": "A", "to": "B", "type": "HAS_FEATURE"}]}'
    )
    with patch.object(extractor, "get_llm", return_value=llm):
        out = extractor.extract_from_chunks(["chunk"])
    assert len(out["relations"]) == 1


def test_extract_from_chunks_demotes_unknown_relation():
    from app.knowledge.ingestion import extractor
    from app.knowledge.kg.schema import RelationType
    llm = MagicMock()
    llm.invoke.return_value = _make_response(
        '{"entities": [], "relations": [{"from": "A", "to": "B", "type": "WEIRD"}]}'
    )
    with patch.object(extractor, "get_llm", return_value=llm):
        out = extractor.extract_from_chunks(["chunk"])
    assert out["relations"][0]["type"] == RelationType.RELATES_TO


def test_extract_from_chunks_calls_progress_cb():
    from app.knowledge.ingestion import extractor
    llm = MagicMock()
    llm.invoke.return_value = _make_response('{"entities": [], "relations": []}')
    calls = []
    def cb(done, total):
        calls.append((done, total))
    with patch.object(extractor, "get_llm", return_value=llm):
        extractor.extract_from_chunks(["c1", "c2"], progress_cb=cb)
    assert len(calls) == 2
    assert calls[0] == (1, 2)
    assert calls[1] == (2, 2)


def test_extract_from_chunks_progress_cb_exception_swallowed():
    from app.knowledge.ingestion import extractor
    llm = MagicMock()
    llm.invoke.return_value = _make_response('{"entities": [], "relations": []}')
    def bad_cb(done, total):
        raise RuntimeError("boom")
    with patch.object(extractor, "get_llm", return_value=llm):
        # 不抛
        out = extractor.extract_from_chunks(["c1"], progress_cb=bad_cb)
    assert out == {"entities": [], "relations": []}


def test_extract_from_chunks_respects_max_chunks():
    from app.knowledge.ingestion import extractor
    llm = MagicMock()
    llm.invoke.return_value = _make_response('{"entities": [], "relations": []}')
    with patch.object(extractor, "get_llm", return_value=llm):
        extractor.extract_from_chunks(["c1", "c2", "c3", "c4", "c5"], max_chunks=2)
    assert llm.invoke.call_count == 2


def test_extract_from_chunks_empty_chunks():
    from app.knowledge.ingestion import extractor
    out = extractor.extract_from_chunks([])
    assert out == {"entities": [], "relations": []}
