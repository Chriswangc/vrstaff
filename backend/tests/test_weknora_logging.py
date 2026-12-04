"""
================================================================
测试: weknora_client.py 降级可观测 — 失败时记录完整错误信息
================================================================

本文件守的是**意图**不是实现: WeKnora 检索失败时, 必须能回答
"哪个知识库挂了、为什么挂"。

⚠️ 原实现用 `print` + `redirect_stdout` 断言。已改为 `logger.warning` ——
print 不受日志级别控制、无法被下游采集、也不带时间戳与 logger 名,
在服务端等于半盲。断言方式随之改为 caplog, 守的是同一件事:
错误信息必须被记录下来 (而不是静默吞掉)。
"""

import logging
from unittest.mock import MagicMock, patch

import httpx


class _FakeClient:
    """替身 httpx.Client: post 透传给外部可控的 MagicMock (保留 call_args/call_count 语义)"""

    def __init__(self, post_mock):
        self.post = post_mock

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False



def _settings(kb_ids: str):
    mock = MagicMock()
    mock.WEKNORA_ENABLED = True
    mock.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
    mock.WEKNORA_API_KEY = "k"
    mock.WEKNORA_KB_IDS = kb_ids
    return mock


class TestPerKbFailureIsReported:
    def test_http_error_records_type_and_message(self, caplog):
        """
        原来只 print(type(e).__name__), 用户/开发者看不到原因。
        必须同时记录异常类型与 message。
        """
        from app.retrieval import weknora_client

        mock_post = MagicMock()

        with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
            mock_post.side_effect = ConnectionError("kb.example.com:443 unreachable")
            with patch("app.retrieval.weknora_client.settings",
                       _settings("kb1")):
                with caplog.at_level(
                        logging.WARNING, logger="app.retrieval.weknora_client"):
                    results = weknora_client.search_weknora("query")

        output = "\n".join(r.getMessage() for r in caplog.records)
        assert results == []
        assert "kb1" in output, f"应指明失败的知识库: {output}"
        assert "ConnectionError" in output, f"应包含 type name: {output}"
        assert "kb.example.com:443 unreachable" in output, \
            f"应包含异常 message: {output}"

    def test_one_kb_fails_others_still_returned(self, caplog):
        """单库失败不中断其余库 (降级契约), 且失败的库必须被点名"""
        from app.retrieval import weknora_client

        kb1 = MagicMock()
        kb1.raise_for_status.side_effect = Exception("KB1 timeout")
        kb2 = MagicMock()
        kb2.raise_for_status = MagicMock()
        kb2.json.return_value = {
            "data": [{"content": "ok", "knowledge_filename": "kb2.pdf", "score": 0.5}],
        }
        mock_post = MagicMock()
        with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
            mock_post.side_effect = [kb1, kb2]
            with patch("app.retrieval.weknora_client.settings",
                       _settings("kb1,kb2")):
                with caplog.at_level(
                        logging.WARNING, logger="app.retrieval.weknora_client"):
                    results = weknora_client.search_weknora("query")

        assert len(results) == 1
        assert results[0]["knowledge_filename"] == "kb2.pdf"
        output = "\n".join(r.getMessage() for r in caplog.records)
        assert "kb1" in output, f"应指明失败的 KB id: {output}"
        assert "timeout" in output, f"应包含错误信息: {output}"

    def test_unauthorized_403_is_not_silently_swallowed(self, caplog):
        """403 静默吞掉会让用户完全看不到问题 (key 配错时尤其致命)"""
        from app.retrieval import weknora_client

        mock_post = MagicMock()

        with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
            resp = MagicMock()
            resp.raise_for_status.side_effect = httpx.HTTPStatusError(
                "403 Forbidden", request=MagicMock(), response=MagicMock())
            mock_post.return_value = resp
            with patch("app.retrieval.weknora_client.settings",
                       _settings("kb1")):
                with caplog.at_level(
                        logging.WARNING, logger="app.retrieval.weknora_client"):
                    results = weknora_client.search_weknora("query")

        output = "\n".join(r.getMessage() for r in caplog.records)
        assert results == []
        assert "kb1" in output
        assert "403" in output or "Forbidden" in output, \
            f"应包含 HTTP 错误信息: {output}"


class TestFullOutageIsSummarised:
    def test_all_kbs_failing_is_error_level(self, caplog):
        """
        ⭐ 全部知识库都挂 → 这路检索等于不存在, 答案质量已经下降, 但函数
        照常返回空列表, 上游只看到"weknora 无结果", 分不清是没命中还是全挂了。
        必须有一条 ERROR 级汇总。
        """
        from app.retrieval import weknora_client

        mock_post = MagicMock()

        with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
            mock_post.side_effect = ConnectionError("down")
            with patch("app.retrieval.weknora_client.settings",
                       _settings("kb1,kb2,kb3")):
                with caplog.at_level(
                        logging.ERROR, logger="app.retrieval.weknora_client"):
                    results = weknora_client.search_weknora("query")

        assert results == []
        assert [r for r in caplog.records if "完全降级" in r.getMessage()], \
            "全线失败必须有 ERROR 级汇总, 否则降级不可见"

    def test_partial_failure_is_not_called_full_outage(self, caplog):
        """部分失败属正常降级, 不该报"完全降级" (否则告警会失真)"""
        from app.retrieval import weknora_client

        bad = MagicMock()
        bad.raise_for_status.side_effect = Exception("down")
        good = MagicMock()
        good.raise_for_status = MagicMock()
        good.json.return_value = {"data": [{"content": "ok", "score": 0.5}]}
        mock_post = MagicMock()
        with patch("app.retrieval.weknora_client.httpx.Client", return_value=_FakeClient(mock_post)):
            mock_post.side_effect = [bad, good]
            with patch("app.retrieval.weknora_client.settings",
                       _settings("kb1,kb2")):
                with caplog.at_level(
                        logging.ERROR, logger="app.retrieval.weknora_client"):
                    weknora_client.search_weknora("query")

        assert not [r for r in caplog.records if "完全降级" in r.getMessage()]


class TestNoPrintStatements:
    def test_module_uses_logger_not_print(self):
        """
        print 不受日志级别控制、无法被采集、不带 logger 名 —— 在服务端
        等于半盲。这里守住"检索层统一用 logger"这条约定。
        """
        import inspect

        from app.retrieval import weknora_client

        src = inspect.getsource(weknora_client)
        assert "print(" not in src, "检索层应使用 logger 而非 print"
        assert "logger = logging.getLogger(__name__)" in src
