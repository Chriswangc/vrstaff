#!/usr/bin/env python
"""切片 1 桶 D（测试分诊）迁移守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

桶 D 把 27 个旧测试文件分诊处置：15 个整文件随功能同生共死地删掉，
12 个里 11 个改写移植（合规层逐答案规则 / 转人工声明 / 空答案降级 /
无结果降级说明 / 引用与SSE 取值 / 状态键陷阱 / 未解决计数 / SSE 真流式），
1 个保留不动。本脚本对**移植出来的守卫**做真实变异：改产品代码 → 跑那条守卫
→ 必须变红 → 还原 → 记录红因。

两种运行模式
------------
* **默认（就地）**：改工作树里的产品文件，跑完立刻按**字节**还原。
  ⚠️ 这会短暂地让并行跑的 pytest 读到被改坏的产品代码。
* **`--isolated`（隔离副本）**：把 `app/` + `tests/` + 根 `pyproject.toml`
  复制到临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
  适合"主会话正在并行跑测试"的时候用。

用法：
    python backend/scripts/dev/probe_slice1_triage_d_red.py [--isolated]
退出码：0 = 每条守卫都成功变红过一次（变异已还原 / 副本已删除）。

⚠️ 运行前请确认**没有别的 pytest 在跑**（就地模式；隔离模式无此限制）。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

#: 每条变异：(名称, 目标文件(相对 backend), [(原文, 替换), ...], 期望变红的守卫)
MUTATIONS = [
    # ---------- ① 无结果降级说明（kernel/knowledge.py）----------
    (
        "检索零命中 + 路径全挂时渲染成「知识库未命中」（把故障说成没有）",
        "app/agent/kernel/knowledge.py",
        [(
            '        if result.failed_paths:\n'
            '            return (\n'
            '                "[降级] 检索路径不可用: " + ", ".join(result.failed_paths)\n'
            '                + " —— 本轮没有取得任何知识库内容（不可用 ≠ 未命中）"\n'
            '            )\n',
            '        if result.failed_paths:\n'
            '            return "[KB_EMPTY] 知识库未命中相关内容"\n',
        )],
        "tests/agents/test_no_result_degraded_notice.py",
    ),
    # ---------- ② 合规层逐答案规则（kernel/safety.py）----------
    (
        "合规层改回「整轮次标志」把门（换一条答案就漏声明）",
        "app/agent/kernel/safety.py",
        [(
            "    for notice in safety.always_notices:\n"
            "        if not _contains(text, notice.text):\n",
            "    for notice in safety.always_notices:\n"
            "        if not checks.get('notice_added'):\n",
        )],
        "tests/agents/test_safety_rules_per_answer.py",
    ),
    (
        "转人工文案的追加也改成标志位把门",
        "app/agent/kernel/safety.py",
        [(
            "        if transfer.handoff_text and not _contains(text, transfer.handoff_text):\n",
            "        if transfer.handoff_text and not checks.get('notice_added'):\n",
        )],
        "tests/agents/test_safety_rules_per_answer.py",
    ),
    # ---------- ③ 转人工声明 + 载荷（kernel/safety.py, api/chat.py）----------
    (
        "转人工载荷偷偷下发 sla_text（界面许诺包没承诺的时限）",
        "app/modules/chat/router.py",
        [(
            '        "hotline": transfer.hotline,\n',
            '        "hotline": transfer.hotline,\n'
            '        "sla_text": "4 小时内响应",\n',
        )],
        "tests/agents/test_transfer_disclaimer_guard.py",
    ),
    (
        "转人工载荷丢掉热线（用户不知道找谁）",
        "app/modules/chat/router.py",
        [(
            '        "hotline": transfer.hotline,\n',
            '        "hotline": "",\n',
        )],
        "tests/agents/test_transfer_disclaimer_guard.py",
    ),
    (
        "受理组名写死（与包里声明的漂移 —— 两份真相源）",
        "app/modules/chat/router.py",
        [(
            '        "to_agent": resolved,\n',
            '        "to_agent": "IT 服务台",\n',
        )],
        "tests/agents/test_transfer_disclaimer_guard.py",
    ),
    # ---------- ④ 空答案降级（kernel/graph.py）----------
    (
        "上游空答案时不再产兜底正文（用户收到空白）",
        "app/agent/kernel/graph.py",
        [(
            "    if not answer.strip():\n"
            '        # ⚠️ 上游没给答案 ⇒ 兜底文案（**仍然要过合规层**）。\n'
            "        answer = NO_RESULT_TEXT\n",
            "    if not answer.strip():\n"
            "        answer = \"\"\n",
        )],
        "tests/agents/test_safety_empty_answer_degradation.py",
    ),
    (
        "上游空答案时自触发转人工（转人工关键词兜底误判到答案正文）",
        "app/agent/kernel/safety.py",
        [(
            "    request_hit = bool(transfer.keywords) and any(kw in question for kw in transfer.keywords)\n",
            "    request_hit = bool(transfer.keywords) and any(kw in text for kw in transfer.keywords)\n",
        )],
        "tests/agents/test_safety_empty_answer_degradation.py",
    ),
    # ---------- ⑤ 状态键陷阱（kernel/graph.py, kernel/state.py）----------
    (
        "内核节点用回不安全的 state.get(k, default) 形态",
        "app/agent/kernel/graph.py",
        [(
            '    used = int(state.get("tool_calls_count") or 0)\n',
            '    used = int(state.get("tool_calls_count", 0))\n',
        )],
        "tests/test_state_get_default_trap.py",
    ),
    (
        "内核状态里加回 agent_outputs（旧编排的答案字典复活）",
        "app/agent/kernel/state.py",
        [(
            "    added_notice_ids: list[str]\n",
            "    added_notice_ids: list[str]\n    agent_outputs: dict\n",
        )],
        "tests/test_sse_node_output_unwrap.py",
    ),
    # ---------- ⑥ 未解决计数（kernel/graph.py）----------
    (
        "未解决计数不再清零（连续语义失效 —— 攒过一次的也一直被推给人工）",
        "app/agent/kernel/graph.py",
        [(
            '        new_count = prev + 1 if outcome.unresolved else 0\n',
            '        new_count = prev + 1 if outcome.unresolved else prev\n',
        )],
        "tests/test_unresolved_counter.py",
    ),
    # ---------- ⑦ SSE 取值与真流式（api/chat.py）----------
    (
        "on_chain_end 取值不再只认 dict 层（取到链层文本 / 结构化对象）",
        "app/modules/chat/router.py",
        [(
            "    if isinstance(inner, dict) and inner:\n        return inner\n",
            "    if inner is not None:\n        return inner\n",
        )],
        "tests/test_sse_node_output_unwrap.py",
    ),
    (
        "内核路径改回读 agent_outputs（旧编排的取值路径复活）",
        "app/modules/chat/router.py",
        [(
            '                msgs = node_output.get("messages") or []\n',
            '                msgs = node_output.get("agent_outputs") or []\n',
        )],
        "tests/test_sse_node_output_unwrap.py",
    ),
    (
        "token 白名单放开（非 agent 节点的正文也流给用户）",
        "app/modules/chat/router.py",
        [(
            '            if etype == "on_chat_model_stream" and node == "agent":\n',
            '            if etype == "on_chat_model_stream":\n',
        ), (
            '            elif etype == "on_chat_model_end" and node == "agent":\n',
            '            elif etype == "on_chat_model_end":\n',
        )],
        "tests/test_sse_real_streaming.py",
    ),
    # ---------- ⑧ 思考面板（api/chat.py）----------
    (
        "内核节点少一个展示文案（面板上出现没有名字的步骤）",
        "app/modules/chat/router.py",
        [(
            '    "tools": {"label": "调用工具", "desc": "检索知识库与图谱"},\n',
            "",
        )],
        "tests/test_sse_thinking_detail.py",
    ),
]


def _run(test_path: str, cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            test_path,
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    """复制一份可运行的 backend 到临时目录（工作树不动）。"""
    tmp = Path(tempfile.mkdtemp(prefix="slice1_triage_d_"))
    (tmp / "backend").mkdir()
    shutil.copytree(
        BACKEND_ROOT / "app",
        tmp / "backend" / "app",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copytree(
        BACKEND_ROOT / "tests",
        tmp / "backend" / "tests",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    # ⚠️ 领域包在**仓库根**的 `packs/`（不是 backend/ 下）——
    #   不复制它，副本里的测试会因为"包清单不存在"而 ERROR（那是假红）。
    if (REPO_ROOT / "packs").is_dir():
        shutil.copytree(
            REPO_ROOT / "packs",
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    return tmp


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 6) -> None:
    """按字节写文件, 失败重试。

    ⚠️⚠️ 为什么必须重试（2026-12-06 全量跑探针实测踩到）:
       Windows 上偶发 `OSError: [Errno 22] Invalid argument` —— 写产品的
       `.py` 文件时正好被并行进程/杀软扫到, 文件句柄短暂不可用。
       ⇒ **一次失败就把产品文件留在"被变异"的状态**（实测: 探针直接崩在
         写文件那一步 ⇒ 变异态留在工作树里 ⇒ 后续所有测试都在测一个
         被改坏的产品 ⇒ 症状是"莫名其妙的一堆红"）。
       ⇒ 写文件必须**重试到成功**; 重试到头还失败才是**致命**错误。
    """
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--isolated",
        action="store_true",
        help="在临时副本里变异与运行（工作树一个字节都不动）",
    )
    args = parser.parse_args()

    failures: list[str] = []
    print("=" * 72)
    print("桶 D 迁移守卫自证红探针（每条守卫都必须真的变红一次）")
    print(f"模式: {'隔离副本' if args.isolated else '就地变异'}")
    print("=" * 72)

    tmp_root: Path | None = None
    if args.isolated:
        tmp_root = _make_isolated_copy()
        root = tmp_root / "backend"
        cwd = root
    else:
        root = BACKEND_ROOT
        cwd = BACKEND_ROOT

    try:
        for name, rel_path, edits, test_path in MUTATIONS:
            path = root / rel_path
            # ⚠️ 按**字节**读写：`Path.write_text` 在 Windows 上会把 '\n' 翻译成 '\r\n'，
            #   于是"还原"之后文件内容一样、行尾却变了 —— 工作区凭空多出一堆 diff。
            original = path.read_bytes()
            mutated = original
            missing = False
            for old, new in edits:
                if old.encode("utf-8") not in mutated:
                    failures.append(f"{name}: 锚点没找到（产品代码变了？）→ {rel_path}")
                    print(f"[SKIP] {name} —— 锚点没找到")
                    missing = True
                    break
                mutated = mutated.replace(old.encode("utf-8"), new.encode("utf-8"), 1)
            if missing:
                continue
            try:
                _write_bytes_retry(path, mutated)
                code, out = _run(test_path, cwd)
            finally:
                _write_bytes_retry(path, original)

            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1500:])
            else:
                print(f"[RED ] {name} → {test_path}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-4:]
                for ln in tail:
                    print(f"       {ln}")
    finally:
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

    print()
    print("=" * 72)
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(MUTATIONS)} 条桶 D 迁移守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
