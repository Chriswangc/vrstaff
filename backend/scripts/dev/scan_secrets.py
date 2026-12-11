#!/usr/bin/env python
"""Secret scanner — 密钥检测的**单一真相源**。

两个消费者：

  · ``backend/tests/test_config_security.py`` —— 权威守卫（额外自带"能红"自证）
  · ``.github/workflows/ci.yml`` 的 security-audit 步骤 —— 无依赖的快速预检

⭐ 为什么抽成独立脚本（2026-10-22，批次 7-D / E-3）
---------------------------------------------------
CI 里的密钥扫描原来是一行 shell grep：

    grep -rE "sk-(test-[A-Za-z0-9_-]{20,}|WNAfIk)" backend/app backend/.env.example

两个**结构性**缺陷：

  ① 路径太窄 —— 只扫 ``backend/app`` 与 ``backend/.env.example``。
     实测那枚真实泄露的 Key 躺在 ``deliverables/engineering-assurance/
     review_results.json`` 里，**完全不在扫描范围内**。
  ② 形状太窄 —— 唯一能匹配真 Key 的分支是硬编码字面量 ``WNAfIk``
     （只认那一枚）。换一枚新泄露的 Key，压根匹配不上。

而且"两套实现"必然漂移：CI 的 grep 与本地守卫各写各的，规则一改就不同步。
所以这里只留**一份实现**，守卫与 CI 都调它。

⭐ 扫描范围 = git 跟踪文件集合
------------------------------
"仓库里有什么"的准确定义是 **git 会把它提交进去的文件**：
``git ls-files --cached --others --exclude-standard``。

直接遍历文件系统会扫到一堆**根本不属于仓库**的东西：

  · ``backend/.env`` —— 本来就该放真 Key（gitignored）
  · ``.mimosa/`` / ``.review/`` / ``.workbuddy/`` —— 外部工具会话状态，
    仓库自己的 .gitignore 已声明"非项目代码"，但目录里躺着工具 token
  · ``node_modules/`` / 各种缓存 —— 慢且无意义

范围收敛不是"削弱守卫"：它把守卫从"扫一堆无关目录"变成"扫该扫的东西"，
真阳性（真 Key 混进提交）反而不再被噪声淹没。

本脚本**只用标准库** —— CI 的 security-audit job 不装后端依赖也能跑。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

if __package__ in (None, ""):
    # ⭐ 直接以脚本方式运行(CI 就是这么调的: python backend/scripts/dev/scan_secrets.py)
    #   时 sys.path[0] 是脚本自己的目录, 兄弟模块 import 不到。
    #   把 backend/ 加进去, 就能与"被当模块导入"时用同一句 import。
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.dev.repo_files import git_tracked_files  # noqa: E402

#: 仓库根 = backend/scripts/dev/scan_secrets.py 的上溯 3 层
REPO_ROOT = Path(__file__).resolve().parents[3]


#: 那枚真实泄露 Key 的 **SHA-256 指纹**（不可逆；仓库里不再存明文）
LEAKED_KEY_FINGERPRINTS = frozenset(
    {
        "7a5ddc5f387039c17142bcce81c19a6692769587be9524fbba61328b42a0bf79",
    }
)

#: key 形状候选（用于按指纹"认人"）
CANDIDATE_RE = re.compile(r"sk-[A-Za-z0-9]{20,}")

#: 通用高熵 sk- 模式（防止任何**新的**真实 Key 通过）
#:
#: ⭐ 2026-12-05（切片 0）：阈值从 {30,} 降到 {20,} —— **原阈值比多数真实 key 长**。
#:    实测：`sk-` + 24 字符的合成 key 形状串扫出 **0 条 finding**，
#:    也就是一枚 25 字符的真 key 躺在仓库里时，扫描器与 CI 会全绿。
#:    现在与 `CANDIDATE_RE` 同口径（20+）；假阳性由 `is_placeholder` 兜
#:    （test/fake/dummy/your/placeholder/... 一律不算）。
#:
#: ⭐ 前置的负向断言同样重要：`(?<![A-Za-z0-9_-])` 要求 `sk-` 前面不是
#:    标识符字符 —— 否则 **CSS 类名 `task-degradation`** 里的 "sk-degradati…"
#:    会被当成 key（实测降阈值后立刻炸出 5 条误报）。
HIGH_ENTROPY_RE = re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{20,}")

#: 其它高价值凭据形状（各自都有明确的占位符约定，不产生假阳性）
EXTRA_SHAPES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
)

#: ⭐ 环境模板（`*.env.example`）—— 允许出现**键名**，不允许出现真实值。
#:
#: 为什么模板要单独一条规则（2026-12-05, 切片 0）：
#: 形状扫描认的是"值的形状"，而**形状会变**（T8 的洞）。
#: 但"这是个凭据键"是**结构事实**，与长度无关：
#: 模板里的 `*_API_KEY=` 后面跟的东西，只要不是占位符，就是真凭据。
#: 同理，模板里不该出现 UUID 形态的**实例标识**（具体公司的知识库 id）。
ENV_TEMPLATE_SUFFIX = ".env.example"

#: 凭据型键名（KEY / SECRET / PASSWORD / TOKEN / CREDENTIAL）
#:
#: ⭐ 凭据词必须是键名的**最后一个词**：`(?:^|_)(KEY|...)$`。
#:    - 否则 `LLM_MAX_TOKENS`（数字设置，不是凭据）会被误判成凭据键 ——
#:      实测降阈值时它就是第一条误报；复数形式（`TOKENS`）同样不算。
#:    - ⚠️ 用 **search** 不用 match：`(?:^|_)` 只允许 `_KEY` 出现在键名**末尾**，
#:      而 `match` 从头锚定 → `LLM_API_KEY` 会被判为不匹配（实测踩过）。
CREDENTIAL_KEY_RE = re.compile(
    r"(?:^|_)(?:KEY|SECRET|PASSWORD|TOKEN|CREDENTIAL)$",
    re.IGNORECASE,
)

#: UUID 形态（知识库 / 实例标识）
UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)

#: 模板里的一行赋值
ENV_ASSIGN_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*=\s*(.*)$")

#: 明确的假 key 标记（命中任一即视为占位/桩，不算泄露）
FAKE_MARKERS = (
    "test",
    "fake",
    "dummy",
    "placeholder",
    "probe",
    "example",
    "your",
    "xxxx",
    "notreal",
    "changeme",
    "please-change",
)

#: 二进制/大文件后缀（扫了也没意义，而且会拖慢扫描）
SKIP_SUFFIXES = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".pdf",
        ".zip",
        ".gz",
        ".tar",
        ".whl",
        ".pkl",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".exe",
        ".dll",
        ".so",
        ".woff",
        ".woff2",
        ".ttf",
        ".mp4",
        ".mp3",
        ".pyc",
    }
)

#: 单文件大小上限（超过就不扫：大概率是模型/数据，不是源码）
MAX_FILE_BYTES = 2 * 1024 * 1024


class Finding(NamedTuple):
    """一条可疑发现。"""

    kind: str  # known_leak | high_entropy | private_key | aws_access_key | ...
    path: str  # 仓库相对路径（posix 分隔符）
    preview: str  # token 前缀（不泄露完整内容）

    def __str__(self) -> str:
        return f"{self.kind}: {self.path}: {self.preview}..."


class Exemption(NamedTuple):
    """一条**精确**豁免：(路径, 形状, 键名)。"""

    path: str  # 仓库相对路径（posix 分隔符）
    kind: str  # Finding.kind
    key: str | None  # `env_credential` 的键名；形状类为 None（= 该文件该形状整条豁免）
    reason: str  # 为什么它是假值（写给后来人看，不写值本身）


#: ⭐ 第三方快照（`vendor/`）里**已人工核实为假值**的命中 —— 精确豁免清单。
#:
#: 背景（2026-12-11，AO 快照收编进 monorepo）：本扫描器的范围是「git 会提交的文件」，
#: 第三方快照一进来就会撞上**上游自己的测试夹具 / 示例默认值**。这些不是真凭据，
#: 但形状扫描不认识「上下文」⇒ 只能**精确**豁免。
#:
#: ⚠️ **不许**把 `vendor/` 整目录排除：那等于以后 vendor 里的真凭据永远扫不到。
#: 三条纪律由 `tests/test_config_security.py` 钉住（探针 `probe_secret_scan_vendor_red.py`）：
#:   ① 豁免只许落在 `vendor/` 下 —— 不许借它豁免我们自己的代码；
#:   ② 每条豁免必须**仍然需要**（该文件确实还产生这条命中）⇒ 过期即红，强制清理；
#:   ③ 豁免是 (路径, 形状, 键名) 三元组 —— `.env.example` 按**键名**豁免，
#:      同一文件里新增的其它凭据键照样会被抓。
#:
#: ⚠️ 升级 AO 快照后**必须**重跑 `python backend/scripts/dev/scan_secrets.py`：
#: 上游新增的夹具会变成新的命中（要么加豁免并写明理由，要么它就是真凭据）。
VENDOR_EXEMPTIONS: tuple[Exemption, ...] = (
    # —— 上游测试夹具 / UI 占位串里的假私钥块（body 是 `abc+/=` / `secret` 这类桩）——
    Exemption(
        "vendor/auto-ontology/auto_ontology/connectors/tests/test_bigquery.py",
        "private_key",
        None,
        "上游 BigQuery 连接器测试夹具里的假私钥块",
    ),
    Exemption(
        "vendor/auto-ontology/auto_ontology/connectors/tests/test_connection_string_factory.py",
        "private_key",
        None,
        "上游连接串工厂测试里的假私钥块",
    ),
    Exemption(
        "vendor/auto-ontology/auto_ontology/server/connections/tests/test_service.py",
        "private_key",
        None,
        "上游连接服务测试里的假私钥块",
    ),
    Exemption(
        "vendor/auto-ontology/frontend/enums/connection.ts",
        "private_key",
        None,
        "上游前端表单的私钥**占位提示**（placeholder，不是值）",
    ),
    # —— 上游 `.env.example` 的示例默认值（**弱默认值**，不是真凭据）——
    # ⚠️ 它们有实际风险：`./start.sh ontology` 会把 .env.example 复制成真 .env 并继续启动
    #   ⇒ 不逐项替换就会带着公开的弱密钥跑起来。风险已记在台账 §2.54(4) 与
    #   `docker/ontology/README.md`；这里豁免的只是「扫描器别把它当泄露」，不是「它安全」。
    Exemption(
        "vendor/auto-ontology/.env.example",
        "env_credential",
        "POSTGRES_PASSWORD",
        "上游示例默认值（change-me 形态）",
    ),
    Exemption(
        "vendor/auto-ontology/.env.example",
        "env_credential",
        "PGADMIN_PASSWORD",
        "上游示例默认值（change-me 形态）",
    ),
    Exemption(
        "vendor/auto-ontology/.env.example",
        "env_credential",
        "AUTO_ONTOLOGY_ADMIN_PASSWORD",
        "上游示例默认值（弱默认值，start.sh 会复制成真 .env ⇒ 见台账 §2.54(4)）",
    ),
    Exemption(
        "vendor/auto-ontology/.env.example",
        "env_credential",
        "AUTH_SECRET",
        "上游示例默认值（弱默认值，start.sh 会复制成真 .env ⇒ 见台账 §2.54(4)）",
    ),
)

#: 豁免只许落在第三方快照里（守卫会钉住这条前缀）
VENDOR_PREFIX = "vendor/"


def _is_exempt(finding: Finding) -> bool:
    """这条 finding 是否命中精确豁免清单。"""
    for ex in VENDOR_EXEMPTIONS:
        if ex.path != finding.path or ex.kind != finding.kind:
            continue
        if ex.key is None:
            return True
        # env_credential 的 preview 形如 `KEY=<redacted>`
        if finding.preview.startswith(f"{ex.key}="):
            return True
    return False


def apply_exemptions(findings: list[Finding]) -> list[Finding]:
    """滤掉精确豁免清单里的命中（其余一条不少）。"""
    return [f for f in findings if not _is_exempt(f)]


def fingerprint(text: str) -> str:
    """文本的 SHA-256 指纹（十六进制）。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def is_placeholder(token: str) -> bool:
    """这个 token 是不是明确的占位符/桩。"""
    low = token.lower()
    return any(marker in low for marker in FAKE_MARKERS)


def _is_env_template(rel_path: str) -> bool:
    """是不是环境模板文件（`*.env.example`）。"""
    return rel_path.replace(os.sep, "/").endswith(ENV_TEMPLATE_SUFFIX)


def _is_env_placeholder(value: str) -> bool:
    """模板里这个值算不算占位。

    空值 = "由启动期生成/由部署方填"，合法；
    `${VAR}` = 交环境变量，合法；
    其余按 `is_placeholder` 的词标记判（your / changeme / please-change ...）。
    """
    v = value.strip()
    if not v:
        return True
    if v.startswith("${") and v.endswith("}"):
        return True
    return is_placeholder(v)


def find_env_template_findings(content: str, rel_path: str) -> list[Finding]:
    """环境模板里的两类硬伤（只对 `*.env.example` 生效）。

    ① `env_credential`：凭据型键名赋了非空非占位值 ⇒ 真凭据进了 git；
    ② `env_instance_id`：出现 UUID 形态的实例标识 ⇒ 具体公司的知识库 id 进了 git。

    ⭐ 两条都是**结构事实**，与值的形状/长度无关 ⇒ 任何**新**的 key 或
    新的实例 id 都会被抓，而不是只抓已知的几枚。
    """
    findings: list[Finding] = []
    if not _is_env_template(rel_path):
        return findings

    for line in content.splitlines():
        match = ENV_ASSIGN_RE.match(line)
        if not match:
            continue
        key, value = match.group(1), match.group(2)
        if CREDENTIAL_KEY_RE.search(key) and not _is_env_placeholder(value):
            # 只报键名，绝不把值写进报告（报告会被提交）
            findings.append(Finding("env_credential", rel_path, f"{key}=<redacted>"))

    for _ in UUID_RE.finditer(content):
        findings.append(Finding("env_instance_id", rel_path, "uuid:<redacted>"))

    return findings


def iter_repo_files(root: Path) -> Iterator[tuple[str, str]]:
    """遍历仓库里可读文本文件，产出 (相对路径, 内容)。"""
    for rel in git_tracked_files(root):
        path = root / rel
        if path.suffix.lower() in SKIP_SUFFIXES:
            continue
        try:
            if not path.is_file():
                continue
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        yield rel.replace(os.sep, "/"), content


def find_in_content(
    content: str, rel_path: str, *, ignore_exemptions: bool = False
) -> list[Finding]:
    """在单份内容里找可疑字符串。

    ⭐ `ignore_exemptions=True` 只给**守卫自检**用（「这条豁免是否仍然需要」），
    业务与 CI 一律走默认口径（豁免生效）。
    """
    findings: list[Finding] = []
    known_leak_tokens: set[str] = set()

    for match in CANDIDATE_RE.finditer(content):
        token = match.group(0)
        if fingerprint(token) in LEAKED_KEY_FINGERPRINTS:
            known_leak_tokens.add(token)
            findings.append(Finding("known_leak", rel_path, token[:12]))

    for match in HIGH_ENTROPY_RE.finditer(content):
        token = match.group(0)
        if token in known_leak_tokens:
            continue  # 已在 known_leak 里报过，不重复
        if is_placeholder(token):
            continue
        findings.append(Finding("high_entropy", rel_path, token[:12]))

    for kind, pattern in EXTRA_SHAPES:
        for match in pattern.finditer(content):
            token = match.group(0)
            if is_placeholder(token):
                continue
            findings.append(Finding(kind, rel_path, token[:12]))

    # 环境模板的结构规则（凭据键名 / 实例标识）—— 与形状、长度无关
    findings.extend(find_env_template_findings(content, rel_path))

    if ignore_exemptions:
        return findings
    return apply_exemptions(findings)


def scan_repo(root: Path | None = None) -> list[Finding]:
    """扫描整个仓库，返回所有发现。"""
    base = Path(root) if root is not None else REPO_ROOT
    findings: list[Finding] = []
    for rel, content in iter_repo_files(base):
        findings.extend(find_in_content(content, rel))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="扫描仓库里的疑似硬编码凭据")
    parser.add_argument(
        "--root",
        default=str(REPO_ROOT),
        help="仓库根目录（默认按本脚本位置推导）",
    )
    args = parser.parse_args(argv)

    findings = scan_repo(Path(args.root))
    if not findings:
        print("OK: no secret-shaped strings found in tracked files")
        return 0
    for finding in findings:
        print(f"::error file={finding.path}::{finding.kind}: {finding.preview}...")
    print(f"FAIL: {len(findings)} suspicious string(s) found")
    return 1


if __name__ == "__main__":
    # ⭐ Windows 默认 GBK：一旦输出被重定向到文件，脚本里一个非 ASCII 字符
    #   就会 UnicodeEncodeError 崩在第一行 print，而"崩了"与"跑完了"
    #   看起来一模一样（没有报错、日志 0 字节）。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:  # pragma: no cover - 老 Python
        pass
    raise SystemExit(main())
