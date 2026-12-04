"""
================================================================
模块名: app/tasks/trigger_filter.py
作用: Trigger 两级过滤的**第一级** —— HMAC 验签 + 程序规则预筛, 全纯函数
      （specs/super-agent-alignment-spec.md §4）。
级别: Super-agent 架构对齐 批次 3
对应 SPEC: specs/super-agent-alignment-spec.md
对应测试: tests/tasks/test_trigger_filter.py

设计思路:
  1. 为什么第一级是纯函数、同步、零 LLM?
     → webhook 调用方不该承担 LLM 延迟(秒级), 且规则可判的部分必须
       在 LLM 之前把量打下去 —— "两级过滤"的全部意义就是第一级便宜、
       确定性、能把明显不该建任务的消息挡掉, 第二级(LLM)只看第一级
       放行的小部分。纯函数也意味着守卫可以逐规则全覆盖。
  2. 为什么验签的三态是 verified / invalid / unverified?
     → "验过"与"没验"必须可区分, "验了但不对"更要拒绝。⭐ 缺 secret 的
       source 如实降级为 unverified 并继续(在响应体声明), **不假装验过**
       —— 白名单必须诚实的同款纪律: 边界承诺做不到的能力比不做更糟。
  3. 为什么黑名单词判定放在员工存在性之后?
     → 规则顺序决定响应里报出的原因; 最结构化的失败(员工不存在)最便宜
       也最好诊断, 放最前。顺序本身也是契约, 守卫钉住。

LangChain/LangGraph 抽象映射: 无 —— 本模块不感知图与 LLM。
运行方式: python -m app.tasks.trigger_filter   (自检)
================================================================
"""

from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass

#: 明显噪音词命中 → 预筛拒绝。演示档的最小集合; 词表是**封闭常量**,
#: 想扩充走 config 而不是在代码里散落(与 ALLOWED_SHELL_COMMANDS 同款思路)。
SPAM_MARKERS: tuple[str, ...] = ("广告", "中奖", "加微信", "点击链接领取")

#: webhook 签名头
SIGNATURE_HEADER = "X-Signature"

#: 验签结论三态
VERIFIED = "verified"
INVALID = "invalid"
UNVERIFIED = "unverified"


def trigger_secret(source: str) -> str | None:
    """source 对应的 HMAC secret。约定: 环境变量 TRIGGER_SECRET_{SOURCE 大写}。

    演示档的最简实现; 生产可改为从 extensions.config["env"] 读取 ——
    读取点收敛在本函数, 换存储只动这一处。
    """
    return os.environ.get(f"TRIGGER_SECRET_{source.upper()}")


def verify_signature(*, secret: str | None, body: bytes, signature: str | None) -> str:
    """HMAC-SHA256(hex) 验签。三态: verified / invalid / unverified。

    - secret 未配置 → unverified(**不拒绝** —— 如实声明, 调用方与审计
      都知道这条没验过; 拒绝会让"还没配 secret"变成"整个通道不可用")。
    - secret 已配置但签名缺失/不匹配 → invalid(**拒绝**)。
    """
    if not secret:
        return UNVERIFIED
    if not signature:
        return INVALID
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    # compare_digest 防时序侧信道; 大小写都认(hex 约定小写, 但不因大写拒)
    if hmac.compare_digest(expected, signature.strip().lower()):
        return VERIFIED
    return INVALID


@dataclass(frozen=True)
class PrefilterResult:
    """预筛结论。verdict ∈ passed | rejected; reason 可回溯到具体规则。"""

    verdict: str
    reason: str


def prefilter_trigger(
    *,
    employee_id: str,
    title: str,
    goal: str,
    known_employees: set[str],
    duplicate: bool,
    spam_markers: tuple[str, ...] = SPAM_MARKERS,
) -> PrefilterResult:
    """程序规则预筛(第一级)。规则顺序即诊断顺序, 守卫逐条钉住:

    R1 员工必须已注册(结构化失败, 最便宜, 放最前)
    R2 标题非空(webhook 层 min_length=1 兜空串, 这里防御 goal 全空)
    R3 目标或标题至少有一句可执行的话(两个都空 = 没法派活)
    R4 黑名单噪音词命中(命中标题或目标任一)
    R5 同一 (source, event_id) 已在收件箱 → 重复投递, 拒收不新建
    """
    if employee_id not in known_employees:
        return PrefilterResult("rejected", f"未注册的员工: {employee_id}")
    if not (title or "").strip():
        return PrefilterResult("rejected", "标题为空")
    if not ((goal or "").strip() or (title or "").strip()):
        return PrefilterResult("rejected", "目标与标题均为空, 无法派活")
    blob = f"{title or ''}{goal or ''}"
    for marker in spam_markers:
        if marker in blob:
            return PrefilterResult("rejected", f"命中噪音词: {marker}")
    if duplicate:
        return PrefilterResult("rejected", "重复事件(同一 source+event_id 已在收件箱)")
    return PrefilterResult("passed", "预筛通过")


if __name__ == "__main__":  # pragma: no cover - 手工自检
    problems: list[str] = []
    ok = prefilter_trigger(
        employee_id="it_support",
        title="t",
        goal="g",
        known_employees={"it_support"},
        duplicate=False,
    )
    if ok.verdict != "passed":
        problems.append(f"正常应 passed, 实际 {ok}")
    r = prefilter_trigger(
        employee_id="nobody",
        title="t",
        goal="g",
        known_employees={"it_support"},
        duplicate=False,
    )
    if r.verdict != "rejected" or "员工" not in r.reason:
        problems.append(f"未注册员工应 rejected, 实际 {r}")
    r = prefilter_trigger(
        employee_id="it_support",
        title="中奖了",
        goal="g",
        known_employees={"it_support"},
        duplicate=False,
    )
    if r.verdict != "rejected" or "噪音" not in r.reason:
        problems.append(f"噪音词应 rejected, 实际 {r}")
    s = verify_signature(secret="k", body=b"x", signature=None)
    if s != INVALID:
        problems.append(f"缺签名应 invalid, 实际 {s}")
    s = verify_signature(secret=None, body=b"x", signature="deadbeef")
    if s != UNVERIFIED:
        problems.append(f"缺 secret 应 unverified, 实际 {s}")

    if problems:
        import sys

        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print("OK: trigger 预筛与验签 全部通过")
