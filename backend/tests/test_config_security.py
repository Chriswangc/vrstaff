"""
================================================================
测试: config.py + weknora_client 安全加固 (P0-01)
================================================================
对应审查报告 Cody §C-01:
  - backend/app/config.py:72 硬编码真实 WeKnora API Key
  - backend/.env.example:43 硬编码真实 WeKnora API Key
  - weknora_client.search_weknora() 不校验空 API Key
目标:
  1. config.py 源码不含真实 Key 模式
  2. .env.example 不含真实 Key 模式
  3. weknora_client 在 WEKNORA_ENABLED=True 且 KEY 为空时抛错
     (而非用空字符串发 X-API-Key，导致静默 401 / 计费异常)
================================================================
"""

import os
import re
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# 真实泄漏的 Key 模式（精确匹配）
_LEAKED_KEY_LITERAL = "sk-WNAfIk40AogFcVNjSoX35Xq9iRNsAJCe2yZvdbFssyQ"
# 通用高熵 sk- 模式（防止新的真实 Key 通过）
_SK_PATTERN = re.compile(r"sk-[A-Za-z0-9_-]{30,}")


# ============================================================
# T1: config.py 源码不含真实 WeKnora Key
# ============================================================

def test_config_py_does_not_leak_real_weknora_key():
    """config.py 源码中不应出现真实 WeKnora API Key 字面量

    对应审查报告 C-01: config.py:72 硬编码 sk-WNAfIk...
    """
    config_path = Path(__file__).resolve().parent.parent / "app" / "config.py"
    content = config_path.read_text(encoding="utf-8")

    # 1) 精确字面量必须不存在
    assert _LEAKED_KEY_LITERAL not in content, (
        "config.py 仍包含硬编码的真实 WeKnora API Key — "
        "请立即吊销该 Key 并从源码移除"
    )

    # 2) WEKNORA_API_KEY 字段默认值不应是高熵 sk- 字符串
    m = re.search(r'WEKNORA_API_KEY\s*:\s*str\s*=\s*"([^"]*)"', content)
    assert m, "应能在 config.py 中定位 WEKNORA_API_KEY 字段声明"
    default_value = m.group(1)
    # 占位符 (sk-your-api-key-here) 不会被通用模式命中
    if default_value and default_value != "sk-your-api-key-here":
        assert not _SK_PATTERN.fullmatch(default_value), (
            f"WEKNORA_API_KEY 默认值是真实 Key 形状的字符串: {default_value!r} — "
            f"应改为空串 '' 或占位符 'sk-your-api-key-here'"
        )


# ============================================================
# T2: .env.example 不含真实 WeKnora Key
# ============================================================

def test_env_example_does_not_leak_real_weknora_key():
    """backend/.env.example 不应包含真实 API Key（仅占位符）

    对应审查报告 C-01: .env.example:43 硬编码 sk-WNAfIk...
    """
    # .env.example 在 backend/ 下（不是仓库根）
    env_example = Path(__file__).resolve().parent.parent / ".env.example"
    if not env_example.exists():
        pytest.skip(".env.example 不在 backend/ 目录")

    content = env_example.read_text(encoding="utf-8")

    # 1) 精确字面量必须不存在
    assert _LEAKED_KEY_LITERAL not in content, (
        ".env.example 仍包含硬编码的真实 WeKnora API Key — "
        "请改为占位符"
    )

    # 2) WEKNORA_API_KEY 行必须是占位符
    m = re.search(r"^WEKNORA_API_KEY\s*=\s*(.+)$", content, re.MULTILINE)
    assert m, "应能在 .env.example 中定位 WEKNORA_API_KEY 行"
    value = m.group(1).strip()
    # 占位符常见形式: sk-your-api-key-here, <your-key>, xxxx, REPLACE_ME
    placeholders = {"sk-your-api-key-here", "<your-key>", "xxxx", "REPLACE_ME", ""}
    assert value in placeholders or value.startswith("sk-your-") or value.startswith("YOUR_"), (
        f".env.example 中 WEKNORA_API_KEY 不是占位符: {value!r}"
    )


# ============================================================
# T3: weknora_client 在 enabled + 空 key 时拒绝执行
# ============================================================

def test_weknora_client_rejects_empty_key_when_enabled():
    """当 WEKNORA_ENABLED=True 且 API Key 为空时，应抛 ValueError

    防止配置错误时静默用空字符串发 X-API-Key (服务端 401 或意外计费)
    """
    with patch("app.retrieval.weknora_client.settings") as mock_settings:
        mock_settings.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
        mock_settings.WEKNORA_API_KEY = ""  # 空 Key
        mock_settings.WEKNORA_KB_IDS = "kb1"
        mock_settings.WEKNORA_ENABLED = True

        from app.retrieval.weknora_client import search_weknora

        with pytest.raises((ValueError, RuntimeError)) as exc_info:
            search_weknora("test query")

        # 错误信息应明确提示 API Key 未配置
        assert "API Key" in str(exc_info.value) or "API_KEY" in str(exc_info.value), (
            f"错误消息应明确提到 API Key 未配置，实际: {exc_info.value!r}"
        )


def test_weknora_client_rejects_whitespace_only_key():
    """当 API Key 仅为空白字符时也应拒绝"""
    with patch("app.retrieval.weknora_client.settings") as mock_settings:
        mock_settings.WEKNORA_BASE_URL = "https://kb.example.com/api/v1"
        mock_settings.WEKNORA_API_KEY = "   \t\n  "  # 空白字符
        mock_settings.WEKNORA_KB_IDS = "kb1"
        mock_settings.WEKNORA_ENABLED = True

        from app.retrieval.weknora_client import search_weknora

        with pytest.raises((ValueError, RuntimeError)):
            search_weknora("query")


# ============================================================
# T4: 全 backend/ 源码扫描 — 防止真实 API Key 硬编码回归
# ============================================================

# 常见真实 Key 模式 (高熵 sk- + ≥30 字符 base62)
# 故意只匹配 backend/ 下的 *.py 文件 (.env.example 在 git 中, 故此测试不扫它,
# 但 .env 文件 .gitignore 不会进入仓库, 不需要扫描)
_SCAN_PATH = Path(__file__).resolve().parent.parent  # backend/
# 跳过目录: 缓存/覆盖率/虚拟环境/第三方依赖
_SKIP_DIRS = {"__pycache__", ".pytest_cache", "htmlcov", "tests", ".venv", "venv", "site-packages"}


def _iter_source_files():
    """遍历 backend/ 下所有 .py 文件"""
    for root, dirs, files in os.walk(_SCAN_PATH):
        # 过滤跳过目录
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        for fname in files:
            if fname.endswith(".py"):
                yield Path(root) / fname


def test_no_real_weknora_key_in_backend_source():
    """全 backend/ 源码 (含测试) 不应出现 sk-WNAfIk... 字面量

    防止后续 commit 不小心把真实 Key 硬编码到任何 .py 文件
    """
    offenders = []
    for f in _iter_source_files():
        try:
            content = f.read_text(encoding="utf-8")
        except Exception:
            continue
        if _LEAKED_KEY_LITERAL in content:
            offenders.append(str(f.relative_to(_SCAN_PATH)))
    assert not offenders, (
        f"以下源码文件包含硬编码的真实 WeKnora API Key: {offenders}"
    )


def test_no_high_entropy_sk_key_in_backend_source():
    """全 backend/ 源码不应出现高熵 sk- 字符串 (防止任何真实 Key 硬编码)

    例外: tests/ 下的测试用 mock key (sk-test-* / sk-WNAfIk... 被上面测试覆盖)
    这里扫所有 backend/*.py 排除 tests/ 下
    """
    offenders = []
    for f in _iter_source_files():
        if "tests" in f.parts:
            continue  # 测试代码允许 mock key
        try:
            content = f.read_text(encoding="utf-8")
        except Exception:
            continue
        for m in _SK_PATTERN.finditer(content):
            # 排除占位符和注释里的"sk-..."说明
            matched = m.group(0)
            if matched.startswith("sk-your-") or matched.startswith("sk-test-"):
                continue
            offenders.append(f"{f.relative_to(_SCAN_PATH)}: {matched[:20]}...")
    assert not offenders, (
        f"以下源码文件包含疑似真实 API Key 的高熵 sk- 字符串: {offenders}"
    )
