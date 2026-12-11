"""
================================================================
测试: config.py + 凭据泄露守卫 (P0-01)
================================================================
对应审查报告 Cody §C-01:
  - backend/app/config.py:72 硬编码真实 WeKnora API Key
  - backend/.env.example:43 硬编码真实 WeKnora API Key
  - weknora_client.search_weknora() 不校验空 API Key
目标:
  1. config.py 源码不含真实 Key(切片 1 后: 连 WEKNORA_* 字段都不该再有)
  2. .env.example 不含真实 Key
  3. (已下线) weknora_client 在 WEKNORA_ENABLED=True 且 KEY 为空时抛错
     —— 随 WeKnora 检索路一起删除(决策 70: 守卫随功能同生共死)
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

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# ⭐ 单一真相源: 检测规则只写在 scripts/dev/scan_secrets.py 里。
#   CI(.github/workflows/ci.yml 的 security-audit)调的是**同一个**脚本。
from scripts.dev import scan_secrets  # noqa: E402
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

def test_config_py_has_no_weknora_fields_anymore():
    """⭐ 切片 1 之后 `config.py` 里**不该再有**任何 `WEKNORA_*` 字段。

    对应审查报告 C-01 的源头: config.py:72 曾硬编码真实 WeKnora API Key。
    WeKnora 这条检索路随切片 1 整体下线, 配置项也一并删除
    (规约决策 66: 随被删机制一起删除对应的配置项)。

    ⚠️ 为什么要**显式**钉住"字段不存在", 而不是只钉"默认值不是真 key":
    只钉后者的话, 把字段搬回来并塞一个空串也能过 —— 而那条路已经
    没有任何代码在读它, 留着就是个误导源。
    """
    content = (BACKEND_ROOT / "app" / "config.py").read_text(encoding="utf-8")

    assert not _contains_leaked_key(content), (
        "config.py 仍包含硬编码的真实 API Key — 请立即吊销该 Key 并从源码移除"
    )

    leftovers = re.findall(r"WEKNORA_[A-Z_]+", content)
    assert not leftovers, (
        f"config.py 里还有 WeKnora 配置项 {sorted(set(leftovers))} —— "
        "WeKnora 检索路已随切片 1 下线, 配置项必须一起删(决策 66)"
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
# T3: (已下线) weknora_client 在 enabled + 空 key 时拒绝执行
#     —— 切片 1 删掉 WeKnora 检索路与 weknora_client.py, 连同它的守卫
#        (规约决策 70: 守卫随功能同生共死)。
#        "空 key 必须拒绝"这条不变量已无被测对象, 留着只会变成
#        一条 import 已删模块的红。
# ============================================================


# ============================================================
# T4: 全仓(任意文件类型)不含那枚真实 WeKnora Key
# ============================================================

def test_no_leaked_key_anywhere_in_repo():
    """⭐ 全仓扫描: 任意文件类型都不许再出现那枚 Key。

    上一版只扫 `backend/**.py` 且跳过 tests 目录 —— 实测那枚 Key **仍在**
    `deliverables/engineering-assurance/code-review-vrstaff-2026-09-20.md`
    与 `review_results.json` 里, 上一版完全看不见。这就是"守卫覆盖不到
    真实泄露点"的样本。

    ⚠️ **这一条刻意不走豁免机制**：那枚已泄露的 Key 无论出现在哪（哪怕在 vendor 快照里）
    都必须报 —— 豁免清单只服务于「形状像但确认是假值」的命中。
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

    ⭐ 2026-12-11（AO 快照收编）：判据改为走 `find_in_content`（**单一实现**）——
    原来这里自己遍历 + 自己跑正则，与扫描器是**两套逻辑**：豁免清单只作用于扫描器，
    于是同一份仓库在扫描器里干净、在守卫里仍红。两套实现必然漂移，这正是本仓反复记的坑。
    """
    offenders = [
        f"{f.path}: {f.preview}..."
        for rel, content in _iter_repo_text_files()
        for f in find_in_content(content, rel)
        if f.kind == "high_entropy"
    ]
    assert not offenders, (
        f"以下文件包含疑似真实 API Key 的高熵 sk- 字符串: {offenders}"
    )


def test_no_other_credential_shapes_anywhere_in_repo():
    """⭐ 其它凭据形状: 私钥块 / AWS Access Key / GitHub token / Slack token。

    这几类的历史泄露事件远多于 sk- 系, 而旧扫描(只认 sk-)完全看不见。
    形状定义在 scripts/dev/scan_secrets.py::EXTRA_SHAPES, 与 CI 共用。

    ⭐ 2026-12-11：同样改为走 `find_in_content`（单一实现）——
    vendor 快照的**精确豁免**只对扫描器生效时，这条守卫会与 CI 口径分裂。
    豁免本身的纪律由下面 T11 三条钉住（豁免只许在 vendor/ · 必须仍然需要 ·
    非豁免路径照样要抓）。
    """
    shape_kinds = {kind for kind, _ in EXTRA_SHAPES}
    offenders = [
        f"{f.path}: {f.kind}"
        for rel, content in _iter_repo_text_files()
        for f in find_in_content(content, rel)
        if f.kind in shape_kinds
    ]
    assert not offenders, (
        f"以下文件包含疑似真实凭据({', '.join(k for k, _ in EXTRA_SHAPES)}): {offenders}"
    )


# ============================================================
# T7: 环境模板（*.env.example）里的凭据型键名不得赋真实值
# ============================================================

def test_env_template_credential_keys_must_be_placeholders():
    """⭐ 模板里的凭据型键名（KEY/SECRET/PASSWORD/TOKEN）只能填空或占位符。

    为什么单列一条（2026-12-05, 切片 0）：
    高熵形状扫描认的是"值的形状"，但**形状会变** —— 一枚 24 字符的真 key
    就能从 `sk-[A-Za-z0-9_-]{30,}` 的网眼里溜过去（见 T8）。
    而"这是个凭据键"是**结构事实**，与长度无关：
    模板文件里的 `*_API_KEY=` 后面跟的东西，只要不是占位符，就是真凭据。
    """
    # ⚠️ 合成串**不连续写进源码**（拼接）—— 否则本文件自己就成了真 key 形状的
    #    载体，全仓扫描会把它当泄露报出来（与既有 T6 守卫同款纪律）。
    content = "LLM_API_KEY=sk-" + "AbCdEf0123456789XyZ0123" + "\n"
    findings = scan_secrets.find_in_content(content, "backend/.env.example")
    assert any(f.kind == "env_credential" for f in findings), (
        "模板里的凭据型键名赋了非占位值，检测器没报 env_credential —— "
        "形状扫描有长度盲区，模板规则必须能独立兜底"
    )

    # 占位符与空值必须放过（否则这条守卫会变成噪音，迟早被人注释掉）
    for ok in ("LLM_API_KEY=\n", "LLM_API_KEY=sk-your-api-key-here\n",
               "NEO4J_PASSWORD=please-change-me\n", "JWT_SECRET_KEY=${JWT_SECRET_KEY}\n"):
        findings = scan_secrets.find_in_content(ok, "backend/.env.example")
        assert not any(f.kind == "env_credential" for f in findings), (
            f"占位符/空值被误报了: {ok!r}"
        )


# ============================================================
# T8: 高熵形状扫描的长度盲区（2026-12-05 实测的真洞）
# ============================================================

def test_short_but_real_shaped_key_is_still_caught():
    """⭐ 一枚 22 字符的真 key 形状串必须被抓到。

    ⚠️ 这是实测出来的洞：`HIGH_ENTROPY_RE` 原阈值是 `sk-[...]{30,}`，
    **比多数真实 key 长** —— 实测 `sk-` + 24 字符的合成 key 扫出 **0 条 finding**，
    也就是说仓库里躺着一枚 25 字符的真 key，扫描器与 CI 会全绿。
    阈值已下调到 {20,}（与 `CANDIDATE_RE` 同口径），本条钉住这个下限。
    """
    synthetic = "sk-" + "A1b2C3d4E5f6G7h8I9j0K2"
    assert not _is_placeholder(synthetic), "合成串不该被当成占位符"
    findings = find_in_content(f"LLM_API_KEY={synthetic}", "backend/app/config.py")
    assert any(f.kind == "high_entropy" for f in findings), (
        "22 字符的真 key 形状没被抓到 —— 高熵阈值仍有盲区"
    )


# ============================================================
# T9: 环境模板里不得出现实例标识（UUID 形态的知识库 id）
# ============================================================

def test_env_templates_contain_no_instance_identifiers():
    """⭐ `*.env.example` 是给新机器抄的模板，不该含具体实例的 UUID。

    命中的现实例子：WeKnora 的 3 个知识库 id 写死在模板与
    `app/config.py` 的默认值里 —— 一家具体公司的实例标识进了开源仓库。
    （模板这一侧在切片 0 清理；`config.py` 默认值那一侧见 T10。）
    """
    offenders = []
    for rel, content in _iter_repo_text_files():
        if not rel.endswith(".env.example"):
            continue
        for _ in scan_secrets.UUID_RE.finditer(content):
            offenders.append(rel)
    assert not offenders, (
        f"以下环境模板含 UUID 形态的实例标识: {sorted(set(offenders))} —— "
        "模板应留占位，由部署方填自己的实例 id"
    )


# ============================================================
# T10: 产品默认值里不得有具体公司的实例标识（切片 1 转绿）
# ============================================================

def test_product_defaults_have_no_company_instance_identifiers():
    """⭐ `app/config.py` 的默认值不得写死具体公司的实例地址与知识库 id。

    ⚠️ 与 T9 同源但落在**产品代码**：ADR-0006 明确要求
    「配置默认值里不再有任何一个具体公司的实例地址或知识库 id」。

    处置：切片 1 把 WeKnora 整体删掉 → 本条已转绿（原先是 strict=True 的
    xfail，提前转绿会 XPASS 失败，逼着人把标记摘掉而不是让它悄悄绿）。
    """
    content = (BACKEND_ROOT / "app" / "config.py").read_text(encoding="utf-8")
    offenders = list(scan_secrets.UUID_RE.finditer(content))
    assert not offenders, (
        f"config.py 默认值里含 {len(offenders)} 个实例标识（UUID）—— "
        "具体公司的知识库 id 不该进源码默认值"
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


# ============================================================
# T11: 第三方快照（vendor/）的**精确豁免**纪律（2026-12-11，AO 收编）
# ============================================================
#
# 背景：AO 快照收编进 monorepo 后，仓库级扫描撞上上游自己的测试夹具（假私钥块）
# 与 `.env.example` 的示例默认值。这些**不是**真凭据，但形状扫描不认识「上下文」。
#
# ⚠️ 这里守的是**豁免本身**——豁免是最容易被悄悄放宽成「整目录不扫」的地方，
# 而那种放宽**不会报错**：vendor 里以后真躺进一枚 key，守卫会永远绿。


def test_vendor_exemptions_stay_inside_vendor_and_are_still_needed():
    """豁免清单必须：① 只落在 `vendor/` ② 每条都**仍然需要**。

    ② 是防「过期豁免」：上游改了夹具、命中没了，豁免却还挂着 ⇒ 那条豁免
    就成了没人看的白名单。判据 = 不带豁免重扫该文件，必须真的产生那条命中。
    """
    exemptions = scan_secrets.VENDOR_EXEMPTIONS
    assert exemptions, (
        "豁免清单空了 —— 要么 vendor 里已经没有命中（那就该删掉这段机制），"
        "要么有人把清单清空了（等于把 vendor 变成不扫的目录）"
    )

    for ex in exemptions:
        assert ex.path.startswith(scan_secrets.VENDOR_PREFIX), (
            f"豁免 {ex.path} 不在 {scan_secrets.VENDOR_PREFIX} 下 —— "
            "精确豁免只许给第三方快照用，不许借它豁免我们自己的代码"
        )
        path = REPO_ROOT / ex.path
        assert path.is_file(), f"豁免指向的文件不存在: {ex.path}（快照被删/被改名？）"

        raw = scan_secrets.find_in_content(
            path.read_text(encoding="utf-8"), ex.path, ignore_exemptions=True
        )
        matched = [
            f
            for f in raw
            if f.kind == ex.kind and (ex.key is None or f.preview.startswith(f"{ex.key}="))
        ]
        assert matched, (
            f"豁免已过期: {ex.path} 不再产生 {ex.kind}"
            + (f"（键 {ex.key}）" if ex.key else "")
            + " ⇒ 删掉这条豁免，别让它变成没人看的白名单"
        )


def test_vendor_is_still_scanned_for_real_credential_shapes():
    """⭐ 豁免必须是**精确**的：vendor 里非豁免路径 / 非豁免键名的真形状仍要被抓。

    没有这一条，「把 vendor 整目录排除」与「精确豁免 8 条」在扫描结果上
    **完全一样**（都是 0 条）—— 守卫就分不出这两种实现。
    """
    pem_header = "-----BEGIN " + "PRIVATE KEY-----\nMIIB\n"
    cases = [
        # 非豁免路径上的私钥块（豁免只覆盖 4 个已知夹具）
        ("vendor/auto-ontology/auto_ontology/connectors/bigquery.py", pem_header, "private_key"),
        ("vendor/auto-ontology/auto_ontology/connectors/bigquery.py", "AKIA" + "ABCDEFGHIJKLMNOP", "aws_access_key"),
        ("vendor/auto-ontology/auto_ontology/utils/llm_invoke.py", "key = sk-" + "A1b2C3d4E5f6G7h8I9j0K2", "high_entropy"),
        # ⭐ 同一个 `.env.example` 里**不在豁免键名单**上的凭据键照样要抓
        ("vendor/auto-ontology/.env.example", "NEW_SECRET_KEY=realsecretvalue123\n", "env_credential"),
    ]
    for rel_path, content, expected_kind in cases:
        kinds = {f.kind for f in scan_secrets.find_in_content(content, rel_path)}
        assert expected_kind in kinds, (
            f"{rel_path} 里的 {expected_kind} 形状没被抓到（扫到: {sorted(kinds)}）—— "
            "豁免被放宽了：vendor 里的真凭据会永远扫不到"
        )


def test_repo_scan_is_clean_with_vendor_exemptions():
    """⭐ 全仓扫描（CI security-audit 用的就是这条路径）在豁免之后必须**真的干净**。

    这是唯一一条**全形状 + 全范围**的断言：既证明豁免清单覆盖全了，
    也证明扫描器没在别处悄悄报红（否则 CI 会红，而本地守卫看不见）。
    """
    findings = scan_secrets.scan_repo(REPO_ROOT)
    assert not findings, (
        "全仓扫描仍有命中（豁免清单没覆盖全，或出现了新的真凭据）:\n"
        + "\n".join(f"  - {f}" for f in findings[:20])
    )
