"""
=============================================================
守卫: 运行时 LLM HTTP 探针的**判据**必须是对的
=============================================================

`_llm_http_guard.py` 的逻辑住在独立模块里 ⇒ 这里单测它的判据：

  · ① 哪些 URL 算「LLM 供应商请求」（路径特征）
  · ② 哪些不算（**回环地址** —— 本地假 LLM server 是允许的）
  · ③ `check()` 在命中 / 豁免 / 无命中三种情况下的返回值

⭐ 「回环地址不算违规」这一条最关键：
   本仓的 e2e 离线档靠 `scripts/dev/fake_llm_server.py` 起**本地**假 LLM，
   它会收到 `/v1/chat/completions` —— 若把它判成违规，e2e 离线档会全红。
"""

from __future__ import annotations

from tests import _llm_http_guard as guard


class TestIsLlmUrl:
    """① URL 判据。"""

    def test_chat_completions_is_llm(self):
        assert guard._is_llm_url("https://api.minimax.cn/v1/chat/completions")

    def test_anthropic_messages_is_llm(self):
        assert guard._is_llm_url("https://api.anthropic.com/v1/messages")

    def test_embeddings_is_llm(self):
        assert guard._is_llm_url("https://api.deepseek.com/v1/embeddings")

    def test_non_llm_path_is_not_llm(self):
        assert not guard._is_llm_url("https://api.minimax.cn/v1/models")

    def test_milvus_local_is_not_llm(self):
        assert not guard._is_llm_url("http://localhost:19530/collections")

    def test_loopback_chat_completions_is_not_llm(self):
        """⭐ 本地假 LLM server 走回环 ⇒ 不算违规（e2e 离线档依赖它）。"""
        assert not guard._is_llm_url("http://127.0.0.1:9999/v1/chat/completions")
        assert not guard._is_llm_url("http://localhost:9999/v1/chat/completions")

    def test_external_chat_completions_is_llm(self):
        assert guard._is_llm_url("https://api.openai.com/v1/chat/completions")


class TestCheck:
    """② `check()` 的三种返回。"""

    def test_no_hit_returns_none(self):
        guard._hits.clear()
        guard._current["nodeid"] = "t.py::t_clean"
        assert guard.check("t.py::t_clean", exempt=False) is None

    def test_hit_returns_message(self):
        guard._hits.clear()
        guard._hits.append(("t.py::t_bad", "https://api.minimax.cn/v1/chat/completions"))
        msg = guard.check("t.py::t_bad", exempt=False)
        assert msg is not None
        assert "真的向 LLM 供应商发了请求" in msg
        assert "api.minimax.cn" in msg

    def test_exempt_suppresses_message(self):
        guard._hits.clear()
        guard._hits.append(("t.py::t_real", "https://api.minimax.cn/v1/chat/completions"))
        assert guard.check("t.py::t_real", exempt=True) is None

    def test_hit_of_other_test_does_not_leak(self):
        """别的用例发的请求不该算到本用例头上。"""
        guard._hits.clear()
        guard._hits.append(("t.py::t_other", "https://api.minimax.cn/v1/chat/completions"))
        assert guard.check("t.py::t_mine", exempt=False) is None
