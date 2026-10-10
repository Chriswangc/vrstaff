"""
================================================================
脚本名: scripts/dev/verify_e2e_catches_regressions.py
================================================================

这一轮我修了 4 个真实缺陷, 每个都是被 E2E 抓到的。但**从没验证过一件事**:

    这些用例当初**真的**抓得到那些缺陷吗?

如果它们抓不到, 那么"它们现在是绿的"就只说明**代码符合这些用例的期望**,
而不是"用例能守住这些性质" —— 后者才是回归测试的意义。

方法: 变异测试 (mutation testing)。把已修好的缺陷**逐一还原**, 看对应
用例是否变红; 还原后立刻改回, 保证不留痕。

⚠️ 必须做到"红"才算通过验证。若某项还原后仍绿, 说明那条用例**根本没在
   守这个性质** —— 那它给的安全感是假的。

运行方式:
    cd backend && ./.venv/Scripts/python.exe \\
        scripts/dev/verify_e2e_catches_regressions.py
================================================================
"""

import os
import re
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
CHROMA = BACKEND_ROOT / "app" / "retrieval" / "chroma_store.py"
SHELL = BACKEND_ROOT / "mcp_servers" / "shell_server.py"


def _run(pytest_args: list[str]) -> tuple[bool, str]:
    """跑指定 pytest, 返回 (是否有失败, 输出尾部)。

    ⚠️ 必须显式清掉 `PYTEST_CURRENT_TEST` 与 pytest 自身的 env: 子进程若继承
       父 pytest 的环境变量, 会走到 conftest 里"跳过预热"之类的分支, 让
       **基线也变红** —— 实测第一次跑就是"基线全红"的假象, 白查一轮。
    """
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("PYTEST") and k not in {"PYTEST_CURRENT_TEST"}
    }
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "0"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", *pytest_args, "-q", "-p", "no:cacheprovider"],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        timeout=900,
        env=env,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    # ⭐⭐ 判据不能只看 returncode: "no tests ran"(路径写错/收集失败) 也让
    #   返回码非 0, 会被误判成"守卫抓到了变异" —— 那是**假阳性**, 会让人
    #   以为验证通过而其实什么都没验。实测踩过。
    #   用 \d+ 约束数字: 否则 "0 failed" 这种字样也会被当成"跑了测试"。
    ran = ("no tests ran" not in out) and bool(
        re.search(r"\d+ (passed|failed|error)", out)
    )
    if not ran:
        return False, f"[未真正执行测试] {out[-400:]}"
    return proc.returncode != 0, out[-800:]


def _mutate(path: Path, pattern: str, replacement: str, label: str, probe: str = ""):
    """按**正则**临时替换文件里的一处, 返回还原函数。

    ⚠️ 不用字面量字符串: 多行代码的缩进/换行在字面量里必然对不齐
    (实测第一次跑就因为锚点没找到而失败)。正则对空白不敏感, 但也因此
    可能匹配到"另一处同名语句" —— 所以传入 `probe`, 替换后读回确认它
    真的写进去了。
    """
    original = path.read_text(encoding="utf-8")
    # ⭐ mtime 必须在**变异前**记录 —— 还原时再取就拿到变异后的时间了
    import os as _os

    try:
        _orig_mtime = path.stat().st_mtime
    except OSError:
        _orig_mtime = None
    # ⚠️⚠️ 两个坑都在这里:
    #   1. 必须带 re.M —— `^` 锚定行首, 而 re.search/sub **默认不跨行**。
    #      少了它所有 `^(\s+)...` 都匹配不到(实测连踩两次)。
    #   2. 不用 re.sub 的字符串替换 —— 它会解析替换串里的转义
    #      (实测报 "bad escape \d")。改为自己切片拼接, 顺便把
    #      捕获组(\1)手工回填 —— 两种需求一次满足。
    match = re.search(pattern, original, re.M)
    if match is None:
        raise AssertionError(f"变异锚点没匹配到 ({label}): {pattern[:60]!r}")
    indent = match.group(1) if match.lastindex else ""
    new_text = original[: match.start()] + replacement.replace(r"\1", indent) + original[match.end():]
    # 读回确认: 变异**确实**落在了文件里(不能只信匹配成功)
    probe = replacement.replace(r"\1", "").strip().split("#")[0].strip()
    if probe and probe not in new_text:
        raise AssertionError(f"变异替换未写入文件 ({label}): 探针 {probe[:60]!r} 不在结果里")
    # ⭐⚠️ 必须用 **newline=""** 写回: 否则 Windows 上 `write_text` 会把
    #   读进来时的 "\r\n" 规范化成 "\n", 还原后文件**内容一致但行尾变了**,
    #   于是 `git status` 永远显示 modified —— 验证工具自己污染了工作区
    #   (实测踩过: 6 个文件内容零差异却全部显示 M)。
    path.write_text(new_text, encoding="utf-8", newline="")

    def restore() -> None:
        # 还原要同时保**行尾**与 **mtime**: 前者让内容逐字节一致,
        # 后者让 git 的 stat 缓存也不认为它变过(否则字节一致仍显示 M)
        path.write_text(original, encoding="utf-8", newline="")
        if _orig_mtime is not None:
            _os.utime(path, (_orig_mtime, _orig_mtime))

    return restore


#: ⚠️ 已评估但**不适合做变异**的守卫(2026-10-11 逐个看过)。
#:
#:   原因分三类, 都不是"守卫没用", 而是"这类守卫没有可破坏的产品分支":
#:     · 自带 canary 验真 —— 守卫自己就造违规文件证明检测器能红
#:       (test_bypass_guard: test_detector_can_go_red / test_detects_a_synthetic_bypass)
#:     · 属性断言 —— 对**输出**的约束(如"所有块前 100 字不得相同"),
#:       产品侧没有对应的判定分支, 变异它只能改测试本身
#:     · 纯静态/结构检查 —— 如"这文件必须能被 AST 解析"
#:   列出来是为了让"未进清单"这个状态有据可查, 而不是让它看起来像疏漏。
ALREADY_JUSTIFIED = {
    "tests/actions/test_bypass_guard.py": "自带 canary 验真",
    "tests/actions/test_exit_point_guard.py": "自带 canary 验真",
    "tests/evaluation/test_action_guards.py": "纯静态/结构检查(动作账本不变量)",
    "tests/test_chat_stream_logging_guard.py": "纯静态(日志不变量)",
    "tests/test_chunk_contract.py": "属性断言(分块输出形态), 无对应产品判定分支",
    "tests/test_isolation_guard.py": "conftest 自身行为, 变异它=变异测试脚手架",
    "tests/test_reexport_guard.py": "纯静态(转售面完整性)",
}


def _check_registry_freshness(covered: set[str]) -> list[str]:
    """找出**还没进变异清单**的新守卫文件。

    守卫纪律("新守卫必须证明自己能红")最常见的失效方式不是忘了做,
    而是**忘了登记** —— 新守卫写好了、测试也全绿, 但没人把它加进
    BEHAVIOR_MUTATIONS, 于是它从未被证明有效, 而流水线照样绿。

    这里做反向覆盖: tests/ 下凡是命名像守卫(guard/semantics/alignment/
    contract)的文件, 必须在清单里出现过, 否则点名报出。
    """
    import re as _re

    pattern = _re.compile(
        r"(guard|semantics|alignment|contract|bypass)", _re.IGNORECASE
    )
    tests_dir = BACKEND_ROOT / "tests"
    uncovered = []
    for path in sorted(tests_dir.rglob("test_*.py")):
        rel = path.relative_to(BACKEND_ROOT).as_posix()
        if rel in covered or rel in ALREADY_JUSTIFIED:
            continue
        # 只看"看起来像守卫"的, 不要求 tests/ 下每个文件都进清单
        if pattern.search(path.stem):
            uncovered.append(rel)
    return uncovered


def main() -> int:
    # ⚠️ ⚠️ 本脚本第一版**变异测试断言本身**(让 `assert X` 变成 `pass`),
    #    结论是"守卫变异后仍绿 → 它没在守"。**那个结论是错的**。
    #
    #    为什么错: 一条用例常有多条断言。`test_insert_is_followed_by_flush`
    #    断言的是「insert 被调用」+「flush 被调用」两条; 我只剥掉后者,
    #    前者照样成立 → 整条仍然绿 → 看起来像"守卫没在守"。
    #    但它**确实在守**: 手动删掉产品代码里那句 flush, 该用例立刻红。
    #
    #    ⭐ 正确做法: **变异它声称守的那个性质**(删产品代码里的 flush 调用),
    #    而不是变异断言。断言只是"检测器", 要证明检测器有效, 必须让
    #    **被检测的东西**坏掉 —— 否则测的是"检测器的一部分可不可删"。
    #
    #    下面 CHROMA_MUTATIONS 才是有效的变异; TEST_MUTATIONS 保留作为
    #    "哪些断言是冗余的"的参考(删掉它整条仍绿 ⇒ 该断言不唯一决定成败)。

    # ── 有效的变异: 破坏产品行为, 期望守卫变红 ──────────────────
    #: (名称, 产品文件, 正则, 替换, 期望变红的用例)
    BEHAVIOR_MUTATIONS = [
        (
            "Milvus flush 守卫（删掉产品里的 flush 调用）",
            BACKEND_ROOT / "app" / "retrieval" / "chroma_store.py",
            r"^(\s+)collection\.flush\(\)",
            r"\1pass  # 变异: 不 flush(数据写了但不可见)",
            ["tests/test_milvus_flush_guard.py"],
        ),
        (
            "metadata 动态列守卫（改回 JSON 串写入）",
            BACKEND_ROOT / "app" / "retrieval" / "chroma_store.py",
            r"^(\s+)row\.update\(_flatten_row_metadata\(meta\)\)",
            r"\1pass  # 变异: 不再摊平成动态列",
            ["tests/test_metadata_filterable_guard.py"],
        ),
        (
            "端口对齐守卫（改掉 vite 默认端口）",
            # ⚠️ vite.config.ts 在 **frontend/** 下, 不是 backend/ 下 ——
            #   写错会让脚本在收集 pristine 时就 FileNotFoundError(实测踩过)
            BACKEND_ROOT.parent / "frontend" / "vite.config.ts",
            r"'http://localhost:18000'",
            "'http://localhost:19000'",
            ["tests/test_backend_port_alignment.py"],
        ),
        (
            "假 LLM 守卫（改成一个不存在的工具名）",
            BACKEND_ROOT / "scripts" / "dev" / "fake_llm_server.py",
            r'tool_name="mcp_finance_server_submit_reimbursement"',
            'tool_name="不存在的工具名_XXX"',
            ["tests/test_fake_llm_scripts.py"],
        ),
        (
            "图谱权限绕过守卫（把空权限改回 None = 不过滤）",
            # ⚠️ 这是 P0 缺陷的原始形态: `[] if x is not None else None`。
            #    改成恒传 None 后, 零权限用户的全图查询不再被过滤。
            BACKEND_ROOT / "app" / "api" / "graph.py",
            r"^(\s+)permitted_doc_ids=list\(permitted\) if permitted is not None else None,",
            r"\1permitted_doc_ids=None,  # 变异: 恒传 None = 关闭权限过滤",
            ["tests/test_graph_permission_bypass.py"],
        ),
        (
            "BM25 重建守卫（去掉\"读回 0 条就中止\"防线）",
            # 防线 1: 读回 0 条时**中止并保留原索引**。去掉它 = 用空索引覆盖
            # 已有索引 → 关键词检索(错误码/工单号)彻底失效且不报错。
            BACKEND_ROOT / "app" / "ingestion" / "ingest.py",
            r"^(\s+)if not entries:",
            r"\1if False:  # 变异: 去掉\"读回 0 条就中止\"的防线",
            ["tests/test_ingest_bm25_rebuild_guard.py"],
        ),
        (
            "权限三态守卫（把空列表改写成 None = 关闭过滤）",
            # S2 缺陷的原始形态: `or None` 会把 `[]`(零权限)改成 `None`(不过滤)。
            # 后果方向与直觉相反 —— 最该被拦住的零权限用户反而拿到全量语料。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r'^(\s+)permitted_doc_ids=state\.get\("permitted_doc_ids"\),',
            r'\1permitted_doc_ids=state.get("permitted_doc_ids") or None,  # 变异',
            ["tests/test_permissions_semantics.py"],
        ),
    ]

    # ── 冗余断言分析(参考): 剥掉单条断言后整条是否仍绿 ────────────
    #: (名称, 测试文件, 正则, 替换, 该条用例)
    TEST_MUTATIONS = [
        (
            "[冗余分析] flush 断言: 剥掉后整条仍绿(因 insert 断言仍在)",
            BACKEND_ROOT / "tests" / "test_milvus_flush_guard.py",
            r"coll\.flush\.assert_called_once_with\(\)",
            "pass  # 变异: 剥掉单条断言",
            ["tests/test_milvus_flush_guard.py"],
        ),
    ]

    pristine: dict[Path, str] = {
        path: path.read_text(encoding="utf-8")
        for _, path, _, _, _ in BEHAVIOR_MUTATIONS + TEST_MUTATIONS
    }

    def _assert_all_restored() -> bool:
        dirty = [
            p for p, text in pristine.items()
            if p.read_text(encoding="utf-8") != text
        ]
        if dirty:
            print("[verify] ⚠️ 以下文件未还原, 正在恢复: "
                  + ", ".join(p.name for p in dirty))
            for p in dirty:
                p.write_text(pristine[p], encoding="utf-8")
        return not dirty

    # ── 清单覆盖度自检(报告, 不阻断) ────────────────────────────
    #   ⚠️ 不作为失败条件: 有些守卫是**纯静态检查**(例如"这个文件必须能被
    #     AST 解析"), 它们天然没有"破坏产品行为"这一步, 强行变异只会制造
    #     噪音。所以这里只点名提示, 由人决定要不要补变异项。
    covered = {t for _, _, _, _, tests in BEHAVIOR_MUTATIONS for t in tests}
    uncovered = _check_registry_freshness(covered)
    if uncovered:
        print("[verify] ℹ️ 以下守卫尚未进变异清单(未被证明有效, 也不阻断 CI):")
        for rel in uncovered:
            print(f"[verify]    · {rel}")

    # ── 基线: 不变异时必须全绿 ──────────────────────────────────
    all_tests = sorted({
        t for _, _, _, _, tests in BEHAVIOR_MUTATIONS for t in tests
    })
    failed, out = _run(all_tests)
    if failed:
        print("[verify] ❌ 基线就红, 变异验证无意义:")
        print(out[-500:])
        _assert_all_restored()
        return 2
    print("[verify] ✅ 基线绿: " + ", ".join(all_tests))

    ok = True

    # ── 逐一变异**产品行为**, 期望守卫变红 ────────────────────────
    for name, target, pattern, replacement, tests in BEHAVIOR_MUTATIONS:
        restore = _mutate(target, pattern, replacement, name)
        try:
            failed, out = _run(tests)
            print(f"[verify] {'✅' if failed else '❌'} 变异后变红: {name}")
            if not failed:
                ok = False
                print(out[-500:])
        finally:
            restore()

    # ── 冗余断言分析: 剥掉单条断言后整条是否仍绿 ────────────────
    for name, target, pattern, replacement, tests in TEST_MUTATIONS:
        restore = _mutate(target, pattern, replacement, name)
        try:
            failed, out = _run(tests)
            print(f"[verify] {'ℹ️' if not failed else '❗'} 剥断言后仍绿(该断言非唯一判据): {name}"
                  if not failed else
                  f"[verify] ❗ 剥断言后反而变红: {name}")
        finally:
            restore()

    _assert_all_restored()

    print("\n[verify] ==== 结论 ====")
    if ok:
        print("[verify] ✅ 全部守卫都**证明了自己能红** —— "
              "把被它们守的行为破坏掉, 它们确实会红, 不是永远绿的摆设")
    else:
        print("[verify] ⚠️ 有守卫在变异产品行为后仍绿 —— 它**根本没在守**对应性质")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
