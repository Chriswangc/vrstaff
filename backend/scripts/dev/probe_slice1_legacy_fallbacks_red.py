#!/usr/bin/env python
"""切片 1 桶 F（旧编排遗留守卫处置）的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

桶 F 把 8 个「因切片 1 删除旧编排而变红」的测试文件逐条分诊：
删（R1）/ 改写移植（R2）/ 保留（R3）。本脚本对**本桶新写或改写出来的
守卫**做真实变异：改产品代码（或测试文件本身）→ 跑那条守卫 → 必须变红
→ 按字节还原 → 记录红因。

⭐ 探针同时回答两个问题：
  ① 新写的守卫**确实有牙齿**（变异后真的红）；
  ② 删掉旧守卫之后**没有留下无人守的性质**（剩下的守卫同样能红）。

两种运行模式
------------
* **默认（就地）**：改工作树里的文件，跑完立刻按**字节**还原。
  ⚠️ 这会短暂地让并行跑的 pytest 读到被改坏的产品代码。
* **`--isolated`（隔离副本）**：把 `app/` + `tests/` + `scripts/` 复制到
  临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。

用法：
    python backend/scripts/dev/probe_slice1_legacy_fallbacks_red.py [--isolated] [--only 0,1,2]
退出码：0 = 每条守卫都成功变红过一次（变异已还原 / 副本已删除）。

⚠️ 运行前请确认**没有别的 pytest 在跑**（就地模式；隔离模式无此限制）。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

#: 每条变异：
#:   (名称, 目标文件(相对 backend), [(原文, 替换), ...], 跑哪个测试文件, 期望出现的用例名)
#: 最后一项用来**排除假红**：文件红 ≠ 目标用例红（例如 import 挂了也会红）。
EXPECTED_NODE = "::"

MUTATIONS = [
    # ---------- ① 扩展源闸门：清单里的文件必须带局部闸门 ----------
    (
        "局部闸门被摘掉（该文件重新真起 MCP stdio 子进程）",
        "tests/test_graph_rag_extra.py",
        [(
            "    with no_extensions():\n        yield\n",
            "    yield  # 变异: 局部闸门被摘掉\n",
        )],
        "tests/test_extension_gate_guard.py",
        "test_unexpected_spawn_files_have_local_gate",
    ),
    # ---------- ② 图谱路权限过滤（改写后剩下的那条必须仍有牙齿） ----------
    (
        "图谱路不再过滤无权节点（机密内容直接进 prompt）",
        "app/retrieval/graph_rag.py",
        [(
            "            visible = filter_visible_nodes(\n"
            "                raw_nodes,\n"
            "                list(permitted_set) if permitted_set is not None else None,\n"
            "                user_id or \"\",\n"
            "            )\n",
            "            visible = list(raw_nodes)  # 变异: 跳过权限过滤\n",
        )],
        "tests/test_graph_path_permissions.py",
        "test_graph_rag_imports_and_calls_filter",
    ),
    # ---------- ③ 来源标签（写侧四种来源逐一有标签） ----------
    (
        "来源标签被改（用户无法区分这条来自哪路）",
        "app/retrieval/context_index.py",
        [(
            '    "vector": "向量检索",\n',
            '    "vector": "向量",\n',
        )],
        "tests/test_graph_rag.py",
        "test_build_context_text_labels_every_current_source",
    ),
    # ---------- ④ 标签表不多不少（已删路径的死标签不得留在表里） ----------
    (
        "标签表里多了一条已删路径的死标签（让人以为还有第五路）",
        "app/retrieval/context_index.py",
        [(
            '    "graph": "知识图谱",\n',
            '    "graph": "知识图谱",\n    "weknora": "外部知识库",\n',
        )],
        "tests/test_graph_rag_extra.py",
        "test_build_context_text_all_sources",
    ),
    # ---------- ⑤ 结构化输出：method 不许硬编码 json_schema ----------
    (
        "新写的调用点把 method 硬编码成 json_schema（MiniMax 端点直接失败）",
        "app/utils/llm.py",
        [(
            '    return {"method": settings.LLM_STRUCTURED_METHOD or "function_calling"}\n',
            '    return {"method": settings.LLM_STRUCTURED_METHOD or "function_calling"}\n'
            "\n"
            "\n"
            "def _probe_mutation_call_site(schema):\n"
            '    """变异: 故意硬编码 json_schema"""\n'
            '    return get_llm().with_structured_output(schema, method="json_schema")\n',
        )],
        "tests/test_llm_factory.py",
        "test_no_call_site_hardcodes_json_schema",
    ),
    (
        "新写的调用点没走集中配置（method 退回 langchain 默认的 json_schema）",
        "app/utils/llm.py",
        [(
            '    return {"method": settings.LLM_STRUCTURED_METHOD or "function_calling"}\n',
            '    return {"method": settings.LLM_STRUCTURED_METHOD or "function_calling"}\n'
            "\n"
            "\n"
            "def _probe_mutation_call_site(schema):\n"
            '    """变异: 硬编码 function_calling, 但没走集中配置"""\n'
            '    return get_llm().with_structured_output(schema, method="function_calling")\n',
        )],
        "tests/test_llm_factory.py",
        "test_every_call_site_uses_the_central_kwargs",
    ),
    (
        "守卫自己的探测器坏了（空转的守卫 = 以为有人守，其实没人守）",
        "tests/test_llm_factory.py",
        [(
            "        return [\n"
            "            node\n"
            "            for node in ast.walk(tree)\n"
            "            if isinstance(node, ast.Call)\n"
            "            and isinstance(node.func, ast.Attribute)\n"
            '            and node.func.attr == "with_structured_output"\n'
            "        ]\n",
            "        return []  # 变异: 探测器坏了\n",
        )],
        "tests/test_llm_factory.py",
        "test_detector_recognizes_a_call_node",
    ),
    # ---------- ⑥ SSE 生产者（task 事件 / task_id 键必须还在） ----------
    (
        "task 事件不再发（前端把对话与任务台对不上线）",
        "app/api/chat.py",
        [(
            '        if task_id:\n'
            '            yield _sse({\n'
            '                "type": "task",\n',
            '        if False:  # 变异: 不再发 task 事件\n'
            '            yield _sse({\n'
            '                "type": "task",\n',
        )],
        "tests/test_sse_employee_events.py",
        "test_task_event_is_emitted",
    ),
    (
        "事件丢 task_id 键（前端取到 undefined）",
        "app/api/chat.py",
        [(
            '                "type": "task",\n'
            '                "task_id": task_id,\n',
            '                "type": "task",\n'
            '                "taskId": task_id,\n',
        )],
        "tests/test_sse_employee_events.py",
        "test_emitted_events_have_task_id_key",
    ),
    # ---------- ⑦ SSRF：MCP 的两个 SSE 入口必须先校验 URL ----------
    (
        "MCP 的 SSE 入口跳过 URL 校验（内网/元数据地址可被打到）",
        "app/retrieval/mcp_client.py",
        [(
            "        _validate_url(url)\n",
            "        _validate_url(url) if False else url  # 变异: 跳过 SSRF 校验\n",
        )],
        "tests/test_ssrf_security.py",
        "test_mcp_sse_entry_rejects_unsafe_url",
    ),
    (
        "MCP 的 SSE 入口先建客户端再校验（请求可能已经发出去）",
        "app/retrieval/mcp_client.py",
        [(
            "        _validate_url(url)\n"
            "        headers = config.get('headers', {})\n",
            "        _client = httpx.AsyncClient(timeout=1)  # 变异: 先建客户端\n"
            "        _validate_url(url)\n"
            "        headers = config.get('headers', {})\n",
        )],
        "tests/test_ssrf_security.py",
        "test_mcp_sse_entry_validates_before_creating_the_client",
    ),
    (
        "MCP 的**动作** SSE 入口跳过 URL 校验（call_mcp_tool 侧没人守）",
        "app/retrieval/mcp_client.py",
        [(
            "        _validate_url(url)\n"
            "        headers = config.get('headers', {})\n"
            "        timeout = _http_timeout(config, default_read=DEFAULT_ACTION_TIMEOUT)\n",
            "        headers = config.get('headers', {})\n"
            "        timeout = _http_timeout(config, default_read=DEFAULT_ACTION_TIMEOUT)\n"
            "        _validate_url(url) if False else url  # 变异: 跳过 SSRF 校验\n",
        )],
        "tests/test_ssrf_security.py",
        "test_mcp_sse_entry_rejects_unsafe_url",
    ),
    # ---------- ⑧ 向量路正文完整性（删掉 entity_linker 那条之后仍有牙齿） ----------
    (
        "向量路不再取正文列（整条向量路的 content 全空，检索恒空）",
        # ⭐ 切片 5.5：目标从 `chroma_store.py`（Milvus 封装，已删）换成
        #   `vector_store.py`（pgvector）—— 契约从「output_fields 点名」
        #   改成「行式 + 共享列清单 _SELECT_COLUMNS」。
        #   ⇒ 变异打在**列清单**上：把 document 列去掉 ⇒ 召回只剩 id。
        "app/retrieval/vector_store.py",
        [(
            '    "id, document, doc_id, doc_name, chunk_index, author_id, team_id, "\n',
            '    "id, doc_id, doc_name, chunk_index, author_id, team_id, "\n',
        )],
        "tests/test_retrieval_content_integrity.py",
        "test_select_columns_include_document",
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
    tmp = Path(tempfile.mkdtemp(prefix="slice1_legacy_fallbacks_"))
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
    #   ⇒ 不复制会**假红**（collection error 被当成"守卫变红了"）。
    if (BACKEND_ROOT / "scripts").is_dir():
        shutil.copytree(
            BACKEND_ROOT / "scripts",
            tmp / "backend" / "scripts",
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
    # ⚠️ 前端源码 + 规格 + 文档：跨源守卫会读它们 ⇒ 不复制同样是**假红**。
    for rel in ("frontend/src", "frontend/tests", "specs", "docs"):
        src = REPO_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules"),
            )
    return tmp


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
    print("桶 F（旧编排遗留守卫）自证红探针（每条守卫都必须真的变红一次）")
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
        for name, rel_path, edits, test_path, expected_node in mutations:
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
                path.write_bytes(mutated)
                code, out = _run(test_path, cwd)
            finally:
                path.write_bytes(original)

            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1500:])
            elif expected_node not in out:
                # ⚠️ 文件红 ≠ 目标用例红（可能是别的用例红、或是 collection error）
                failures.append(
                    f"{name}: 文件红了但没看到目标用例 {expected_node} ⇒ 疑似假红"
                )
                print(f"[FAIL] {name} —— 没看到目标用例 {expected_node}（疑似假红）")
                tail = [ln for ln in out.splitlines() if ln.strip()][-6:]
                for ln in tail:
                    print(f"       {ln}")
            else:
                print(f"[RED ] {name} → {test_path}::{expected_node}")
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
    print(f"✅ {len(mutations)} 条桶 F 守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
