"""
================================================================
守卫: 领域包的 **欢迎语 / 推荐问题**契约
================================================================
背景(切片 1 收尾):
    `tests/test_domain_profile.py` 随 599 行 Python 画像一起退役,
    但其中**两条性质是活的** —— 它们守的是"用户第一眼看到的东西",
    与画像的实现形态无关:

      ① 欢迎标题/描述不许是空白;
      ② 推荐问题**不许塌成单一场景**（曾经的空态 4 条里 3 条是"故障排查"）。

    ② 的症状特别阴险: 它不报错, 只会被当成口味问题 ——
    于是空态慢慢变成"故障排查助手", 而没人发现。

    ⇒ 这里把这两条接到**新家**（领域包 `packs/<id>/pack.yaml` 的
    `welcome` 段），断言强度与旧用例逐条一致。

为什么是守卫而不是"看一眼":
    推荐词是包声明的内容, 改包的人不会去看 Python 画像的测试 ——
    守卫必须跟着**声明的真相源**走。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _pack():
    """仓库里那个真实包（it_support）。"""
    from app.packs.runtime import get_active_pack

    return get_active_pack()


# ========== ① 欢迎字段不许空白 ==========


def test_welcome_fields_are_not_blank():
    pack = _pack()
    assert pack.welcome_title.strip(), "欢迎标题是空白 —— 空态第一眼就是空的"
    assert pack.welcome_description.strip(), "欢迎描述是空白 —— 空态第一眼就是空的"


# ========== ② 推荐问题不许塌成单一场景 ==========


def _questions(pack) -> list[str]:
    return list(pack.suggested_questions or [])


def test_suggested_questions_are_not_duplicated():
    pack = _pack()
    questions = _questions(pack)
    assert questions, "包里没有声明任何推荐问题 —— 空态就没有可点的东西"
    assert len(questions) == len(set(questions)), f"推荐词重复: {questions}"


def test_suggested_questions_are_not_all_one_flavour():
    """⚠️ 回归守卫: 曾经的空态 4 条推荐里 3 条是"故障排查"。

    判据: **故障类最多占一条**（it_support 共 3 条）。
    为什么不是"每类一条"（旧口径）—— 新架构没有"意图"概念，
    包里只有一串推荐词 ⇒ 分类靠关键字判断，且不再按业务 agent 分类。
    """
    pack = _pack()
    questions = _questions(pack)
    fault_like = [q for q in questions if "故障" in q or "报错" in q]
    assert len(fault_like) <= 1, (
        f"故障类推荐词占了 {len(fault_like)}/{len(questions)} 条 —— "
        f"空态又变成了'故障排查助手'：{questions}"
    )
