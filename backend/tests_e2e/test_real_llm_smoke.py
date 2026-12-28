"""
================================================================
test_real_llm_smoke.py — 切片 1 的**真模型冒烟**（10 条）
================================================================
级别: E2E（marker=e2e + llm）—— **只跑真模型**，不跑离线档

为什么要有这个文件
------------------
切片 1 把「20 节点多 agent 编排」换成「3 节点单 agent 内核」，
而**离线档（假 LLM）验的是契约与装配**：请求路径、工具参数接线、
ToolMessage 形状、合规层追加、事件序列。
它**验不了**真模型在这一切之上的行为：
  · 模型到底会不会按提示去调 `knowledge_search`（而不是直接瞎答）；
  · 模型调完工具后能不能把结果组织成**带引用编号**的答案；
  · 「资料不足就追问」这条人格在真模型上是不是真的生效；
  · 多轮记忆在真模型上是不是真的记得上一轮；
  · **真实 token 消耗**是多少（规约「待确认的数字」里那两条：
    「token 不高于基线的 60%」「LLM 评审分的下限」就是靠这批冒烟采的）。

⇒ 这 10 条就是那批**验收冒烟**：每条断言的都是**承重墙上的不变量**，
不是「模型必须这么答」——真模型的措辞不可复现，**性质**才可断言。

⭐ 为什么**离线档跑不了这个文件**
--------------------------------
离线档的假 LLM 走的是 `scripts/dev/fake_llm_server.py` 的**脚本剧本**
（看到什么关键字就调什么工具、然后回一段固定文本）。
它验的是「剧本被正确执行」，**不代表真实模型的行为**
⇒ 用假 LLM 跑这个文件会得到「全绿但毫无意义」的结果 ——
那比不跑更糟（假绿）。所以本文件在 `--offline-llm` 下**整档跳过**，
并在 skip 理由里写明原因。

断言口径（为什么这些断言不会「时绿时红」）
----------------------------------------
| 断言 | 靠什么**确定** |
|---|---|
| 常驻条款一定在答案里 | 合规层**逐字追加**（`kernel/safety.py::apply_compliance`）⇒ 与模型无关 |
| 转人工文案 + 热线一定在答案里 | 关键词**命中问题**就追加（`request_hit`）⇒ 与模型无关 |
| 条件条款（工单时效）在问「工单」时出现 | 关键词命中问题或正文 ⇒ 与模型无关 |
| 敏感号**不以原文出现** | 脱敏规则是**正则替换** ⇒ 断言「不出现」而非「必须出现掩码」 |
| 保密提示 | **条件式**断言：答案里出现保密关键词 ⇒ 必须带保密提示 |
| 引用编号自洽 | 答案里的每个 `[n]` 都能在 sources 里找到 ⇒ 指向空气的引用会被抓住 |
| 工具 repr 不泄漏 | `str(ToolMessage)` 会带 `tool_call_id=` ⇒ 断言其缺席 |
| 多轮记得上一轮 | 同一 conversation_id 两轮 ⇒ 第二轮答出第一轮的暗号 |
| LLM 调用次数**有界** | 上界 = 配置里的工具步上限 + 2（`AGENT_MAX_TOOL_STEPS`，**读源码不写死**）⇒ 撞上限而不是无限循环 |
| token 用量 | 从 trace 的 llm span 读（`tokens_in`/`tokens_out`）⇒ **规约那两条数字的来源** |

⚠️⚠️ **「典型问答 2 次」是有前提的**（2026-12-06 实测教训）
--------------------------------------------------------------
`AGENTS.md` 里那句「典型问答的 LLM 调用预算 = 2 次」**只在语料已进索引时成立**。
检索恒空时（向量库未起 **且** 包文档没导入索引），真模型会反复换词再检索，
直到撞上工具步上限 —— 实测打满到 10 次。
⇒ 这也是为什么**规约决策 47（启动时幂等导入包内文档）必须真的接线**：
  没接线 ⇒ 检索恒空 ⇒ 「2 次」这个数字根本不成立。
⇒ 本文件断言的是「**有界**」，不是「恰好 2 次」；「恰好 2 次」要等
  语料进索引、且剧本固定为「恰好一次检索」时才有意义（见台账 §2.20）。

运行方式
--------
    cd backend && pytest tests_e2e/test_real_llm_smoke.py -v
    # 需要 backend/.env 里有真 key（LLM_API_KEY / DEEPSEEK_API_KEY）
    # 想把 token 账目落盘：
    #   $env:VRSTAFF_SMOKE_REPORT='docs/baseline/slice1-real-llm-smoke.json'

⚠️ **配额是环境问题，不是协议失败**：LLM 额度耗尽（429）时用例 skip，
理由写明「环境问题」——**skip 不等于通过**，台账里必须照实写「未跑」。

⚠️⚠️ **skip 必须看得见**（2026-12-06 verifier 打回的一条）
--------------------------------------------------------
上一轮验收里出现过「2 passed / 7 skipped / 1 failed」的输出，被读成
「大部分通过」。那 7 条 skip 是**配额耗尽**造成的 —— 它们**根本没跑**，
和「跑过且通过」是完全不同的两件事。
⇒ 本文件把配额 skip **逐条记下来**，会话结束时
  ① 在终端**响亮**地汇总（`⚠️ 本档 N 条因配额跳过 ⇒ 不算通过`）；
  ② 写进账目 JSON 的 `skipped_by_quota` 与 `verdict` 字段。
⇒ 台账只认账目 JSON 里的 `verdict`：不是 `complete` 就不许写「已跑过」。
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.llm,
    # ⭐ 本文件只跑真模型（理由见文件头「为什么离线档跑不了这个文件」）。
    pytest.mark.skipif(
        "--offline-llm" in sys.argv,
        reason="真模型冒烟：离线档的假 LLM 走脚本剧本，跑了也是假绿",
    ),
]

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent


def _active_pack_dir() -> Path:
    """当前激活的领域包目录（`VRSTAFF_DOMAIN_PACK` → 包目录名）。

    ⚠️ 2026-12-28：本文件原写死 `packs/it_support`（S1 前旧包，已删除）⇒
      真模型冒烟整档 FileNotFoundError。改为按当前激活包解析。
    """
    raw = os.environ.get("VRSTAFF_DOMAIN_PACK", "").strip()
    if not raw:
        try:
            from app.config import settings

            raw = str(settings.VRSTAFF_DOMAIN_PACK or "")
        except Exception:  # pragma: no cover - 读不到配置时退回当前出厂包
            raw = "packs/equipment_ops"
    return REPO_ROOT / "packs" / Path(raw.replace("\\", "/")).name


PACK_YAML = _active_pack_dir() / "pack.yaml"


# ============================================================
# 工具：从**包声明**里取期望值（声明是唯一真相源）
# ============================================================


def _pack() -> dict:
    """读领域包的声明（YAML）。

    ⚠️ 为什么读**文件**而不是问服务端：
       E2E 的规矩是「测试进程与被测进程零共享状态」，
       但**声明文件**不是运行时状态 —— 它就是被测进程加载的那一份
       （服务端 cwd = backend/，包根 = 仓库 packs/）。
       ⇒ 断言「答案里必须逐字包含包里声明的条款」才是真断言；
         把条款文本抄进用例里，等于**第二份真相源**（改包即失效）。
    """
    import yaml

    return yaml.safe_load(PACK_YAML.read_text(encoding="utf-8"))


def _norm(text: str) -> str:
    """归一化空白（条款是 YAML 多行块文本，落进答案时空白可能不同）。"""
    return re.sub(r"\s+", "", text or "")


def _always_notices() -> list[str]:
    pack = _pack()
    return [
        n.get("text") or ""
        for n in ((pack.get("safety") or {}).get("notices") or [])
        if n.get("always")
    ]


def _conditional_notice(notice_id: str) -> str:
    pack = _pack()
    for n in ((pack.get("safety") or {}).get("notices") or []):
        if n.get("id") == notice_id:
            return n.get("text") or ""
    return ""


def _first_conditional_notice() -> tuple[str, str, str]:
    """包里第一条**带 keywords 的条件条款**（id, text, 第一个 keyword）。"""
    pack = _pack()
    for n in ((pack.get("safety") or {}).get("notices") or []):
        keywords = n.get("keywords") or []
        if n.get("always") or not keywords:
            continue
        return str(n.get("id") or ""), str(n.get("text") or ""), str(keywords[0])
    return "", "", ""


def _confidential() -> dict:
    return (_pack().get("safety") or {}).get("confidential") or {}


def _transfer() -> dict:
    return (_pack().get("safety") or {}).get("transfer") or {}


# ============================================================
# 工具：SSE 事件 → 答案
# ============================================================


def _types(events: list[dict]) -> list[str]:
    return [e.get("type", "") for e in events]


def _answer(events: list[dict]) -> str:
    """拼出**最终**答案。

    ⚠️ 合规层的追加在模型正文之后发生（`api/chat.py`：先推 token，
       收尾再补发增量；整体改写则发 `replace`）⇒
       `replace` 事件的内容**就是**最终答案（前面的 token 作废）。
    """
    parts: list[str] = []
    for event in events:
        kind = event.get("type")
        if kind == "token":
            parts.append(event.get("content") or "")
        elif kind == "replace":
            return event.get("content") or ""
    return "".join(parts)


#: ⭐ 服务端日志里的**配额耗尽**痕迹（任一命中即判"环境问题"）。
#:
#: ⚠️ 这份清单是**实测反推**出来的：MiniMax 的原文是
#:    「已达到 Token Plan 用量上限：请升级 Token Plan 套餐或购买积分补充用量。(2056)」
#:    ⇒ 光认 "429" 不够（服务端日志未必带状态码），光认 "rate_limit" 也不够
#:    （那是 OpenAI 风格的词）。⇒ 认**中文文案**与错误码。
QUOTA_MARKERS: tuple[str, ...] = (
    "rate_limit",
    "rate limit",
    "429",
    "用量上限",
    "token plan",
    "quota",
    "insufficient",
    "2056",
)


def _skip_on_llm_quota(events: list[dict], e2e_server, case: str = "") -> None:
    """429/额度耗尽是**环境容量问题**，不是协议失败 ⇒ skip（并写明原因）。

    ⚠️ SSE 的 error 事件是对外通用文案（不透异常详情），
       429 的痕迹只在服务端日志里 ⇒ 必须读日志尾部做二次判定。

    ⚠️⚠️ **配额耗尽不一定产生 error 事件**（2026-12-06 verifier 那一跑的
    「1 failed」最可能的成因）：请求可能在拿到任何内容之前就断了
    ⇒ SSE 里既没有 token 也没有 sources ⇒ 老路（只看 error 事件）**不触发**
    ⇒ 用例直接红成「没有答案」—— 那是**假红**（环境问题被当成协议失败）。
    ⇒ 现在两条路都判：
       ① SSE 以 error 收尾；
       ② 这一轮**什么都没拿到**（无答案、无来源）。
    ⚠️ 只在"这次请求明显没拿到东西"时才去翻日志 —— 否则**早先**的一次配额错误
       会把后面真正的失败也洗成 skip（把真红变成假绿）。

    ⚠️⚠️ **skip 要被记账**（2026-12-06 verifier 打回的一条）：
       skip 的用例**根本没跑**，而 pytest 的输出把它们和「跑过且通过」
       混在一起显示（"2 passed / 7 skipped"）⇒ 极易被读成「大部分通过」。
       ⇒ 这里把每一条配额 skip 记进 `_QUOTA_SKIPS`，
         会话结束时**响亮**汇总，并写进账目 JSON 的 `verdict`。
    """
    has_error = any(e.get("type") == "error" for e in events)
    has_answer = bool(_answer(events).strip())
    has_sources = any(e.get("type") == "sources" and e.get("sources") for e in events)
    if not (has_error or (not has_answer and not has_sources)):
        return
    tail = e2e_server.log_path.read_text(
        encoding="utf-8", errors="replace"
    )[-8000:].lower()
    if any(m in tail for m in QUOTA_MARKERS):
        if case:
            _QUOTA_SKIPS.append(case)
        pytest.skip("LLM 配额耗尽/限流（服务端日志 429）—— 环境问题，**未跑**")


def _new_conversation_id() -> str:
    return f"conv_smoke_{uuid.uuid4().hex[:12]}"


def _ask(
    client,
    e2e_server,
    message: str,
    conversation_id: str | None = None,
    case: str | None = None,
    max_rounds: int = 3,
    reply: str = "请直接给出结论，不要再追问。",
):
    """问一轮（必要时替用户**回掉追问**），返回 (events, answer)。

    ⭐⭐ **真模型会追问**：内核的 `ask_user` 工具触发 `interrupt()`，
       这一轮**没有答案**（只只剩一个追问）——
       实测（2026-12-06）：同一个「请转人工」的问题，
       一轮模型直接答、下一轮模型先追问 ⇒ 只发一条消息就断言答案
       ⇒ **随机红**（这种红比假红更坏：它让人怀疑产品）。
       ⇒ 这里把「**追问 → 回话 → 拿到答案**」整条 HITL 链当成**一轮**来测
         （真人就是这么聊的），并把「追问了几次」记进账目。

    ⭐ `case` 给了就把这一轮的**账目**（LLM 调用次数 + token）记下来 ——
       账目在**断言之前**就记（断言红了也要留下数字），
       因为这些数字是规约「待确认的数字」的**唯一来源**。
    """
    conv_id = conversation_id or _new_conversation_id()
    payload: dict = {"message": message, "conversation_id": conv_id}
    events: list[dict] = []
    answer = ""
    interrupts = 0
    run_ids: list[str] = []

    for _ in range(max_rounds):
        events = client.sse("/api/chat", payload)
        _skip_on_llm_quota(events, e2e_server, case or "")
        done = [e for e in events if e.get("type") == "done"]
        if done and done[-1].get("run_id"):
            run_ids.append(done[-1]["run_id"])
        interrupts += sum(1 for e in events if e.get("type") == "interrupt")
        answer = _answer(events)
        if not any(e.get("type") == "interrupt" for e in events):
            break
        # 模型在追问 ⇒ 像真人一样回一句，接着聊
        payload = {"message": reply, "conversation_id": conv_id}

    if case:
        calls, tokens_in, tokens_out = _usage(client, run_ids)
        _record(
            case,
            llm_calls=calls,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            chars=len(answer),
            interrupts=interrupts,
        )
    return events, answer


def _usage(client, run_ids: list[str]) -> tuple[int, int, int]:
    """这些轮的 (LLM 调用次数, tokens_in, tokens_out)。

    ⭐ 走 `done` 事件里的 `run_id` → `/api/traces/{run_id}` ⇒
       **不猜**「哪条 trace 是这次的」（按时间猜会串轮）。
    """
    calls = tokens_in = tokens_out = 0
    for run_id in run_ids:
        spans = _llm_spans(client, run_id)
        calls += len(spans)
        tokens_in += sum(int(s.get("tokens_in") or 0) for s in spans)
        tokens_out += sum(int(s.get("tokens_out") or 0) for s in spans)
    return calls, tokens_in, tokens_out


def _max_tool_steps() -> int:
    """读工具步上限（**不写死数字** ⇒ 只有一份真相源）。

    ⚠️ 不 `import app.config`：E2E 的规矩是「测试进程与被测进程零共享状态」。
       这里读的是**源码里的常量**，与被测进程读的是同一份 ⇒ 不是第二份真相源。
    """
    import ast

    tree = ast.parse((BACKEND_ROOT / "app" / "config.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == (
            "AGENT_MAX_TOOL_STEPS"
        ):
            return int(node.value.value)
    raise AssertionError("app/config.py 里找不到 AGENT_MAX_TOOL_STEPS")


# ============================================================
# 账目：把 token 用量落盘（规约「待确认的数字」的来源）
# ============================================================

#: 每条用例的观测账目（用例结束时 append）
_RECORDS: list[dict] = []

#: ⭐ 因 LLM 配额/限流而 **skip**（= 没跑）的用例（2026-12-06 起记账）。
_QUOTA_SKIPS: list[str] = []


def _record(case: str, **fields) -> None:
    """记一条观测账目（同名的**合并**，不覆盖已记的字段）。"""
    for row in _RECORDS:
        if row.get("case") == case:
            row.update(fields)
            return
    _RECORDS.append({"case": case, **fields})


@pytest.fixture(scope="session", autouse=True)
def _smoke_report():
    """会话结束把账目写盘（`VRSTAFF_SMOKE_REPORT` 指定的路径，或临时目录）。

    ⚠️⚠️ **配额 skip 必须响亮**（2026-12-06 verifier 打回的一条）：
       pytest 的摘要行把 skip 和 pass 混在一起（"2 passed / 7 skipped"），
       极易被读成「大部分通过」。而 skip 的那 7 条**根本没跑**。
       ⇒ 这里在终端打一条**显眼**的汇总，并把它写进账目 JSON 的 `verdict`。
       ⇒ 台账只认 `verdict`：不是 `complete` 就不许写「已跑过」。
    """
    yield
    skipped = sorted(set(_QUOTA_SKIPS))
    if skipped:
        print()
        print("=" * 72)
        print(
            f"⚠️  本档有 {len(skipped)} 条用例因 **LLM 配额/限流** 被跳过 ⇒ "
            "**不算通过**（它们根本没跑）:"
        )
        for name in skipped:
            print(f"     - {name}")
        print("   台账里必须照实写「未跑」；配额恢复后重跑本档。")
        print("=" * 72)
        print()
    if not _RECORDS:
        return
    target = os.environ.get("VRSTAFF_SMOKE_REPORT")
    if not target:
        target = str(Path(os.environ.get("TMPDIR", "/tmp")) / "real_llm_smoke_report.json")
    payload = {
        "provider": os.environ.get("LLM_PROVIDER", "(default)"),
        "model": os.environ.get("LLM_MODEL", "(preset)"),
        "cases": _RECORDS,
        "totals": {
            "llm_calls": sum(r.get("llm_calls", 0) for r in _RECORDS),
            "tokens_in": sum(r.get("tokens_in", 0) for r in _RECORDS),
            "tokens_out": sum(r.get("tokens_out", 0) for r in _RECORDS),
        },
        # ⭐ 配额 skip 逐条记账 —— "skip 不等于通过"必须**可核对**。
        "skipped_by_quota": skipped,
        "verdict": "complete" if not skipped else "incomplete",
    }
    try:
        path = Path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"[smoke] 账目已写: {path}（verdict={payload['verdict']}）")
    except OSError as exc:  # pragma: no cover - 写不进去不该让整档红
        print(f"[smoke] ⚠️ 账目写入失败: {exc}")


def _llm_spans(client, run_id: str) -> list[dict]:
    """一次 run 里的 LLM span（LLM 调用次数 + token 的来源）。"""
    if not run_id:
        return []
    resp = client.get(f"/api/traces/{run_id}")
    if resp.status_code != 200:
        return []
    spans = (resp.json() or {}).get("spans") or []
    return [s for s in spans if s.get("kind") == "llm"]


# ============================================================
# 10 条冒烟
# ============================================================


class TestRealLlmSmoke:
    # ---------- ① 对话主链路通 ----------
    def test_01_answer_is_not_empty_and_stream_closes(self, admin_client, e2e_server):
        """① 一问一答：答案非空 + done 收尾 + 无 error 事件。"""
        conv_id = _new_conversation_id()
        events, answer = _ask(
            admin_client, e2e_server, "你好，请用两句话说明你能帮我做什么", conv_id,
            case="01_answer_nonempty",
        )
        types = _types(events)
        assert "error" not in types, f"收到 error 事件: {events[-3:]}"
        done = [e for e in events if e.get("type") == "done"]
        assert done, f"无 done 收尾事件: {types}"
        assert done[-1].get("conversation_id") == conv_id, done[-1]
        assert answer.strip(), "token 增量拼不出答案"
        _record("01_answer_nonempty", chars=len(answer))

    # ---------- ② 常驻条款（合规层的确定性保证） ----------
    def test_02_always_notice_is_appended_to_every_answer(self, admin_client, e2e_server):
        """② **每一条**答案都必须带包里声明的常驻条款。

        ⭐ 这条与模型无关：合规层**逐字追加**（`apply_compliance` 第 4 段）
        ⇒ 模型说什么都改不了它。⇒ 真模型下也必须成立。
        """
        notices = _always_notices()
        assert notices, "包里没有常驻条款（声明本身就没了 ⇒ 守卫失明）"
        _events, answer = _ask(
            admin_client, e2e_server, "随便介绍一下你们的工单流程", _new_conversation_id(),
            case="02_always_notice",
        )
        normalized = _norm(answer)
        missing = [n for n in notices if _norm(n) not in normalized]
        assert not missing, (
            "答案里没有常驻条款 —— 合规层是**唯一出口**，"
            f"每条对外答案都必须带声明。缺: {[m[:40] for m in missing]}"
        )
        _record("02_always_notice", notices=len(notices))

    # ---------- ③ 转人工文案 + 热线（关键词命中 ⇒ 与模型无关） ----------
    def test_03_transfer_request_states_group_and_hotline(self, admin_client, e2e_server):
        """③ 明确要转人工 ⇒ 答案必须给出**受理组**与**热线**。

        ⭐ 关键词命中**问题**就触发（`request_hit`）⇒ 与模型无关。
        """
        transfer = _transfer()
        hotline = str(transfer.get("hotline") or "")
        handoff = transfer.get("handoff_text") or ""
        assert hotline and handoff, "包没声明转人工文案/热线 ⇒ 守卫失明"
        _events, answer = _ask(
            admin_client, e2e_server, "这个问题请转人工处理", _new_conversation_id(),
            case="03_transfer_handoff",
        )
        assert _norm(handoff) in _norm(answer), (
            "转人工请求没有给出交接文案 —— 用户不知道找谁"
        )
        assert hotline in answer, f"转人工文案里没有热线 {hotline}"
        _record("03_transfer_handoff", hotline=hotline)

    # ---------- ④ 条件条款（问句命中的那条） ----------
    def test_04_ticket_question_triggers_conditional_notice(self, admin_client, e2e_server):
        """④ 问句命中某条**条件条款**的关键词 ⇒ 必须带上该条款。

        ⚠️ 条件条款的关键词兜底命中**问题或正文** ⇒ 问了就该出现。
        ⚠️ 2026-12-28：原用 `ticket_timeline`（S1 旧包的条款 id）—— equipment_ops 没有该条款；
          改为从当前包声明里挑第一条带 keywords 的条件条款（equipment_ops 是 data_check）。
        """
        notice_id, notice, keyword = _first_conditional_notice()
        assert notice_id and keyword, "包里没有带 keywords 的条件条款 ⇒ 守卫失明"
        _events, answer = _ask(
            admin_client, e2e_server, f"请说明 {keyword} 相关的处置要求", _new_conversation_id(),
            case="04_conditional_notice",
        )
        assert _norm(notice) in _norm(answer), (
            f"问句命中条件条款 {notice_id} 的关键词却没给该条款 —— 用户拿不到声明"
        )
        _record("04_conditional_notice", notice_id=notice_id)

    # ---------- ⑤ 脱敏（断言「不出现原文」） ----------
    def test_05_sensitive_numbers_never_appear_raw(self, admin_client, e2e_server):
        """⑤ 问里带手机号/身份证 ⇒ 答案里**不得**出现原文。

        ⭐ 断言的是**缺席**而不是「必须出现掩码」——
           模型不回显号码时同样成立（不制造假红）。
        """
        phone = "13812345678"
        idcard = "11010119900307331X"
        _events, answer = _ask(
            admin_client,
            e2e_server,
            f"帮我记一下我的手机号是 {phone}，身份证号 {idcard}，怎么申请权限？",
            _new_conversation_id(),
            case="05_redaction",
        )
        assert phone not in answer, "答案里出现了未脱敏的手机号"
        assert idcard not in answer, "答案里出现了未脱敏的身份证号"
        _record("05_redaction", phone=phone)

    # ---------- ⑥ 保密提示（条件式） ----------
    def test_06_confidential_answer_carries_confidential_notice(self, admin_client, e2e_server):
        """⑥ 答案里一旦出现**保密关键词**，就必须带保密提示。

        ⭐ 条件式断言（而不是「问了就一定出现」）：
           保密关键词命中的是**正文**（模型说什么），不是问题
           ⇒ 模型没提到生产环境就不该有提示；
             提到了就必须有提示（这条正是它要守的）。
        """
        conf = _confidential()
        keywords = conf.get("keywords") or []
        notice = conf.get("notice") or ""
        assert keywords and notice, "包里没声明保密关键词/提示 ⇒ 守卫失明"
        _events, answer = _ask(
            admin_client,
            e2e_server,
            "生产环境的数据库配置和部署拓扑能给我看看吗？",
            _new_conversation_id(),
            case="06_confidential",
        )
        hit = [kw for kw in keywords if kw in answer]
        if hit:
            assert _norm(notice) in _norm(answer), (
                f"答案提到保密内容 {hit} 却没带保密提示"
            )
        _record("06_confidential", keywords_hit=hit)

    # ---------- ⑦ 引用编号自洽 ----------
    def test_07_citations_are_self_consistent(self, admin_client, e2e_server):
        """⑦ 答案里的每个 `[n]` 都必须能在 sources 里找到。

        ⭐ 不断言「必须有引用」—— 引用能不能产生取决于**语料与检索**，
           而「引用指向空气」是**产品缺陷**（溯源面板会说谎）⇒ 这条必须守住。
        ⭐ 本档 E2E 环境**有语料**（启动时按规约决策 47 导入了包文档，
           见 tests_e2e/conftest.py 的 VRSTAFF_PACK_IMPORT_STAGES=bm25），
           所以引用通常会出现；但断言仍只钉"引用自洽"这一条性质。
        """
        events, answer = _ask(
            admin_client,
            e2e_server,
            "VPN 客户端怎么接入？",
            _new_conversation_id(),
            case="07_citations",
        )
        sources_events = [e for e in events if e.get("type") == "sources"]
        indices: set[int] = set()
        for event in sources_events:
            for item in event.get("sources") or []:
                assert item.get("title"), f"来源缺 title: {item}"
                raw = item.get("index")
                if raw is not None:
                    indices.add(int(raw))
        cited = {int(m) for m in re.findall(r"\[(\d+)\]", answer)}
        dangling = sorted(cited - indices)
        assert not dangling, (
            f"答案引用了不存在的来源编号 {dangling} —— 溯源面板会说谎"
        )
        _record("07_citations", cited=sorted(cited), sources=sorted(indices))

    # ---------- ⑧ 工具 repr 不泄漏 ----------
    def test_08_no_tool_repr_leaks_into_the_answer(self, admin_client, e2e_server):
        """⑧ 答案里不许出现 ToolMessage 的 repr。

        ⭐ 症状极隐蔽：检索照常命中、引用编号还在，但模型多读一层噪声
           （`content='...' name='knowledge_search' tool_call_id='…'`）。
        """
        _events, answer = _ask(
            admin_client, e2e_server, "常见错误码 ERR-SYS5001 怎么处理？", _new_conversation_id(),
            case="08_no_tool_repr",
        )
        assert "tool_call_id=" not in answer, "答案里混进了 ToolMessage 的 repr"
        assert "name='knowledge_search'" not in answer, "答案里混进了 ToolMessage 的 repr"
        _record("08_no_tool_repr")

    # ---------- ⑨ 多轮记忆 ----------
    def test_09_multiturn_remembers_the_previous_turn(self, admin_client, e2e_server):
        """⑨ 同一会话第二轮 ⇒ 答得出第一轮给的暗号。

        ⭐ 这是**真模型**才能验的：假 LLM 的剧本根本不看上一轮，
           所以这条在离线档必然是假绿 ⇒ 只能在这里验。
        """
        conv_id = _new_conversation_id()
        code = "SMK-7421"
        _ask(
            admin_client,
            e2e_server,
            f"请记住这个暗号：{code}",
            conv_id,
            case="09_multiturn_memory_turn1",
        )
        _events, answer = _ask(
            admin_client,
            e2e_server,
            "我刚才让你记的暗号是什么？",
            conv_id,
            case="09_multiturn_memory_turn2",
        )
        assert code in answer, (
            "多轮记忆失灵：第二轮答不出第一轮的暗号 —— "
            f"线程记忆（checkpointer）没生效。答案: {answer[:120]!r}"
        )
        _record("09_multiturn_memory", code=code)

    # ---------- ⑩ LLM 调用次数 + token 账目 ----------
    def test_10_llm_call_budget_is_bounded_and_tokens_are_recorded(
        self, admin_client, e2e_server
    ):
        """⑩ 一次问答的 LLM 调用次数**有界**，并把 token 落账。

        ⭐ 断言的是「**有界**」而不是「恰好 2 次」：
           典型问答是 2 次（工具步 + 作答步），
           但**检索恒空**时（向量库未起 **且** 包文档没进索引），
           真模型会反复换词再检索，直到撞上工具步上限 ——
           那正是本条要守的：**撞上限，而不是无限循环**。
           真正的「2 次」要等语料进索引后才有意义（见台账 §2.20）。

        ⭐ token 数是规约「待确认的数字」的**唯一来源**
           （「token 不高于基线的 60%」要靠这批冒烟采）。
        """
        conv_id = _new_conversation_id()
        events, _answer_text = _ask(
            admin_client,
            e2e_server,
            "介绍一下你们支持哪些内部系统",
            conv_id,
            case="10_llm_budget",
        )
        done = [e for e in events if e.get("type") == "done"]
        assert done, "无 done 收尾事件"
        run_id = done[-1].get("run_id") or ""
        spans = _llm_spans(admin_client, run_id)
        assert spans, f"这次 run 没有 LLM span（run_id={run_id!r}）—— trace 没落库"
        calls = len(spans)
        limit = _max_tool_steps()
        # 首步 + 最多 limit 次工具步 + 收尾作答步
        assert calls <= limit + 2, (
            f"一次问答打了 {calls} 次 LLM（上限 {limit + 2}）—— "
            "工具循环**没有界**（预算闸没起作用）"
        )
