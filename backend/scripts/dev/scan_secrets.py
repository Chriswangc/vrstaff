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
HIGH_ENTROPY_RE = re.compile(r"sk-[A-Za-z0-9_-]{30,}")

#: 其它高价值凭据形状（各自都有明确的占位符约定，不产生假阳性）
EXTRA_SHAPES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
)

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


def fingerprint(text: str) -> str:
    """文本的 SHA-256 指纹（十六进制）。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def is_placeholder(token: str) -> bool:
    """这个 token 是不是明确的占位符/桩。"""
    low = token.lower()
    return any(marker in low for marker in FAKE_MARKERS)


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


def find_in_content(content: str, rel_path: str) -> list[Finding]:
    """在单份内容里找可疑字符串。"""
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

    return findings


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
