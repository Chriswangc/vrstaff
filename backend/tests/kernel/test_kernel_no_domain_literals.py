"""
================================================================
守卫: 产品代码里**零领域字面量**（换垂类不改代码）
================================================================
背景(规约决策 45, 用户故事 45, ADR-0006):
    "作为开发者，我想产品代码里没有领域字面量（守卫扫描），
     这样「换域不改代码」不会回潮。"

为什么这条必须是守卫:
    "换域不改代码"是这次重构**全部价值**的来源 ——
    而它退化的方式是**不知不觉**的：
    有人为了修一个 bug，在内核里写了一句"如果问题里提到工单就转给工单中心"。
    这行代码在 IT 域完全正常，在 HR 域就是错的，而且**没有任何报错**。

本守卫扫描:
    · `app/kernel/**`   —— 单 agent 内核（必须完全领域无关）
    · `app/packs/**`    —— 领域包**契约层**（不含 it_support 包本身）

⭐ 扫描口径只认**产品/垂类特有的字面量**（产品名、系统名、组名、热线号码…），
   不认"热线""工单"这类**结构性词** ——
   后者在契约层里指的是"包里声明的那个字段"，是领域无关的。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

_APP_DIR = BACKEND_ROOT / "app"

#: 扫描目录（相对 `app/`）。
SCAN_DIRS = ("kernel", "packs")

#: ⭐ 领域字面量黑名单（**产品/垂类特有**的措辞）。
#:
#: ⚠️ 刻意**不含**"热线""工单""错误码"这类结构性词：
#:   契约层里它们指的是"包里声明的那个字段"，换个领域照样成立。
#:   把结构性词也塞进黑名单 ⇒ 守卫会因为正常代码而红 ⇒ 守卫被改松 ⇒ 守不住。
FORBIDDEN_LITERALS = [
    "支付网关",
    "订单中心",
    "VPN",
    "告警规则",
    "IT 服务台",
    "工单中心",
    "DBA",
    "工单时效",
    "P1 紧急",
    "运维主管",
    "内部系统信息",
    "6000",
]


def _scan_files() -> list[Path]:
    out: list[Path] = []
    for d in SCAN_DIRS:
        base = _APP_DIR / d
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix not in {".py", ".json", ".yaml", ".yml"}:
                continue
            # ⭐ 领域包**自己**当然含领域字面量（那就是它的内容）
            if "it_support" in path.parts:
                continue
            out.append(path)
    return out


def test_no_domain_literals_in_product_code():
    hits: list[str] = []
    for path in _scan_files():
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(_APP_DIR).as_posix()
        for word in FORBIDDEN_LITERALS:
            if word in text:
                line_no = next(
                    (i + 1 for i, line in enumerate(text.splitlines()) if word in line),
                    0,
                )
                hits.append(f"{rel}:{line_no} 含领域字面量 {word!r}")
    assert not hits, (
        "产品代码里出现了领域字面量 —— 换垂类就得改代码:\n  " + "\n  ".join(hits)
    )


def test_scan_is_not_empty():
    """防空转：扫描范围不能是空的（否则守卫恒绿）。"""
    files = _scan_files()
    assert len(files) >= 5, f"只扫到 {len(files)} 个文件 —— 扫描范围可能写错了"
    assert any("kernel" in f.parts for f in files), "内核目录没被扫到"


def test_blacklist_is_not_trivially_empty():
    assert len(FORBIDDEN_LITERALS) >= 8, "黑名单太短，守卫守不住东西"
