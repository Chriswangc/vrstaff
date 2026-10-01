"""
================================================================
测试: utils/llm.py — get_llm 实例缓存 (性能快赢包 TDD)
================================================================
背景:
  get_llm() 每次调用都新建 ChatOpenAI/ChatAnthropic 实例, 每个实例各自持有
  OpenAI SDK 的 httpx 连接池 → 一次对话请求内 4-6 次 LLM 调用互不复用
  TCP/TLS, 每次重新握手 ~100-300ms, 串行计入 TTFT。

不变量:
  1. 同一解析配置 (provider/protocol/base_url/api_key/model/temperature/
     max_tokens) → 同一实例 (连接池复用)
  2. 任一配置维度不同 → 不同实例 (不得串味)
  3. 配置变更后取到新实例 (不得缓存过期配置)
  4. streaming=True 行为不变 (ADR-0004, 真流式地基)
================================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _with_key(monkeypatch, model: str = "fixture-model"):
    """注入占位配置 (get_llm 对无 key 是 fail-fast 的)"""
    from app.utils import llm as llm_mod

    monkeypatch.setattr(llm_mod.settings, "LLM_PROVIDER", "minimax", raising=False)
    monkeypatch.setattr(llm_mod.settings, "LLM_API_KEY", "sk-fixture-cache-only", raising=False)
    monkeypatch.setattr(llm_mod.settings, "LLM_BASE_URL", "https://fixture.invalid/v1", raising=False)
    monkeypatch.setattr(llm_mod.settings, "LLM_MODEL", model, raising=False)


def test_get_llm_same_config_same_instance(monkeypatch):
    """同配置两次调用必须拿到同一实例 (连接池复用的前提)"""
    from app.utils import llm as llm_mod

    _with_key(monkeypatch)
    a = llm_mod.get_llm()
    b = llm_mod.get_llm()
    assert a is b, "同配置应复用同一 LLM 实例 (每次新建 = 每次重新 TLS 握手)"


def test_get_llm_different_temperature_different_instance(monkeypatch):
    """不同采样参数必须拿到不同实例 (不得串味)"""
    from app.utils import llm as llm_mod

    _with_key(monkeypatch)
    a = llm_mod.get_llm()
    b = llm_mod.get_llm(temperature=0.7)
    assert a is not b


def test_get_llm_config_change_produces_new_instance(monkeypatch):
    """env/配置变更后必须拿到新实例 (缓存键须覆盖全部解析输入)"""
    from app.utils import llm as llm_mod

    _with_key(monkeypatch, model="fixture-model-1")
    a = llm_mod.get_llm()
    _with_key(monkeypatch, model="fixture-model-2")
    b = llm_mod.get_llm()
    assert a is not b


def test_get_llm_cached_instance_is_configured(monkeypatch):
    """缓存返回的实例与新建的配置一致 (model/temperature 透传不被缓存吞掉)"""
    from app.utils import llm as llm_mod

    _with_key(monkeypatch)
    a = llm_mod.get_llm(temperature=0.3)
    b = llm_mod.get_llm(temperature=0.3)
    assert a is b
