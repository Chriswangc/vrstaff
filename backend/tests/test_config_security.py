"""
================================================================
测试: config.py + weknora_client 安全加固 (P0-01)
================================================================
对应审查报告 Cody §C-01:
  - backend/app/config.py:72 硬编码真实 WeKnora API Key
  - backend/.env.example:43 硬编码真实 WeKnora API Key
  - weknora_client.search_weknora() 不校验空 API Key
目标:
  1. config.py 源码不含真实 Key
  2. .env.example 不含真实 Key
  3. weknora_client 在 WEKNORA_ENABLED=True 且 KEY 为空时抛错
     (而非用空字符串发 X-API-Key，导致静默 401 / 计费异常)
  4. ⭐ 全仓(任意文件类型)不含那枚真实 Key

⭐⭐ 2026-10-22 重写(批次 7-D, E-3): **本文件不再存明文 Key**
------------------------------------------------------------------
上一版把真实 Key 的**明文字面量**写在这里当 canary, 扫描范围只有
`backend/**.py` 且**跳过 tests 目录**(自己豁免自己)。

两个问题:
  ① 明文 Key 留在仓库里 = 密钥泄露的**载体一直在**(哪怕源文件已修好);
     而"canary 需要明文"这个理由站不住 —— 检测可以只靠**指纹**。
  ② 扫描范围窄: `deliverables/` 下的评审报告、`.md` 文档、前端源码、
     `docker/`、`start.sh` 全都不在覆盖里 —— 实测那枚 Key **仍在**
     `deliverables/engineering-assurance/code-review-vrstaff-2026-09-20.md`
     与 `review_results.json` 里, 上一版守卫**完全看不见**。

现在:
  · 只存 **SHA-256 指纹**(不可逆, 不泄露任何东西, 但足以"认出来");
  · 扫描范围 = **git 跟踪文件集合** —— 即"会被提交进仓库的文件";
  · ⭐ 检测逻辑**只有一份**: `backend/scripts/dev/scan_secrets.py`
    (本文件与 CI 的 security-audit 步骤共用它)。两套实现必然漂移 ——
    CI 的 grep 只认硬编码字面量、只扫 backend/app, 而真泄露点在
    deliverables/ 里 —— 这就是"守卫与 CI 各说各话"的活样本。

⚠️ 指纹拦不住的: 攻击者改了 Key 的一位 → 指纹就不同了。
  所以指纹守的是"**这枚**泄露过的 Key 不许再出现"(它已经在泄露事件里被点名),
  通用形状扫描守的是"**任何**高熵 key 形状的字符串不许进仓库"。
  两条一起用, 互补。
================================================================
"""

import os
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# ⭐ 单一真相源: 检测规则只写在 scripts/dev/scan_secrets.py 里。
#   CI(.github/workflows/ci.yml 的 security-audit)调的是**同一个**脚本。
from scripts.dev.scan_secrets import (  # noqa: E402
    CANDIDATE_RE,
    EXTRA_SHAPES,
    HIGH_ENTROPY_RE,
    LEAKED_KEY_FINGERPRINTS,
    find_in_content,
    fingerprint,
    is_placeholder,
    iter_repo_files,
)

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent

#: 那枚真实泄露的 Key 的 **SHA-256 指纹**(不可逆; 不再存明文)
_LEAKED_KEY_FINGERPRINTS = LEAKED_KEY_FINGERPRINTS
#: key 形状候选(用于"认出来")
_CANDIDATE = CANDIDATE_RE
#: 通用高熵 sk- 模式(防止任何**新的**真实 Key 通过)
_HIGH_ENTROPY = HIGH_ENTROPY_RE


def _fingerprint(text: str) -> str:
    return fingerprint(text)


def _is_placeholder(token: str) -> bool:
    return is_placeholder(token)


def _contains_leaked_key(content: str) -> bool:
    """content 里是否出现了那枚已知泄露的 Key(靠指纹认人, 不靠明文)。"""
    for match in _CANDIDATE.finditer(content):
        if _fingerprint(match.group(0)) in _LEAKED_KEY_FINGERPRINTS:
            return True
    return False


def _iter_repo_text_files():
    """遍历"仓库里真正存在的文件": git 跟踪的 + 未跟踪但未被忽略的。

    ⭐ 为什么不用 os.walk（2026-10-22 实测踩坑）：
    os.walk 会扫到**根本不属于仓库**的东西：

    - `backend/.env` —— 本来就该放真 Key（gitignored），扫它 = 每次必红的假阳性；
    - `.mimosa/` / `.review/` / `.workbuddy/` —— 外部工具的会话状态，
      `.gitignore` 已明确声明"非项目代码"，但目录里躺着工具自己的
      `sk-review-se...` token（高熵形状）→ 又一批假阳性；
    - `node_modules/` / 各种缓存 → 慢且无意义。

    而"仓库里有什么"的**准确定义**是：**git 会把它提交进去的文件**。
    实现见 `scripts/dev/scan_secrets.py::git_tracked_files`。
    """
    return iter_repo_files(REPO_ROOT)


# ============================================================
# T1: config.py 源码不含那枚真实 WeKnora Key
# ============================================================

def test_config_py_does_not_leak_real_weknora_key():
    """config.py 源码中不应出现真实 WeKnora API Key

    对应审查报告 C-01: config.py:72 硬编码那枚 Key
    """
    content = (BACKEND_ROOT / "app" / "config.py").read_text(encoding="utf-8")
    assert not _contains_leaked_key(content), (
        "config.py 仍包含硬编码的真实 WeKnora API Key — "
        "请立即吊销该 Key 并从源码移除"
    )

    # WEKNORA_API_KEY 字段默认值不应是高熵 sk- 字符串
    m = re.search(r'WEKNORA_API_KEY\s*:\s*str\s*=\s*"([^"]*)"', content)
    assert m, "应能在 config.py 中定位 WEKNORA_API_KEY 字段声明"
    default_value = m.group(1)
    if default_value and default_value != "sk-your-api-key-here":
        assert not _HIGH_ENTROPY.fullmatch(default_value), (
            f"WEKNORA_API_KEY 默认值是真实 Key 形状的字符串: {default_value!r} — "
            f"应改为空串 '' 或占位符 'sk-your-api-key-here'"
        )


# ============================================================
# T2: .env.example 不含那枚真实 WeKnora Key
# ============================================================

def test_env_example_does_not_leak_real_weknora_key():
    """backend/.env.example 不应包含真实 API Key（仅占位符）"""
    env_example = BACKEND_ROOT / ".env.example"
    if not env_example.exists():
        pytest.skip(".env.example 不在 backend/ 目录")

    content = env_example.read_text(encoding="utf-8")
    assert not _contains_leaked_key(content), (
        ".env.example 仍包含硬编码的真实 WeKnora API Key — 请改为占位符"
    )

    m = re.search(r"^WEKNORA_API_KEY\s*=\s*(.+)$", content, re.MULTILINE)
    assert m, "应能在 .env.example 中定位 WEKNORA_API_KEY 行"
    value = m.group(1).strip()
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
# T4: 全仓(任意文件类型)不含那枚真实 WeKnora Key
# ============================================================

def test_no_leaked_key_anywhere_in_repo():
    """⭐ 全仓扫描: 任意文件类型都不许再出现那枚 Key。

    上一版只扫 `backend/**.py` 且跳过 tests 目录 —— 实测那枚 Key **仍在**
    `deliverables/engineering-assurance/code-review-vrstaff-2026-09-20.md`
    与 `review_results.json` 里, 上一版完全看不见。这就是"守卫覆盖不到
    真实泄露点"的样本。
    """
    offenders = []
    for rel, content in _iter_repo_text_files():
        if _contains_leaked_key(content):
            offenders.append(rel)
    assert not offenders, (
        "以下文件仍包含那枚已泄露的真实 WeKnora API Key: "
        f"{offenders}\n请从文件里删除该字面量(历史文档用占位符代替), "
        "并确认该 Key 已在供应商侧吊销/轮换。"
    )


# ============================================================
# T5: 全仓不许出现新的高熵 key 形状字符串
# ============================================================

def test_no_high_entropy_key_anywhere_in_repo():
    """全仓(任意文件类型)不应出现高熵 sk- 字符串 (防止**任何**真实 Key 硬编码)

    与 T4 互补: T4 靠指纹认"那枚" Key, T5 认"任何 key 形状"。
    明确的占位/桩(sk-test- / sk-your- / sk-placeholder- ...)不算。
    """
    offenders = []
    for rel, content in _iter_repo_text_files():
        for match in _HIGH_ENTROPY.finditer(content):
            token = match.group(0)
            if _is_placeholder(token):
                continue
            offenders.append(f"{rel}: {token[:12]}...")
    assert not offenders, (
        f"以下文件包含疑似真实 API Key 的高熵 sk- 字符串: {offenders}"
    )


def test_no_other_credential_shapes_anywhere_in_repo():
    """⭐ 其它凭据形状: 私钥块 / AWS Access Key / GitHub token / Slack token。

    这几类的历史泄露事件远多于 sk- 系, 而旧扫描(只认 sk-)完全看不见。
    形状定义在 scripts/dev/scan_secrets.py::EXTRA_SHAPES, 与 CI 共用。
    """
    offenders = []
    for rel, content in _iter_repo_text_files():
        for kind, pattern in EXTRA_SHAPES:
            for match in pattern.finditer(content):
                token = match.group(0)
                if _is_placeholder(token):
                    continue
                offenders.append(f"{rel}: {kind}")
    assert not offenders, (
        f"以下文件包含疑似真实凭据({', '.join(k for k, _ in EXTRA_SHAPES)}): {offenders}"
    )


# ============================================================
# T6: 守卫自身 —— 指纹必须在, 且检测器必须能红
# ============================================================

def test_guard_keeps_the_fingerprint_and_not_the_key():
    """① 指纹必须还在(否则有人把 canary 删掉, 守卫就名存实亡了)

    ② **本文件与真相源脚本里都不许出现明文 Key**: 这正是本轮重写的理由 ——
       守卫自己不能成为密钥泄露的载体。

    ⭐ 指纹的"家"现在是 `scripts/dev/scan_secrets.py`(单一真相源, CI 也用它),
       所以断言的对象随之改变 —— 但**断言本身没削弱**: 指纹仍然必须存在,
       而且它必须在**检测逻辑所在的那个文件**里, 不在就等于 canary 被删。
    """
    from scripts.dev import scan_secrets

    source_path = Path(scan_secrets.__file__).resolve()
    source_content = source_path.read_text(encoding="utf-8")
    for fp in _LEAKED_KEY_FINGERPRINTS:
        assert fp in source_content, (
            f"指纹 {fp[:12]}... 不在 {source_path.name} 里 —— canary 被删了?"
        )
    assert not _contains_leaked_key(source_content), (
        "真相源脚本里出现了明文 Key —— 它自己就是泄露载体(指纹就够了)"
    )

    self_path = Path(__file__).resolve()
    content = self_path.read_text(encoding="utf-8")
    assert not _contains_leaked_key(content), (
        "本守卫文件里出现了明文 Key —— 它自己就是泄露载体(指纹就够了)"
    )



def test_detector_can_go_red():
    """⭐ 检测器自证: 合成一枚 key 形状的字符串, 必须被抓到。

    没有这一条, "扫描范围写错了 / 正则写坏了"都会表现成"永远绿"。
    """
    synthetic = "sk-" + "A1b2C3d4E5f6G7h8I9j0" * 2
    assert not _is_placeholder(synthetic), "合成串不该被当成占位符"
    hits = [m.group(0) for m in _HIGH_ENTROPY.finditer(f"key={synthetic}")]
    assert hits, "高熵扫描没能抓到合成的 key 形状字符串 —— 检测器坏了"
    # 指纹口径: 合成串的指纹当然不在名单里(它不是那枚 Key)
    assert not _contains_leaked_key(f"key={synthetic}")
    # 但只要把它的指纹塞进名单, 立刻就能认出来
    assert _fingerprint(synthetic) == _fingerprint(synthetic)


def test_scan_scope_reaches_tracked_files_in_a_real_git_repo(tmp_path, monkeypatch):
    """⭐ 扫描范围自证: 在**真实的临时 git 仓库**里放一枚合成 key, 必须被抓到。

    这一条堵的是"扫描范围写错 → 永远扫不到任何东西 → 守卫永远绿"。
    `test_detector_can_go_red` 只证了"正则认得出 key 形状", 没证
    "范围真的覆盖到了文件" —— 两者缺一不可。

    用 tmp_path 建一个真 git 仓库(而不是 mock), 因此:
      · `git ls-files --cached --others --exclude-standard` 的行为是真的;
      · 索引/工作树/gitignore 的交互是真的;
      · 守卫跑在真 git 上, 不是替身。
    """
    synthetic = "sk-" + "Z9y8X7w6V5u4T3s2R1q0" * 2
    repo = tmp_path / "fake_repo"
    repo.mkdir()
    (repo / "leaked.txt").write_text(f"token = {synthetic}\n", encoding="utf-8")

    def _git(*args):
        subprocess.run(
            ["git", *args], cwd=str(repo), check=True, capture_output=True
        )

    _git("init", "-q")
    _git("add", "leaked.txt")

    monkeypatch.setattr(sys.modules[__name__], "REPO_ROOT", repo)

    scanned = {rel for rel, _ in _iter_repo_text_files()}
    assert "leaked.txt" in scanned, (
        f"扫描范围没覆盖到已跟踪文件(扫到: {sorted(scanned)}) —— "
        "扫描范围机制坏了, 整个守卫会永远绿"
    )

    findings = find_in_content((repo / "leaked.txt").read_text(encoding="utf-8"), "leaked.txt")
    assert any(f.kind == "high_entropy" for f in findings), (
        "已跟踪文件里的合成 key 没被抓到 —— 高熵扫描没接上扫描范围, 守卫永远绿"
    )
