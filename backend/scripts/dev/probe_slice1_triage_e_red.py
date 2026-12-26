#!/usr/bin/env python
"""切片 1 桶 E（测试分诊）迁移守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

桶 E 把 40 个旧测试文件分诊处置：3 个整文件随功能同生共死地删掉，
22 个改写移植（判定层不在生产路径 / 检索范围三态 / 声明不自触发 /
转人工不许许诺 / 资料端点的包事实 / 引用编号闭合 / 会话删除连带清
checkpoint / 文档数字对账 …），15 个保留不动。本脚本对**移植出来的守卫**
做真实变异：改产品代码 → 跑那条守卫 → 必须变红 → 还原 → 记录红因。

两种运行模式
------------
* **默认（就地）**：改工作树里的产品文件，跑完立刻按**字节**还原。
  ⚠️ 这会短暂地让并行跑的 pytest 读到被改坏的产品代码。
* **`--isolated`（隔离副本）**：把 `app/` + `tests/` + 根 `pyproject.toml`
  复制到临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
  适合"主会话正在并行跑测试"的时候用。

用法：
    python backend/scripts/dev/probe_slice1_triage_e_red.py [--isolated] [--only 0,1,2]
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
    # ---------- ① 检索范围三态（kernel/knowledge.py, kernel/tools.py, kernel/graph.py, kernel/state.py）----------
    (
        "零权限用户的空列表被改写成 None（= 关闭权限过滤 ⇒ 拿到全量语料）",
        "app/agent/kernel/knowledge.py",
        [(
            "    permitted_set = set(permitted_doc_ids) if permitted_doc_ids is not None else None\n",
            "    permitted_set = set(permitted_doc_ids) if permitted_doc_ids else None\n",
        )],
        "tests/test_permissions_semantics.py",
    ),
    (
        "业务层二次权限校验被摘掉（where 下推失效就彻底越权）",
        "app/agent/kernel/knowledge.py",
        [(
            "    return owner in permitted_set\n",
            "    return True\n",
        )],
        "tests/test_permissions_semantics.py",
    ),
    (
        "工具闭包丢掉检索范围（模型能自己决定看哪些文档）",
        "app/agent/tools/builtin.py",
        [(
            "        result = search_documents(\n"
            "            query,\n"
            "            permitted_doc_ids=ctx.permitted_doc_ids,\n",
            "        result = search_documents(\n"
            "            query,\n"
            "            permitted_doc_ids=None,\n",
        )],
        "tests/test_permissions_semantics.py",
    ),
    (
        "ToolContext 里的空权限被改写成 None（fail-open）",
        "app/agent/kernel/graph.py",
        [(
            '        permitted_doc_ids=tuple(state.get("permitted_doc_ids") or []),\n',
            '        permitted_doc_ids=(state.get("permitted_doc_ids") or None),\n',
        )],
        "tests/test_permissions_semantics.py",
    ),
    (
        "state 里的 permitted_doc_ids 变成 None（= 不过滤）",
        "app/agent/kernel/state.py",
        [(
            "        permitted_doc_ids=list(permitted_doc_ids) if permitted_doc_ids is not None else [],\n",
            "        permitted_doc_ids=list(permitted_doc_ids) if permitted_doc_ids is not None else None,\n",
        )],
        "tests/test_permissions_semantics.py",
    ),
    # ---------- ② 合规层：声明不得自我触发（kernel/safety.py）----------
    (
        "转人工关键词改成匹配答案正文（声明里的『联系运维』自我触发转人工）",
        "app/agent/kernel/safety.py",
        [(
            "    request_hit = bool(transfer.keywords) and any(kw in question for kw in transfer.keywords)\n",
            "    request_hit = bool(transfer.keywords) and any(kw in text for kw in transfer.keywords)\n",
        )],
        "tests/test_disclaimer_eval_consistency.py",
    ),
    (
        "『未解决』改成看加了条款的正文（每条正常答案都被记成未解决）",
        "app/agent/kernel/safety.py",
        [(
            "        if any(kw in body for kw in transfer.unresolved_keywords):\n",
            "        if any(kw in text for kw in transfer.unresolved_keywords):\n",
        )],
        "tests/test_disclaimer_eval_consistency.py",
    ),
    # ---------- ③ 魔法数字收敛（kernel/graph.py）----------
    (
        "未解决阈值写死成 3（config 旋钮变成死旋钮）",
        "app/agent/kernel/graph.py",
        [(
            "        threshold = int(settings.UNRESOLVED_TRANSFER_THRESHOLD)\n",
            "        threshold = 3\n",
        )],
        "tests/test_judgment_thresholds.py",
    ),
    # ---------- ④ 转人工不许许诺（api/chat.py）----------
    (
        "转人工载荷偷偷下发 sla_text（界面许诺包没承诺的时限）",
        "app/modules/chat/router.py",
        [(
            '        "hotline": transfer.hotline,\n',
            '        "hotline": transfer.hotline,\n'
            '        "sla_text": "4 小时内响应",\n',
        )],
        "tests/test_promise_honesty.py",
    ),
    # ---------- ⑤ 资料端点的包事实（api/profile.py）----------
    (
        "资料端点的热线写死（与包声明漂移 ⇒ 两份真相源）",
        "app/api/profile.py",
        [(
            '            "hotline": transfer.hotline,\n',
            '            "hotline": "9999",\n',
        )],
        "tests/test_profile_endpoint.py",
    ),
    # ---------- ⑥ 判定层不在生产路径（教学包副本）----------
    (
        "教学副本的总开关默认打开（占位阈值可以直接跑起来）",
        "app/learn/l5_typed_judgment/_impl/config.py",
        [(
            "    JUDGMENT_ENABLED: bool = False\n",
            "    JUDGMENT_ENABLED: bool = True\n",
        )],
        "tests/test_judgment_not_live_guard.py",
    ),
    (
        "阈值回填标志被翻成 True（『未上线』的口径整个失真）",
        "app/learn/l5_typed_judgment/_impl/thresholds.py",
        [(
            "THRESHOLDS_BACKFILLED: bool = False\n",
            "THRESHOLDS_BACKFILLED: bool = True\n",
        )],
        "tests/test_judgment_not_live_guard.py",
    ),
    (
        "传输层不再校验答案覆盖（半截答案被当成功 ⇒ 判定结果不可信）",
        "app/learn/l5_typed_judgment/_impl/decision_client.py",
        [(
            "        missing = [q for q in payload[\"questions\"] if q not in answers]\n"
            "        if missing:\n",
            "        missing = [q for q in payload[\"questions\"] if q not in answers]\n"
            "        if False:\n",
        )],
        "tests/test_decision_client.py",
    ),
    # ---------- ⑦ 引用编号闭合（kernel/knowledge.py）----------
    (
        "工具输出不再带 [n] 编号（模型引用不到来源 ⇒ 溯源失效）",
        "app/agent/kernel/knowledge.py",
        [(
            '        lines.append(f"[{entry.index}] ({entry.title}) {entry.content}")\n',
            '        lines.append(f"({entry.title}) {entry.content}")\n',
        )],
        "tests/test_tool_registry.py",
    ),
    (
        "引用解析把未知编号标成已知（溯源面板会说谎）",
        "app/agent/kernel/knowledge.py",
        [(
            '            "known": entry is not None,\n',
            '            "known": True,\n',
        )],
        "tests/retrieval/test_context_index_numbering_guard.py",
    ),
    (
        # ⭐ 2026-12-10 新增: 空结果的兜底文案被清空 ⇒ prompt 里不再有可读中文
        #   （这条断言是本轮变异轮实测发现"没人证明"之后补上的 ⇒ 必须自证红）
        "空结果的兜底文案被清空（prompt 里没有可读中文）",
        "app/knowledge/retrieval/context_index.py",
        [(
            '        return "未找到相关上下文信息。"\n',
            '        return ""  # 变异: 兜底文案被清空\n',
        )],
        "tests/retrieval/test_context_index_numbering_guard.py",
    ),
    # ---------- ⑧ 会话删除连带清 checkpoint（api/conversation.py）----------
    (
        "删除会话不清 checkpoint（挂起态残留 ⇒ 界面说删了、正文还在库里）",
        "app/modules/conversation/router.py",
        [(
            # ⭐ A6: 会话删除改为逐线程清理（裸 id + `:supervisor` + 专家线）
            "                await saver.adelete_thread(tid)\n",
            "                pass\n",
        )],
        "tests/test_conversation_delete_semantics.py",
    ),
    # ---------- ⑨ 埋点单一写入点（kernel/tools.py）----------
    (
        "工具 span 的埋点写到第二处（两份实现 ⇒ 迟早漂）",
        "app/agent/tools/builtin.py",
        [(
            "from app.packs.models import Pack\n",
            "from app.observability.tool_span import record_tool_span\n"
            "from app.packs.models import Pack\n",
        )],
        "tests/observability/test_tool_span_metering.py",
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
    tmp = Path(tempfile.mkdtemp(prefix="slice1_triage_e_"))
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
    # ⚠️ `backend/scripts/` 也要复制：有些守卫 import `scripts.dev.*`
    #   （假 LLM 剧本 / 探针脚本）⇒ 不复制会**假红**（collection error
    #   被当成"守卫变红了"）。
    if (BACKEND_ROOT / "scripts").is_dir():
        shutil.copytree(
            BACKEND_ROOT / "scripts",
            tmp / "backend" / "scripts",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    # ⚠️ 迁移真相源必须一起复制：conversation 等测试的 fixture 会用 Alembic 建库
    #   （`tests/_conv_pg.py` 读 `backend/alembic.ini` + `backend/alembic/`）——
    #   不复制 ⇒ 用例在 setup 阶段 ERROR（被误当成「守卫变红」= 假红）。
    if (BACKEND_ROOT / "alembic.ini").is_file():
        shutil.copy2(BACKEND_ROOT / "alembic.ini", tmp / "backend" / "alembic.ini")
    if (BACKEND_ROOT / "alembic").is_dir():
        shutil.copytree(
            BACKEND_ROOT / "alembic",
            tmp / "backend" / "alembic",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    # ⚠️ 领域包在**仓库根**的 `packs/`（不是 backend/ 下）——
    #   不复制它，副本里的测试会因为"包清单不存在"而 ERROR（那是假红）。
    if (REPO_ROOT / "packs").is_dir():
        shutil.copytree(
            REPO_ROOT / "packs",
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    # ⚠️ 前端源码 + 规格 + 文档：跨源守卫（tests/render_points.py）与
    #   规格/文档对账守卫会读它们 ⇒ 不复制同样是**假红**。
    for rel in ("frontend/src", "frontend/tests", "specs", "docs"):
        src = REPO_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules"),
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
    parser.add_argument(
        "--only",
        default="",
        help="只跑序号在逗号分隔列表里的变异（如 '0,1,2'）—— 便于单独复测某一条",
    )
    args = parser.parse_args()

    mutations = MUTATIONS
    if args.only.strip():
        wanted = {int(x) for x in args.only.replace("，", ",").split(",") if x.strip() != ""}
        mutations = [m for i, m in enumerate(MUTATIONS) if i in wanted]
        if not mutations:
            print(f"没有序号匹配 {sorted(wanted)} 的变异")
            return 2

    failures: list[str] = []
    print("=" * 72)
    print("桶 E 迁移守卫自证红探针（每条守卫都必须真的变红一次）")
    print(f"模式: {'隔离副本' if args.isolated else '就地变异'}")
    print(f"变异数: {len(mutations)}")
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
        for name, rel_path, edits, test_path in mutations:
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
    print(f"✅ {len(mutations)} 条桶 E 迁移守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
