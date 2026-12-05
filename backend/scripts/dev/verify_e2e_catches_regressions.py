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

import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# ⚠️⚠️ stdout/stderr 必须钉成 UTF-8(2026-10-22 实测踩到):
#   Windows 上 Python 的 stdout 默认编码是 GBK, 而本脚本会打印 ℹ️ / ⚠️ /
#   ✅ 这类**非 GBK 字符**。一旦输出被重定向到文件(脱离会话跑的标准做法),
#   第一次 print 就抛 UnicodeEncodeError —— 而且脚本是**在跑任何变异之前**
#   就死的(清单覆盖度自检那一行), 于是: 缓冲区里的输出在退出时再次编码失败
#   → **整轮结果全丢, 日志 0 字节**。
#   ⭐ 危害不是"崩了", 而是"崩了"与"跑完了"**看起来一样**(它没报任何错) ——
#   一次崩溃会被误读成"验证通过"。
#   修法: 一进来就把两个流重配成 UTF-8; errors="replace" 是兜底,
#   就算还有别的字符编不进去, 也不至于把输出整段丢掉。
#
# ⭐⭐ line_buffering=True 同样**必须**加(2026-10-23 实测补记):
#   只钉编码**不够** —— 输出被重定向到文件时 stdout 默认是**块缓冲**,
#   于是"跑到一半被中止/崩溃"与"还在跑"产生的日志**长得一模一样**:
#   都是 0 字节。实测: 脱离会话跑, 跑满 70 秒, 日志文件 0 字节,
#   而进程明明活着 —— 读日志的人无从判断它是"在跑"还是"崩了"。
#   加了 line_buffering 之后, 每行 print 立刻落盘 ⇒ 日志能当**进度条**看。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except (AttributeError, ValueError):  # pragma: no cover - 老解释器兜底
        pass

BACKEND_ROOT = Path(__file__).resolve().parents[2]
CHROMA = BACKEND_ROOT / "app" / "retrieval" / "chroma_store.py"
SHELL = BACKEND_ROOT / "mcp_servers" / "shell_server.py"

#: ⭐ 批次 7-Y: 落「精确 nodeid」的 pytest **插件**所在目录
#:   （单独放一个目录 ⇒ 加进 PYTHONPATH 的模块面最小, 不会遮蔽别的包）
CASE_PROBE_DIR = BACKEND_ROOT / "scripts" / "dev" / "_plugins"
#: 插件模块名（用 ``-p`` 显式挂上 ⇒ 不依赖插件自动加载）
CASE_PROBE_MODULE = "vrstaff_case_probe"


def _run(
    pytest_args: list[str],
    full_out: list[str] | None = None,
    probe_cases: list[str] | None = None,
) -> tuple[bool, str, bool]:
    """跑指定 pytest, 返回 (是否有失败, 输出尾部, 是否**真的**执行了测试)。

    ⚠️ 必须显式清掉 `PYTEST_CURRENT_TEST` 与 pytest 自身的 env: 子进程若继承
       父 pytest 的环境变量, 会走到 conftest 里"跳过预热"之类的分支, 让
       **基线也变红** —— 实测第一次跑就是"基线全红"的假象, 白查一轮。

    ⭐ 批次 7-Y: 额外挂一个**只读**的 pytest 插件, 把失败用例的**精确
       nodeid** 落成 JSON（`probe_cases` 里回传）——
       因为 pytest 的 ``FAILED <nodeid>`` 那行**反解不出** nodeid
       （参数化 id 带空格 ⇒ 截断; 带 " - " ⇒ 有歧义; 消息后缀时有时无），
       详见 ``scripts/dev/_plugins/vrstaff_case_probe.py`` 里的三个实测坑。
       ⚠️ 插件**加载失败**会让 pytest 直接启动失败 ⇒ 那一轮判为
          「未真正执行测试」⇒ 上游**点名跳过**（fail-closed）
          ⇒ 不会静默降级成「抽不到用例名」。
    """
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("PYTEST") and k not in {"PYTEST_CURRENT_TEST"}
    }
    # ⚠️⚠️ 这里曾经写的是 `= "0"`, 意图是"别关掉插件自动加载" ——
    #   但 pytest 判的是**字符串真值** (`os.environ.get(...)` 返回 "0" 仍是
    #   非空串 = 真), 于是插件自动加载被**关掉**了:
    #     pytest-asyncio 不加载 → `@pytest.mark.asyncio` 变成未知 marker →
    #     收集期直接报 "'asyncio' not found in `markers` configuration option"
    #   → 基线就红, 整个变异验证无从谈起(2026-10-21 实踩, 修好后见下)。
    #   正确写法是**空串**: 空串是假值 → 自动加载保持开启(默认行为)。
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = ""
    # ⚠️ 子进程输出含中文, 而 Windows 默认编码是 GBK —— 不钉死 UTF-8 的话,
    #   subprocess 的读取线程会抛 UnicodeDecodeError, 输出**整段丢失**,
    #   于是每次变异都报成"[未真正执行测试]" = **假阳性**(看着像"守卫抓到了
    #   变异", 其实什么都没跑)。实测踩过: 4 条变异全是假阳性。
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    # ⭐ 批次 7-Y: 让 pytest 能 import 到「落精确 nodeid」的插件, 并告诉它
    #   把名单写到哪。⚠️ PYTHONPATH 只**追加**（不覆盖）⇒ 外部环境不受影响。
    probe_path = Path(os.environ.get("TEMP") or ".") / f"vrstaff_case_probe_{os.getpid()}.json"
    env["VRSTAFF_CASE_PROBE_OUT"] = str(probe_path)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(CASE_PROBE_DIR), env.get("PYTHONPATH", "")]
    ).rstrip(os.pathsep)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            *pytest_args,
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            CASE_PROBE_MODULE,
        ],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
        env=env,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    # ⭐ 批次 7-X: 完整输出**可选**地交出去（默认 None ⇒ 老调用点零影响）
    #   ⇒ 调用方在**完整**输出上抽失败用例名（尾部窗口装不下多条失败）
    if full_out is not None:
        full_out.append(out)
    # ⭐ 批次 7-Y: 读回插件落的**精确** nodeid（读不到 ⇒ 空列表 ⇒ 由覆盖度
    #   计数暴露"抽取器失明", 而不是静默当成"没有失败用例"）
    if probe_cases is not None:
        probe_cases.extend(_read_probe_cases(probe_path))
    # ⭐⭐ 判据不能只看 returncode: "no tests ran"(路径写错/收集失败) 也让
    #   返回码非 0, 会被误判成"守卫抓到了变异" —— 那是**假阳性**, 会让人
    #   以为验证通过而其实什么都没验。实测踩过。
    #   用 \d+ 约束数字: 否则 "0 failed" 这种字样也会被当成"跑了测试"。
    ran = ("no tests ran" not in out) and bool(
        re.search(r"\d+ (passed|failed|error)", out)
    )
    if not ran:
        return False, f"[未真正执行测试] {out[-400:]}", False
    # ⭐⭐ 2026-10-23 实测: "变异把文件改坏了"必须在**完整**输出上判定,
    #   判定结论再**前缀**到返回窗口上(见 _window_with_broken_flag 的说明)。
    #   只看尾部窗口 ⇒ 标记词落在窗口外时会被读成"✅ 变异后变红" = **假红**。
    return proc.returncode != 0, _window_with_broken_flag(out), True


def _run_vitest(test_file: str, full_out: list[str] | None = None) -> tuple[bool, str, bool]:
    """跑前端 vitest 用例, 返回 (是否有失败, 输出尾部, 是否**真的**执行了测试)。

    ⭐ 为什么**直接调 node 而不是 npx**:
       npx / npm 在 Windows 上是 .cmd 批处理, CreateProcess 不能直接执行
       (要用 shell=True, 而那会引入引号与转义的另一堆坑)。
       `node node_modules/vitest/vitest.mjs` 走的是真正的 exe, 跨平台稳。

    ⚠️ 判据与 _run 同款: 返回码非 0 可能只是"没跑到测试"(路径写错 /
       收集期失败)。那种情况**不算**"守卫抓到了变异" —— 否则就是假绿。

    ⚠️⚠️⚠️ 2026-10-23 实测到的一个**假红**(本函数是它的现场):
       前端那条变异(办公室徽标)的替换串用了 **Python 风格的 `#` 注释** ⇒
       在 TypeScript 里是语法错误 ⇒ esbuild 转译失败 ⇒ vitest 收集到
       **0 个用例** ⇒ 返回码非 0 ⇒ 若只看返回码, 会被记成
       "✅ 变异后变红" —— 而守卫**一句断言都没执行**。
       ⭐ 根因有二, 都已修:
         ① 替换串必须**是该语言的合法语法**(TS 用 `//`, 不是 `#`);
         ② "变异把文件改坏了"必须在**完整**输出上判定(见 _BROKEN_SENTINEL),
            否则标记词("Transform failed")落在尾部窗口外时判定失明。
    """
    frontend = BACKEND_ROOT.parent / "frontend"
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        ["node", "node_modules/vitest/vitest.mjs", "run", test_file],
        cwd=str(frontend),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
        env=env,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    # ⭐ 批次 7-X: 完整输出**可选**地交出去（见 _run 的同名参数）
    if full_out is not None:
        full_out.append(out)
    ran = ("No test files found" not in out) and bool(
        re.search(r"\d+ (passed|failed)", out)
    )
    if not ran:
        return False, f"[未真正执行测试] {out[-400:]}", False
    # ⭐⭐ 与 _run 同款: 在**完整**输出上判"变异把文件改坏了", 结论前缀到窗口上。
    return proc.returncode != 0, _window_with_broken_flag(out), True


def _run_tests(
    tests: list[str],
    full_out: list[str] | None = None,
    probe_cases: list[str] | None = None,
) -> tuple[bool, str, bool]:
    """按用例文件的后缀选跑器: .py → pytest, .ts/.tsx → vitest。

    返回 (是否有失败, 输出拼接, 是否**真的**执行了测试)。

    ⚠️ 为什么不加第六个字段给每条变异写"用哪个跑器":
       用例文件的扩展名已经**唯一**决定跑器(后端守卫全是 .py, 前端守卫
       全是 .ts/.tsx), 加字段等于让人有机会写错 —— 而写错的后果是
       "用 pytest 去跑一个 vitest 文件", 收集期失败, 返回码非 0,
       于是被误判成"守卫抓到了变异" = 假绿。
    """
    frontend_tests = [t for t in tests if t.endswith((".ts", ".tsx"))]
    backend_tests = [t for t in tests if t not in frontend_tests]
    failed = False
    # ⭐ "是否真的执行了测试"必须**单独**传出来(2026-10-23 实测补记):
    #   "没跑到测试"与"跑完了没红"都表现为 failed=False, 只看 failed 的话,
    #   前者会被读成后者 = **假阴性**(守卫是好的, 结论说它没在守)。
    #   实测: 干净 checkout 里没有 frontend/node_modules 时, 前端那条变异正好命中。
    executed = True
    chunks: list[str] = []
    if backend_tests:
        f, out, e = _run(backend_tests, full_out, probe_cases)
        failed = failed or f
        executed = executed and e
        chunks.append(out)
    for t in frontend_tests:
        f, out, e = _run_vitest(t, full_out)
        failed = failed or f
        executed = executed and e
        chunks.append(out)
    return failed, "\n".join(chunks), executed


#: 变异**自身**把文件改坏时的输出特征 —— 这类失败**不能**算"守卫抓到了变异"。
#: ⚠️ 为什么必须区分: pytest 返回码非 0 有两种完全不同的原因:
#:   (a) 守卫的断言失败 → 这才是"守卫能红"的证据;
#:   (b) 收集期就炸了(语法错误/导入失败) → 守卫**根本没跑**,
#:      但返回码照样非 0 → 脚本会打印"✅ 变异后变红"。
#:   (b) 是假绿: 它证明的只是"文件被改坏了", 不是"守卫守住了这个性质"。
#:   实测: 清单里 9 条替换串写了转义引号(\"), 落盘后是语法错误 ——
#:   这 9 条一直是靠 (b) 在"通过"的, 从来没证明过自己。
#:
#: ⚠️⚠️ 2026-10-22 拆成两类 —— **异常类名必须带冒号/括号才算命中**:
#:   守卫的**断言文案**里常会提到异常类名(比如提示语写"try/except 兜住
#:   导入失败"或"否则用户第一次用到就撞 ImportError")。旧实现是整段输出
#:   里 `in` 一下就算数 ⇒ 守卫**正确地红了**却被读成"变异把文件改坏了",
#:   于是这条变异**不算数**、整轮报失败(方向是保守的, 不会放行假绿,
#:   但会让人以为自己的新守卫证明不了自己)。
#:   真 traceback 里异常类名后面一定跟着 ":"(如 "ModuleNotFoundError: No
#:   module named 'x'"), 断言文案里则是句子里提到它 —— 用这个差别区分。
#: ⭐ 哨兵（2026-10-23 加）: 跑器手里有**完整**输出 ⇒ 它在完整输出上判出
#:   "变异把文件改坏了", 再把这个结论**前缀**到返回窗口上 ⇒ 调用方在窗口上
#:   也能判出来（否则标记词落在尾部窗口外时 ⇒ 假红, 见 _run_vitest 的说明）。
#:
#: ⭐⭐⭐ 2026-10-23 批次 7-M 再修: 哨兵**不参与**"是否坏了"的判定 ——
#:   它只是**跑器自己加的前缀**, 调用方用 startswith 判即可。
#:   此前它被放进了 _BROKEN_MUTATION_MARKERS（全文扫描）⇒
#:   **守哨兵的那个守卫**, pytest 会把常量的 repr 一并打进失败输出
#:   （`where '[变异把文件改坏了]' = vm._BROKEN_SENTINEL`）
#:   ⇒ 它把自己判成"变异把文件改坏了" ⇒ 明明红了 2 条断言却被记成
#:   "守卫根本没跑" ⇒ 整轮 rc=1（实测踩到, 见报告 §22）。
_BROKEN_SENTINEL = "[变异把文件改坏了]"

#: ⭐ "文件被改坏"的标记词 —— 只在**没有失败计数**时才 consulted（见 _is_broken_mutation）。
#: ⚠️ 这里面的词**不许**是守卫的断言文案可能出现的字符串
#:   （否则守卫自己的失败输出会把这条变异判成"自己坏了"）。
_BROKEN_MUTATION_MARKERS = (
    "error during collection",
    # ⭐ pytest 收集期报错的**原样**措辞是 "ERROR collecting tests/xxx.py"
    #   (大写 ERROR + collecting), 与上面那个小写形态是同一件事的两种写法。
    "ERROR collecting",
    "INTERNALERROR>",
    # ⭐ vitest 侧的对位物: 前端用例收集失败时它说 "Failed to load" /
    #   "Transform failed", 而守卫**根本没跑** —— 与 (b) 同类的假绿。
    "Failed to load",
    "Transform failed with",
    "No test files found",
)

#: 异常类名标记 —— 必须**紧跟冒号**才算"变异把文件改坏了"
#: （真 traceback 一定是 "ModuleNotFoundError: No module named 'x'" 这种形状;
#:   断言文案里提到类名时后面跟的是别的字符, 比如 "try/except ImportError(可降级)"）
_EXCEPTION_MARKERS = (
    "SyntaxError:",
    "ImportError:",
    "ModuleNotFoundError:",
)

#: ⭐ ANSI 转义序列 —— vitest 的输出带颜色, 不剥掉的话行首就不是 "FAIL" / "Tests"。
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

#: ⭐⭐ "守卫**真的**跑了并失败"的证据 = **跑器自己的失败计数摘要**:
#:   pytest(-q): "2 failed, 300 passed in 5.2s"
#:   vitest:     "Tests  1 failed | 22 passed (23)"
#: ⚠️ 为什么不用 "FAILED <路径>" 行: vitest 在**用例文件加载失败**时也会打
#:   " FAIL  tests/xxx.test.tsx" ⇒ 用它判会把"文件坏了"读成"守卫红了"。
_FAILED_COUNT_RES = (
    re.compile(r"(?m)^\d+ failed\b"),
    re.compile(r"Tests\s+\d+ failed"),
)


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _failed_test_names(out: str) -> list[str]:
    """从**完整**输出里抽出「失败的用例名」（**纯函数** ⇒ 守卫能直接断言它）。

    ⭐ 为什么要有它: 7-W 之后要回答「**每条变异究竟打红了哪几条用例**」，
    而那个答案**应该被测出来**，不该靠人写映射表。
    ⇒ 做法: 变异跑完后从输出里抽失败用例名 ⇒ 落进成本制品 ⇒
    「只跑目标用例」（下一批 7-X）就有**实测的**映射可用。

    ⚠️ 同时兼容两种跑者的输出格式（**行形来自 2026-10-24 实测**，不是猜的）:
      · pytest: ``FAILED tests\\test_x.py::test_name - AssertionError: ...``
        ⇒ 取 ``tests/test_x.py::test_name``
        ⚠️⚠️ **pytest 在 Windows 上用反斜杠**（实测）⇒ 必须归一化成 ``/``,
          否则同一个用例在「映射表」与「命令行 nodeid」里长得不一样 ⇒ 过滤匹配 0 条。
      · vitest: ``FAIL  tests/x.test.tsx > suite > case name``
        ⇒ 取 ``tests/x.test.tsx > suite > case name``
        ⚠️⚠️ **vitest 的这行带 ANSI 颜色码**（实测）⇒ 必须先剥 ANSI。

    ⚠️ **只认行首的标记词**（``FAILED`` / ``FAIL``）⇒ 不会把断言**文案**里
      出现的 "FAIL" 当成一条失败用例（守卫的失败输出里常带这些词）。

    ⭐ 剥 ANSI 复用**已有的** `_strip_ansi`（本文件里唯一的 ANSI 出口）——
      不另造一个正则: 两个同名 `_ANSI_RE` 会**后定义覆盖先定义**
      ⇒ 抽出来的行为取决于它们在文件里的**先后顺序** ⇒ 隐患。
    """
    names: list[str] = []
    for raw in out.splitlines():
        line = _strip_ansi(raw).strip()
        if not line:
            continue
        m = re.match(r"^FAILED\s+(\S+)", line)
        if m:
            # ⚠️⚠️ **只归一化「路径那一段」** —— 不是整条 nodeid。
            #   实测踩到（2026-10-24）: pytest 的**参数化** nodeid 里,
            #   非 ASCII 参数会被转义成 ``\u62a5`` 这种形态 ⇒ 而
            #   ``replace("\\", "/")`` 会把那些**转义里的反斜杠**也换成正斜杠
            #   ⇒ nodeid 被**损坏**（``[\u62a5]`` → ``[/u62a5]``）
            #   ⇒ 拿它当过滤器必然匹配 0 条 ⇒ **门禁静默失效**。
            # ⇒ 只对 ``::`` **之前**的路径部分做替换, 参数部分**原样保留**。
            node = m.group(1)
            path, sep, rest = node.partition("::")
            names.append(path.replace("\\", "/") + sep + rest)
            continue
        m = re.match(r"^FAIL\s+(\S+\.(?:ts|tsx))\s*>\s*(.+)$", line)
        if m:
            names.append(f"{m.group(1)} > {m.group(2).strip()}")
    return names


def _read_probe_cases(path: Path) -> list[str]:
    """读回 pytest 插件落的**精确** nodeid 名单（读不到 ⇒ 空列表）。

    ⭐ 为什么要「读不到就当空」而不是「抛错」:
      名单为空时, 上游的覆盖度计数（`red_entries_with_cases` <
      `red_entries`）会**当场暴露**抽取器失明 ⇒ 不需要在这里炸;
      而在这里炸会把「这一条变异没点名到用例」升级成「整轮跑不完」。
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [str(x) for x in data if isinstance(x, str) and x]


def _normalize_pytest_nodeid(nodeid: str) -> str:
    """把 pytest 的 nodeid 归一化成「**可选用例形态**」（纯函数）。

    ⭐ 只归一化 ``::`` **之前**的路径那一段（Windows 反斜杠 → "/"）,
      参数部分**原样保留** —— 参数化 id 里的 ``\\uXXXX`` 转义与**空格**
      都不能动（动了 nodeid 就**损坏** ⇒ 命令行选不中）。
    """
    path, sep, rest = nodeid.partition("::")
    return path.replace("\\", "/") + sep + rest


def _merge_cases(probe_cases: list[str], text_cases: list[str]) -> list[str]:
    """「pytest 精确名单」与「文本抽取名单」的**合并**（纯函数）。

    ⭐ 为什么不无脑合并: pytest 的**文本**抽取在「参数化 id 含空格」时
      会**截断**（实测: ``test_x[\\u62a5\\u9500\\u91d1\\u989d 5001 ...]``
      被切成 ``test_x[\\u62a5\\u9500\\u91d1\\u989d``）⇒ 混进来就是一堆
      **残缺**的用例名 ⇒ 映射表指向根本选不中的东西
      ⇒ 阶段二「只跑目标用例」会匹配 0 条 ⇒ **门禁静默失效**。
    ⇒ 所以: pytest 形态（"::"）**只认**结构化来源（report.nodeid）;
      vitest 形态（" > "）只认文本抽取（vitest 的 FAIL 行不会被截断）。
    """
    out: list[str] = []
    for case in list(probe_cases) + [c for c in text_cases if " > " in c]:
        if case and case not in out:
            out.append(case)
    return out


def _js_regex_escape(text: str) -> str:
    """把一段文字转成 **JS 正则**里的字面量（纯函数）。

    ⚠️ 不用 Python 的 ``re.escape``: 它会把**空格**也转义成 ``\\ ``
      ⇒ 依赖 JS 正则的 "identity escape" 这个边角行为。
    ⇒ 只转义真正的正则元字符。
    """
    return re.sub(r"([.*+?^${}()|[\]\\])", r"\\\1", text)


def _selector_for_case(case: str) -> list[str]:
    """把一条用例名翻译成**可直接喂给跑器的命令行选择器**（纯函数）。

    ⭐ 两种跑器的**选择形态不一样**（2026-10-24 实测）—— 别拿同一条规则:
      · **pytest**: 过滤形态 = **整条 nodeid**
        （``tests/x.py::C::test[param]``）⇒ 选择器 = ``[case]``
        （nodeid 里的空格/``\\uXXXX`` 转义/方括号都**原样**带上）。
        实测: 用精确 nodeid 能在命令行上**精确选中 1 条**。
      · **vitest**: ``-t`` 匹配的是 ``getTaskFullName`` ——
        **suite 路径 + 用例名、用空格连接、不含文件**
        （@vitest/runner ``chunk-tasks.js``）⇒ 且它是**正则 + 子串匹配**
        ⇒ 必须**转义 + 锚定**; 否则用例名里的 ``(`` ``)`` ``*``
        会让正则失配（实测 5/5 选不中 ⇒ 全量被 skip）。
        ⇒ 还要把文件路径作为**位置参数**一起给（vitest 需要先定位文件）。
    """
    if "::" in case:
        return [case]
    if " > " in case:
        parts = case.split(" > ")
        file_name = parts[0]
        full_name = " ".join(parts[1:])
        return [file_name, "-t", "^" + _js_regex_escape(full_name) + "$"]
    return [case]


def _cases_for_verdict(
    verdict: str,
    full_out: list[str],
    probe_cases: list[str] | None = None,
) -> list[str]:
    """「红 ⇒ 点名打红了哪几条用例」这条**接线**（纯函数 ⇒ 守卫能直接断言它）。

    ⭐ 为什么要单独抽出来: `_failed_test_names` 只管「怎么抽」,
      而「**什么时候**该抽」是另一条独立性质 ——
      绿/坏/没跑成**都不该**点名用例（点名了就等于替它们背书:
      "这条守卫打红了 X 用例" 会被读成真话, 而它压根没红）。
    ⇒ 抽成纯函数后, 守卫可以**直接断言三种判定各自的产出**,
      不必跑整轮变异。

    ⚠️ `full_out` 是**完整**输出的分段列表（尾部窗口装不下多条失败）。
    ⭐ 批次 7-Y: `probe_cases` 是 pytest **插件**落的精确 nodeid ——
      pytest 侧以它为准（文本抽取在参数化 id 带空格时会截断），
      vitest 侧仍用文本抽取。
    """
    if verdict != "red":
        return []
    return _merge_cases(
        [_normalize_pytest_nodeid(c) for c in (probe_cases or [])],
        _failed_test_names("\n".join(full_out)),
    )


def _entry_record(
    *,
    name: str,
    tests: list[str],
    seconds: float,
    ran: bool,
    verdict: str,
    cases: list[str],
) -> dict:
    """一条变异的**逐条记录**（纯函数 ⇒ 守卫能直接断言它带 `cases`）。

    ⭐⭐ 为什么连「记录长什么样」都要抽出来（2026-10-24 批次 7-X 实测踩到）:
      这条记录是**循环里**造的，而守卫原先只测了制品构建器
      （拿**合成**的记录喂给它）⇒ 于是有一条专属变异
      「把记录里的 `cases` 字段改名」**打偏了** ——
      它改的是循环里的字典，守卫**一条断言都没碰到** ⇒ 变异**仍绿**
      ⇒ 那条变异**什么都没证明**（而且症状是"守卫坏了"，真相是"变异打偏了"）。

    ⇒ 抽成纯函数后:
      ① 守卫能**直接断言**记录带 `cases` ⇒ 那条变异有东西可打;
      ② 记录与制品之间的**形状契约**也被守卫盯住（见守卫里的断言）。
    """
    return {
        "name": name,
        "tests": list(tests),
        "seconds": round(float(seconds), 3),
        "ran": bool(ran),
        "verdict": verdict,
        # ⭐ 批次 7-X: 这条变异**打红了哪几条用例**（实测）
        "cases": list(cases),
    }


def _has_failed_count(out: str) -> bool:
    """输出里有没有"确实跑了并且有失败的用例"的计数摘要。"""
    text = _strip_ansi(out)
    return any(rx.search(text) for rx in _FAILED_COUNT_RES)


def _has_broken_marker(out: str) -> bool:
    """输出里有没有"文件被改坏(守卫根本没跑)"的标记。"""
    text = _strip_ansi(out)
    if any(marker in text for marker in _BROKEN_MUTATION_MARKERS):
        return True
    return any(marker in text for marker in _EXCEPTION_MARKERS)


def _is_broken_mutation(out: str) -> bool:
    """输出是否说明"变异把文件改坏了"(而不是"守卫断言失败")。

    ⭐⭐ **判据顺序是这次修复的核心**(2026-10-23 批次 7-M 实测):
      先看"**确实有失败的用例**"(跑器的失败计数摘要) ⇒ 有 ⇒ 这就是
      **守卫红了**, 哪怕断言文案里恰好出现了 "Transform failed" 之类的字样;
      只有在**没有**失败计数的前提下, 才去查"文件坏了"的标记。
      ⇒ 否则"守卫的断言文案里提到了某个标记词"就会把自己判成"文件坏了"
        (实测踩到: 守哨兵的那个守卫把哨兵常量的 repr 打进了输出)。

    ⚠️ 哨兵**不在**标记集合里 —— 它是**跑器加的前缀**, 由调用方用
      startswith 判（见 _classify_mutation）。
    """
    if _has_failed_count(out):
        return False
    return _has_broken_marker(out)


def _classify_mutation(failed: bool, out: str) -> str:
    """把一次变异跑的结果分成三类 —— **纯函数**, 可被守卫直接断言。

    · ``"broken"``: 文件被改坏, 守卫**根本没跑** ⇒ 这条变异**不算数**
    · ``"red"``:    守卫真的跑了并失败 ⇒ 这才叫「守卫能红」
    · ``"green"``:  没红 ⇒ 守卫根本没在守这个性质

    ⭐ 判据只看**窗口的前缀**: 跑器判定"文件坏了"时会把哨兵**前缀**到窗口上
    ⇒ 调用方据此判"broken"; **不做全文扫描** ——
    全文扫描会被守卫自己的断言文案带偏(见 _is_broken_mutation 的说明)。
    """
    if failed and out.startswith(_BROKEN_SENTINEL):
        return "broken"
    if failed:
        return "red"
    return "green"


def _render_coverage(t: dict) -> str:
    """渲染「变红 N 条(其中点名用例 M 条)」这一段（**纯函数** ⇒ 守卫直接断言）。

    ⭐ 为什么单独抽出来: 这一段是「**抽取器有没有失明**」的**唯一可见处** ——
      判红却抽不到用例名时，M 会小于 N ⇒ 差异**当场**出现在 CI 日志里。
    ⇒ 抽成纯函数后，守卫能**直接断言**「失明时 M=0」，
      而不必去跑整轮变异。
    """
    red = t["red_entries"]
    named = t["red_entries_with_cases"]
    return f"变红 {red} 条(其中点名用例 {named} 条)"


def _render_timing_line(artifact: dict, out_path: str) -> str:
    """渲染成本制品那一行（**纯函数** ⇒ 守卫能拿**真实渲染出来的行**去撞闸门）。

    ⚠️⚠️ 这行**刻意不含"跳过"二字**, 也不以 ``"[verify] ℹ️ "`` 开头
      ⇒ 不会被 CI 那道"跳过闸门"命中（那行判的是"性质完全没被验证"，
      而成本制品只是观测）。
      ⚠️ 这条性质**必须被测出来**，不能只靠注释 ⇒ 见
      backend/tests/test_mutation_timing_artifact_guard.py。

    ⭐ 批次 7-X: 顺带把「**变红条数 / 其中点名了用例的条数**」也印出来
      ⇒ 抽取器一旦在 CI 上**静默失明**（判红却抽不到用例名），
      日志里**当场**看得见「变红 72 条(其中点名用例 0 条)」
      ⇒ 不用去翻 JSON 才知道出了事。
      ⚠️ 两个数必须**都**印 ⇒ 只印一个就看不出是"没红"还是"抽不到"。
    """
    t = artifact["totals"]
    return (
        f"[verify] ⏱ 成本制品: 已测 {t['measured_entries']} 条 / "
        f"合计 {t['measured_seconds']:.1f} 秒 / "
        f"每条 {t['measured_seconds_per_entry']:.2f} 秒 / "
        f"{_render_coverage(t)} → {out_path}"
    )


#: 成本制品的 schema 版本 —— 字段变了就 +1, 让消费方能分辨
#: ⭐ 2026-10-24 批次 7-X: **1 → 2** —— 每条记录多了 `cases`（打红了哪几条用例），
#:   `totals` 多了 `red_entries` / `red_entries_with_cases`。
TIMING_ARTIFACT_SCHEMA = 2


def _build_timing_artifact(
    timings: list[dict],
    *,
    shard_label: str | None = None,
    entries_total: int = 0,
    baseline_seconds: float = 0.0,
    mutation_seconds: float = 0.0,
) -> dict:
    """把逐条计时汇总成**成本制品**（纯函数 ⇒ 守卫能直接断言它）。

    ⚠️⚠️ **fail-closed**: `ran=False` 的条目**不进**求和。
      "没跑成的样本"若以极短耗时混进成本表, 就是一行**看不出问题**的假数据
      ⇒ 比"表里少一行"危险得多(后者一眼看得出)。
      ⇒ 所以它们单独进 `not_ran`, 且 `totals.measured_seconds` **不含**它们。

    ⭐ 为什么要有这个制品: `per_entry_seconds` 之前是 ci.yml 里的**人肉常数**
      ⇒ 7-V 实测证明「加贵条目 ≠ 加 N × 均价」⇒ 想回答"每加一条值不值",
      成本必须能**从数据算出来** ⇒ 不能再靠人肉常数。
    """
    measured = [t for t in timings if t.get("ran")]
    not_ran = [t for t in timings if not t.get("ran")]
    total = sum(float(t.get("seconds", 0.0)) for t in measured)
    # ⭐ 按**被测文件**归因: 205/214 条只挂 1 个文件 ⇒ 归因是**精确**的;
    #   挂 2 个文件的 9 条 ⇒ 它的耗时记在这两个文件上(标注 files>1)。
    by_file: dict[str, dict] = {}
    for t in measured:
        files = list(t.get("tests") or [])
        if not files:
            continue
        for f in files:
            slot = by_file.setdefault(f, {"entries": 0, "seconds": 0.0})
            slot["entries"] += 1
            slot["seconds"] += float(t.get("seconds", 0.0))
    slowest = sorted(measured, key=lambda t: -float(t.get("seconds", 0.0)))[:10]
    return {
        "schema": TIMING_ARTIFACT_SCHEMA,
        "shard": shard_label,
        "entries_total": entries_total,
        "totals": {
            "measured_entries": len(measured),
            "not_ran_entries": len(not_ran),
            "measured_seconds": round(total, 3),
            "measured_seconds_per_entry": (
                round(total / len(measured), 3) if measured else 0.0
            ),
            "baseline_seconds": round(float(baseline_seconds), 3),
            "mutation_seconds": round(float(mutation_seconds), 3),
            # ⭐ 批次 7-X: 「打红了哪几条用例」的覆盖度 ——
            #   red 的条目**必须**点名 ≥1 条用例 ⇒ 0 条说明抽取失明 ⇒ 门禁该知道
            "red_entries": sum(1 for t in measured if t.get("verdict") == "red"),
            "red_entries_with_cases": sum(
                1 for t in measured if t.get("verdict") == "red" and t.get("cases")
            ),
        },
        "by_file": {
            f: {"entries": v["entries"], "seconds": round(v["seconds"], 3)}
            for f, v in sorted(by_file.items(), key=lambda kv: -kv[1]["seconds"])
        },
        "slowest": [
            {
                "name": t.get("name"),
                "tests": list(t.get("tests") or []),
                "seconds": round(float(t.get("seconds", 0.0)), 3),
                "verdict": t.get("verdict"),
            }
            for t in slowest
        ],
        "measured": [
            {
                "name": t.get("name"),
                "tests": list(t.get("tests") or []),
                "seconds": round(float(t.get("seconds", 0.0)), 3),
                "ran": bool(t.get("ran")),
                "verdict": t.get("verdict"),
                # ⭐ 批次 7-X: 这条变异**打红了哪几条用例**（实测）
                "cases": list(t.get("cases") or []),
            }
            for t in measured
        ],
        "not_ran": [
            {
                "name": t.get("name"),
                "tests": list(t.get("tests") or []),
                "seconds": round(float(t.get("seconds", 0.0)), 3),
                "ran": bool(t.get("ran")),
                "verdict": t.get("verdict"),
                "cases": list(t.get("cases") or []),
            }
            for t in not_ran
        ],
    }


def _window_with_broken_flag(out: str, width: int = 1200) -> str:
    """给调用方看的输出窗口; 若**完整**输出里出现"变异把文件改坏了"的标记,
    就在窗口前**加上哨兵前缀**。

    ⭐⭐ 为什么要这么绕(2026-10-23 实测踩到的**假红**):
      跑器返回给调用方的只有**尾部窗口**(原来 800 字符), 而调用方正是用
      这个窗口判"变异把文件改坏了"。⇒ 标记词("Transform failed")落在
      窗口**之外**时判定为 False ⇒ 一条"文件被改坏、守卫一句断言都没执行"
      的变异被记成 "✅ 变异后变红" ⇒ **假红**(守卫其实什么也没证明)。

      ⇒ 修法: 判定放在**跑器**里做(那时完整输出还在手上), 再把结论
        **前缀**到窗口上 ⇒ 调用方在窗口上也能判出来。

    ⚠️ 这条是**纯函数** ⇒ 可以被守卫直接断言(见
      backend/tests/test_mutation_broken_detection_guard.py)。
    """
    window = out[-width:]
    if _is_broken_mutation(out):
        window = _BROKEN_SENTINEL + " " + window
    return window


#: ⭐ 本次运行**实际变异过**的文件 → 当时写下的**变异态字节**。
#:
#: 用途（2026-10-22 加）：兜底还原必须区分
#:   「我留下的变异态」与「别人在我运行期间写的改动」——
#:   前者该还原, 后者**绝不能碰**（碰了就是毁掉别人的工作, 实测真发生过:
#:   别人的 5 个在途文件被写回启动快照, 而启动快照恰好 == HEAD,
#:   于是 git status 显示干净、零信号, 双方都查不出发生过什么）。
#:
#: 判据: 当前字节 == 本表里的变异态 ⇒ 是我的残留 ⇒ 还原;
#:        两边都不等 ⇒ 有人改过 ⇒ 只报告, 不动手。
MUTATED_SNAPSHOTS: dict[Path, bytes] = {}


def _restore_leftover_mutations(
    pristine: dict[Path, bytes],
) -> tuple[list[Path], list[Path]]:
    """把**本次运行留下的变异态**还原, 并把"别人改过的文件"单独报出来。

    返回 (dirty, foreign):
      dirty   —— 仍是变异态、且能证明是本次运行留下的 ⇒ 已就地还原;
      foreign —— 当前内容既不是 pristine 也不是本次的变异态
                 ⇒ **有人在我运行期间改了这个文件** ⇒ 只报告, **绝不写回**。

    ⚠️⚠️ 这一层区分是 2026-10-22 补的。此前兜底逻辑是
    「当前字节 != 启动快照 ⇒ 未还原 ⇒ 写回启动快照」——
    那个判据会把**别人并发写的改动**当成"我没还原干净"而**主动摧毁**它,
    而且写回的是 HEAD 内容 ⇒ git status 显示干净 ⇒ **零信号**。

    ⭐ 抽成模块级函数（而不是留在 main() 的闭包里）是为了**可测**:
    守卫 tests/test_mutation_script_restore_scope_guard.py 直接调它,
    证明"别人的改动不会被写回"这件事真的成立。
    """
    dirty: list[Path] = []
    foreign: list[Path] = []
    for path, data in pristine.items():
        try:
            current = path.read_bytes()
        except OSError:
            continue
        if current == data:
            continue  # 本来就没脏
        mutated = MUTATED_SNAPSHOTS.get(path)
        if mutated is not None and current == mutated:
            dirty.append(path)  # 我留下的变异态 → 该还原
        else:
            foreign.append(path)  # 有人改过 → 只报告
    for path in dirty:
        try:
            path.write_bytes(pristine[path])
        except OSError:
            pass
    return dirty, foreign


class _AnchorMiss(Exception):
    """变异锚点在本 checkout 里**不存在** ⇒ 这条变异在此不适用。

    ⭐ 为什么单独一个异常类型, 而不是复用 AssertionError:
      锚点没匹配到**不是**"变异写错了", 而是"这条变异针对的代码在这个
      checkout 里不存在" —— 最常见的原因是它指向**别人还没提交的在途改动**
      (实测: 某条变异指向 app/tasks/repo.py 里一段只有未提交版本才有的代码,
      干净 checkout 里锚点不匹配 → 旧行为直接 AssertionError → **整轮崩**,
      后面所有变异一条没跑, 结论段都没打印出来)。

      处置: **跳过并点名**(与"目标文件不存在"同一处置), 而不是崩掉 ——
      崩掉会让本轮**0 结果**, 前面几十条变异全白跑, 而"这条不适用"是个
      局部事实。⚠️ 但要**说出来**(且在结论里点名), 否则"锚点写错了"会被
      当成"不适用"静默溜过去 —— 那种情况下那条性质其实没被验证。
    """


#: TS/TSX 侧的"落盘前语法预检"用 esbuild(frontend 的 devDependency)。
#: ⚠️ 缓存: 同一个 loader 的"检查器本身能不能用"只探一次(每条变异起一次
#:   node 进程约 250ms; 828 条全跑就是几分钟, 值得缓存)。
_ESBUILD_PROBE: dict[str, bool] = {}

#: esbuild 的 loader 与文件后缀的对应。⚠️ `.ts` 必须用 `ts` 而不是 `tsx` ——
#:   `tsx` 会把 `foo<T>(x)` 里的 `<T>` 当成 JSX 标签 ⇒ 合法的 TS 泛型被判成语法错
#:   ⇒ **假阳性**。所以 `.ts`→`ts` / `.tsx`→`tsx` / `.js`→`jsx` / `.jsx`→`jsx`。
_ESBUILD_LOADERS = {".ts": "ts", ".tsx": "tsx", ".js": "jsx", ".jsx": "jsx"}

#: 一次性把文本喂给 esbuild 的 node 脚本(用 stdin 传内容, 避免临时文件)。
_ESBUILD_SCRIPT = (
    "const esbuild=require('esbuild');"
    "let s='';process.stdin.setEncoding('utf8');"
    "process.stdin.on('data',d=>s+=d);"
    "process.stdin.on('end',()=>{try{"
    "esbuild.transformSync(s,{loader:process.argv[1],sourcefile:'mutation.tsx'});"
    "process.stdout.write('OK');"
    "}catch(e){const f=(e&&e.errors&&e.errors[0])||{};"
    "process.stdout.write('ERR '+(f.text||e.message||String(e)));process.exit(3);}});"
)


def _esbuild_error(text: str, loader: str) -> str | None:
    """用 esbuild 解析一段 TS/TSX 文本, 返回错误描述(None = 语法没问题)。

    ⚠️ node / esbuild 不可用时返回 None(= "没意见") 而不是抛错 ——
       预检是**加固**, 不是依赖; 缺了它整轮仍能跑(只是少了这层网)。
    """
    root = BACKEND_ROOT.parent / "frontend"
    if not (root / "node_modules" / "esbuild").is_dir():
        return None
    try:
        proc = subprocess.run(
            ["node", "-e", _ESBUILD_SCRIPT, loader],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=60,
            cwd=str(root),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode == 0:
        return None
    return proc.stdout.decode("utf-8", "replace").strip()[:400] or "esbuild 解析失败"


def _precheck_ts_syntax(path: Path, original: str, mutated: str) -> None:
    """落盘前用 esbuild 验一遍 TS/TSX 的语法(纯守门, 不改文件)。

    ⚠️⚠️ 为什么 .py 有 ``compile()`` 预检而 TS/TSX 一直缺:
      · .py 语法错 ⇒ pytest **收集期**就炸 ⇒ 守卫**根本没跑** ⇒
        "返回码非 0" 会被误当成"守卫抓到了变异" ⇒ **假绿**。
      · TS/TSX 一模一样(vitest 收集期就炸), 但框架没有等价预检
        ⇒ 实测踩到(2026-10-30 批次 8-O): 替换串里把字面引号写成 ``\"``
          (正则式转义), 而替换是**逐字插入**目标文件的(只手工回填 ``\\1``)
          ⇒ 落进 .tsx 就是"反斜杠+引号" ⇒ esbuild 收集期报错
          ⇒ 那条变异**整轮白跑**, 而且看起来像"守卫没红"。

    ⇒ 这里在**落盘前**就拦住, 并把根因写进错误信息。

    ⚠️⚠️ **必须先拿原始文件校准**: 有的文件用的语法 esbuild 这版解析不了
      (或 loader 选错) ⇒ 原始文件本身就报错 ⇒ 此时预检对它是**不可信的**
      ⇒ 跳过预检, 而不是拿一个假阳性去卡住整轮。
    """
    loader = _ESBUILD_LOADERS.get(path.suffix)
    if loader is None:
        return
    if loader not in _ESBUILD_PROBE:
        # 校准: 原始文件解析不了 ⇒ 这个文件不在预检的射程内
        _ESBUILD_PROBE[loader] = _esbuild_error(original, loader) is None
    if not _ESBUILD_PROBE[loader]:
        return
    err = _esbuild_error(mutated, loader)
    if err is None:
        return
    raise AssertionError(
        f"变异把 {path.name} 改成了语法错误, 守卫将无法运行(会变成假绿): {err}\n"
        f'    ⚠️ 替换串是**逐字插入**目标文件的(只手工回填 \\1) —— '
        f'想写字面引号要直接写 ", 不要写 \\"(正则式转义会原样落进文件)。'
    )


def _mutate(path: Path, pattern: str, replacement: str, label: str, probe: str = ""):
    """按**正则**临时替换文件里的一处, 返回还原函数。

    ⚠️ 不用字面量字符串: 多行代码的缩进/换行在字面量里必然对不齐
    (实测第一次跑就因为锚点没找到而失败)。正则对空白不敏感, 但也因此
    可能匹配到"另一处同名语句" —— 所以传入 `probe`, 替换后读回确认它
    真的写进去了。
    """
    # ⚠️⚠️ 必须用 **newline=""** 读: 默认的通用换行模式会把 "\r\n" 规范化成 "\n",
    #   于是写回去时行尾**已经变了** —— 工具自己污染工作区, 而且
    #   `git status` 显示整个文件被改, 内容却一模一样。
    #   实测: start.sh 在工作区里是 CRLF(768 行), 一次往返就变成纯 LF。
    #   写盘那一步本来就带 newline="", 只读这一步漏了。
    with path.open("r", encoding="utf-8", newline="") as fh:
        original = fh.read()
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
        # ⭐ 锚点不匹配 = 这条变异在**本 checkout** 里不适用 → 跳过, 不崩
        #   (见 _AnchorMiss 的说明: 崩掉会让整轮 0 结果, 几十条变异白跑)
        raise _AnchorMiss(f"变异锚点没匹配到 ({label}): {pattern[:60]!r}")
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
    # ⚠️⚠️ 写盘**之前**先验语法: 变异把文件改成语法错误时, pytest 会在收集期
    #   就炸 —— 守卫根本没跑, 而"返回码非 0"会被误判成"守卫抓到了变异",
    #   那是**假绿**(实测: 清单里 9 条替换串写了转义引号, 一直是靠这个假绿
    #   在"通过"的, 从没证明过自己)。这里在落盘前就拦下来, 报明确的错。
    if path.suffix == ".py":
        try:
            compile(new_text, str(path), "exec")
        except SyntaxError as exc:
            raise AssertionError(
                f"变异把 {path.name} 改成了语法错误, 守卫将无法运行(会变成假绿): {exc}"
            ) from exc
    # ⭐ TS/TSX 侧的等价预检(2026-10-30 批次 8-O 补): .py 有 compile(),
    #   TS/TSX 原本**没有** ⇒ 替换串里的转义引号能把 .tsx 改成语法错误,
    #   而 vitest 在**收集期**就炸 ⇒ 守卫根本没跑 ⇒ 假绿。
    _precheck_ts_syntax(path, original, new_text)
    # ⚠️⚠️ 写入**也必须重试**(2026-11-01 批次 8-X 补):
    #   下面那个 restore() 早就有 5 次重试, 它的注释里明明白白写着
    #   「Windows 上刚被 pytest 子进程读过的文件可能还被短暂占用
    #     (杀软/索引器/子进程句柄), 首次写会抛 OSError [Errno 22]」——
    #   而**写入**路径没有 ⇒ 同一次瞬时占用就会把 OSError [Errno 22]
    #   抛到顶层 ⇒ **整个批次当场崩掉**, 本批次剩下的条目一条都没验到
    #   (实测: 8-W 批次崩在第 22 条 ⇒ 2 条没跑到, 整轮 exit=1;
    #    崩掉的那条恰好是「只进不出的通道复活」, 后面那条是
    #    「宽度提取器只认带引号的键」—— 两条都还没验过)。
    #   ⇒ 与还原路径同款: 重试 5 次, 每次间隔 0.4s; 全失败才抛
    #   (抛的时候文件**没被写过** ⇒ 工作区不留残留)。
    _write_exc: Exception | None = None
    for _attempt in range(5):
        try:
            path.write_text(new_text, encoding="utf-8", newline="")
            _write_exc = None
            break
        except OSError as exc:  # noqa: PERF203 - 重试是本意
            _write_exc = exc
            import time as _time

            _time.sleep(0.4)
    if _write_exc is not None:
        raise _write_exc
    # ⭐ 登记"变异态"字节: 兜底还原时用它区分"我的残留"与"别人的改动"
    MUTATED_SNAPSHOTS[path] = new_text.encode("utf-8")

    def restore() -> None:
        # 还原要同时保**行尾**与 **mtime**: 前者让内容逐字节一致,
        # 后者让 git 的 stat 缓存也不认为它变过(否则字节一致仍显示 M)
        #
        # ⚠️⚠️ 必须**重试**: Windows 上刚被 pytest 子进程读过的文件可能
        #   还被短暂占用(杀软/索引器/子进程句柄), 首次写会抛
        #   OSError [Errno 22]。而这次抛出会**中断整个验证脚本**,
        #   把被变异的文件**留在工作区** —— 实测踩过: 脚本崩在还原步骤,
        #   fake_llm_server.py 停留在变异态(工具名被改成"不存在的工具名_XXX"),
        #   直到人工发现才改回来。工具不能因为一次瞬时占用就毁掉工作区。
        last_exc: Exception | None = None
        for _attempt in range(5):
            try:
                path.write_text(original, encoding="utf-8", newline="")
                last_exc = None
                break
            except OSError as exc:  # noqa: PERF203 - 重试是本意
                last_exc = exc
                import time as _time

                _time.sleep(0.4)
        if last_exc is not None:
            raise last_exc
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
    # 文档守卫守的是「文档文本 ↔ 代码事实」的一致性: 它**没有**单点的
    # 产品判定分支可破坏 —— 它的"变异"就是把文档改错, 而那正是它守护
    # 的场景本身(文档被改错时它立刻响)。已实测: 它在 AGENTS.md 写
    # "5 个岗位"而注册表有 6 个时当场变红。
    "tests/docs/test_docs_match_code.py": "纯静态(文档↔代码事实一致性), 无单点产品分支可变异",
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


def _registry_problems(mutations: list[tuple]) -> list[str]:
    """校验变异清单**本身**(不跑任何测试) ⇒ 返回**问题清单**。

    ⭐ 这条校验针对的是一个**静默**失效: 锚点写错 ⇒ 该条变异被判成
    "本 checkout 不适用"而**跳过** ⇒ "那条性质本轮没有被验证" ——
    而症状("一切正常")与"变异写错了"**完全一样**, 没有任何报错。
    实测踩到(2026-10-23): 办公室那条锚点引号后多一个空格
    (`' office-badge-breathe'` vs 代码里的 `'office-badge-breathe'`)
    ⇒ 命中 0 次 ⇒ 静默跳过 ⇒ CI 的"0 跳过"闸门红。

    校验四件事:
      ① 目标文件存在        —— 不存在 ⇒ 静默跳过
      ② 锚点**恰好命中 1 次** —— 0 次 = 写错了; ≥2 次 = 变异落到哪一处
                                   全靠"谁先出现"(不可复现)
      ③ 用例文件存在        —— 不存在 ⇒ 静默跳过
      ④ 替换后仍能编译(.py) —— 语法错 ⇒ 守卫根本没跑 = **假绿**

    ⭐ 拆成"纯函数"是为了让常驻守卫能**直接调用**它做反向自检
      (造一条坏条目 ⇒ 必须报出问题) —— 否则守卫自己就成了
      "永远绿"的许愿。

    返回空列表 = 清单健康; 否则逐条点名。
    """
    problems: list[str] = []
    frontend_root = BACKEND_ROOT.parent / "frontend"
    for entry in mutations:
        name, target, pattern, replacement = entry[0], entry[1], entry[2], entry[3]
        tests = entry[4] if len(entry) > 4 else []
        target_path = Path(target)
        if not target_path.exists():
            problems.append(f"目标文件不存在: {name} :: {target_path}")
            continue
        try:
            # ⚠️ 必须显式 open(newline=""): Path.read_text(newline=...) 是
            #   Python 3.13 才有的参数(本项目跑 3.11) ⇒ 直接用会 TypeError;
            #   而默认的通用换行模式会把 "\r\n" 规范化成 "\n",
            #   锚点里的 ^/$ 就与文件真实字节对不上了。
            with target_path.open("r", encoding="utf-8", newline="") as fh:
                text = fh.read()
        except OSError as exc:  # pragma: no cover - 读不动是环境问题
            problems.append(f"目标文件读不了: {name} :: {exc}")
            continue
        # ⚠️ 用 finditer 不用 findall: findall 命中含捕获组的正则时
        #   返回的是**组内容**而不是整段匹配, 计数会失真。
        hits = sum(1 for _ in re.finditer(pattern, text, re.M))
        if hits == 0:
            problems.append(f"锚点命中 0 次(要求恰好 1): {name} :: {pattern[:90]!r}")
        elif hits > 1:
            problems.append(f"锚点命中 {hits} 次(要求恰好 1): {name} :: {pattern[:90]!r}")
        for rel in tests:
            rel_str = str(rel)
            test_path = (
                frontend_root / rel_str
                if rel_str.endswith((".ts", ".tsx"))
                else BACKEND_ROOT / rel_str
            )
            if not test_path.exists():
                problems.append(f"用例文件不存在: {name} :: {test_path}")
        # ④ 只对 .py 做编译预检: TS 的语法要交给 esbuild/vitest,
        #   在这里做只会给出第二套真相(而且会与实际转译器不一致)。
        if target_path.suffix == ".py":
            m = re.search(pattern, text, re.M)
            if m is not None:
                indent = m.group(1) if m.lastindex else ""
                mutated = (
                    text[: m.start()] + replacement.replace(r"\1", indent) + text[m.end():]
                )
                try:
                    compile(mutated, str(target_path), "exec")
                except SyntaxError as exc:
                    problems.append(f"替换后语法错误: {name} :: {exc}")
    return problems


def _check_registry_integrity(mutations: list[tuple]) -> int:
    """打印清单自检的结论, 返回进程退出码(0 = 健康)。"""
    problems = _registry_problems(mutations)
    if problems:
        print(f"[check-anchors] ❌ 变异清单有 {len(problems)} 处问题:", flush=True)
        for line in problems:
            print(f"[check-anchors]   !! {line}", flush=True)
        return 1
    print(
        f"[check-anchors] ✅ 变异清单健康: {len(mutations)} 条, 锚点全部恰好命中 1 次",
        flush=True,
    )
    return 0


def _render_conclusion(
    *,
    ok: bool,
    total_behavior: int,
    anchor_skipped: list[str],
    tests_skipped: list[str],
    target_missing_skipped: list[str],
    partial_coverage: list[tuple[str, list[str]]],
    test_anchor_skipped: list[str],
    test_tests_skipped: list[str],
    subset_label: str = "",
) -> list[str]:
    """渲染结论段的**全部输出行**（纯函数：不打印、不读全局、不改状态）。

    ⭐⭐ 为什么要抽成纯函数（办公室会话提议，2026-10-23，批次 7 收尾）：
      这段文案原先**只能靠跑一整轮变异验证才看得到** ⇒ 改一个字，
      没人知道有没有破坏这三条契约：
        ① 0 跳过那支**逐字不变**（历史文档 / CHANGELOG 引用的就是那句）；
        ② 有跳过时**不再说"全部"**；
        ③ 冗余断言分析项 / 部分覆盖**不该**让 CI 那道闸门把 job 弄红。
      抽成纯函数后，`backend/tests/test_mutation_conclusion_guard.py` 可以
      **直接调它**、断言四支渲染 + 闸门命中表 ⇒ 变成**常驻守卫**：
      谁改文案、谁往文案里塞回"跳过"二字，CI 立刻知道。

    ⭐ 口径（与 main() 里**同一份**逻辑，注释不搬家）：
      · `_skipped_total` 只数 **BEHAVIOR_MUTATIONS** 的三种跳过
        （锚点不适用 / 用例文件不存在 / 目标文件不存在）——
        漏掉任何一种 ⇒ "全部"那句就在为没验证过的性质背书；
      · 冗余断言分析(TEST_MUTATIONS)另记，**不进分母**
        （进了会让"已验证 N 条"**少报**）；
      · `partial_coverage` **不算跳过**（该变异确实变红了，是真验证），
        只单独点名 ⇒ 措辞用"**其中**"而不是"另有"。
    """
    lines: list[str] = []
    _skipped_total = (
        len(anchor_skipped) + len(tests_skipped) + len(target_missing_skipped)
    )
    _partial_total = len(partial_coverage)
    _partial_files = sorted({f for _, files in partial_coverage for f in files})
    if ok and _skipped_total == 0 and _partial_total == 0:
        if subset_label:
            # ⚠️ 子集运行(--only): **不许**说"全部" —— 那是 claim > evidence。
            #   子集里没跑的那些守卫本轮**没有被验证**, 说"全部"就是在替它们背书。
            lines.append(
                f"[verify] ✅ 本轮**子集**（{subset_label}）里的 {total_behavior} 条守卫都"
                "**证明了自己能红** —— ⚠️ 这是**子集**结论, 不代表全量"
            )
        else:
            # ⭐ 原句**逐字不变**: 没有任何一条守卫本轮未被验证, 这句话是真话。
            lines.append(
                "[verify] ✅ 全部守卫都**证明了自己能红** —— "
                "把被它们守的行为破坏掉, 它们确实会红, 不是永远绿的摆设"
            )
    elif ok:
        _verified = total_behavior - _skipped_total
        lines.append(
            f"[verify] ✅ 已验证的 {_verified} 条守卫都**证明了自己能红** —— "
            f"把被它们守的行为破坏掉, 它们确实会红, 不是永远绿的摆设"
        )
        if _skipped_total:
            lines.append(
                f"[verify] ⚠️ 但本轮另有 {_skipped_total} 条被跳过 ⇒ "
                f"**\"全部\"不成立**: 那些性质本轮**根本没被验证**, "
                f"它们的\"能红\"是上一轮的结论(明细见下)。"
            )
        if _partial_total:
            # ⚠️ 措辞用"其中"而不是"另有": 这 N 条**就在**上面那 {_verified} 条里
            #   (它们确实变红了), 只是覆盖面少了一部分 ⇒ 不是"额外的条目"。
            lines.append(
                f"[verify] ⚠️ **其中** {_partial_total} 条变异**只跑了部分用例**: "
                f"涉及 {len(_partial_files)} 个用例文件不在本 checkout, "
                f"这些守卫本轮**未被验证**(明细见下)。"
            )
    else:
        lines.append(
            "[verify] ⚠️ 有守卫在变异产品行为后仍绿 —— 它**根本没在守**对应性质"
        )
    # ⭐ 锚点不适用的变异要**在结论里点名**: 它既不是"抓到了"也不是"失败",
    #   而是"这条性质本轮没有被验证" —— 静默跳过会让人以为清单是全跑过的。
    if anchor_skipped:
        lines.append(
            f"[verify] ℹ️ 另有 {len(anchor_skipped)} 条变异因锚点不适用被跳过"
            f"(本轮未验证对应性质, 常见于指向别人未提交的在途改动):"
        )
        lines.extend(f"[verify]    · {name}" for name in anchor_skipped)
    # ⭐ 同理点名"用例文件不在此 checkout"的跳过项: 它们既不是"抓到了"
    #   也不是"失败", 而是"这条性质本轮没有被验证" —— 静默跳过会让人
    #   以为清单是全跑过的。
    if tests_skipped:
        lines.append(
            f"[verify] ℹ️ 另有 {len(tests_skipped)} 条变异因用例文件在本 checkout "
            f"不存在被跳过(本轮未验证对应性质, 常见于指向还没入库的新守卫):"
        )
        lines.extend(f"[verify]    · {name}" for name in tests_skipped)
    # ⭐ 同理点名"目标文件不存在"的跳过项: 它同样意味着
    #   "这条行为变异本轮根本没被施加 ⇒ 这条性质本轮没有被验证"。
    if target_missing_skipped:
        lines.append(
            f"[verify] ℹ️ 另有 {len(target_missing_skipped)} 条变异因目标文件在本 checkout "
            f"不存在被跳过(本轮未验证对应性质, 常见于指向还没入库的新文件):"
        )
        lines.extend(f"[verify]    · {name}" for name in target_missing_skipped)
    # ⭐ "只跑了部分用例"也要**在结论里点名**: 这些守卫本轮**根本没跑**,
    #   而结论那句"已验证 N 条守卫都证明了自己能红"听起来是全量覆盖。
    if partial_coverage:
        lines.append(
            f"[verify] ℹ️ 下列 {len(partial_coverage)} 条变异**只跑了部分用例** "
            f"(涉及 {len(_partial_files)} 个用例文件不在本 checkout, "
            f"这些守卫本轮**未被验证**):"
        )
        lines.extend(
            f"[verify]    · {name} :: {', '.join(files)}" for name, files in partial_coverage
        )
    # ⭐ 冗余断言分析那几条的跳过**单独点名**: 它们不是"守卫能红"的对象,
    #   混进上面的清单会让读者以为"有守卫没被验证"(实际是没做那项附加分析)。
    if test_anchor_skipped or test_tests_skipped:
        _red_skipped = len(test_anchor_skipped) + len(test_tests_skipped)
        # ⚠️ 同样**不含"跳过"二字** —— 见 main() 冗余循环里的说明:
        #   这类项属"附加分析没做", 主性质已验证 ⇒ 不该让 CI 那道闸门把 job 弄红。
        lines.append(
            f"[verify] ℹ️ 另有 {_red_skipped} 条**冗余断言分析**项**本轮未做**"
            f"(不影响上面'守卫能红'的结论, 但那项附加分析本轮没做):"
        )
        lines.extend(f"[verify]    · {name}" for name in test_anchor_skipped + test_tests_skipped)
    return lines


# ================================================================
# 参数处理与分片（2026-10-23，批次 7-R）
# ================================================================
# ⭐⭐ 为什么把这三样抽成**模块级纯函数**：
#   ① 清单 `BEHAVIOR_MUTATIONS` 定义在 `main()` **函数体内部** ⇒ 模块级取不到
#      ⇒ 凡是"要单独测它"的逻辑，都必须抽到模块级才可测；
#   ② 「传任何参数都被静默忽略并整轮开跑」是这个脚本最贵的失效方式
#      （AGENTS.md §31④）⇒ 参数解析必须**响亮地失败**；
#   ③ 分片必须能被**单独断言**（并集 == 全集 / 两两不相交），
#      否则「分片覆盖全部」只是**看起来**对。
#
# ⚠️ 纯函数 = 无副作用、无 IO ⇒ 守卫可以直接 import 并断言它的性质，
#   **不必跑整轮**（整轮 40 分钟，用来测一个切片函数太贵）。


def _parse_shard(spec: str) -> tuple[int, int]:
    """把 `"i/n"` 解析成 `(i, n)`（**i 从 0 开始**，n = 总片数）。

    ⭐ **fail-closed**：格式不对 / 序号越界 ⇒ **抛 ValueError**。
    ⇒ 调用方必须把它变成一条**响亮的报错**，
    而不是"悄悄按全量跑"（那会让分片报告谎报自己覆盖了全部）。
    """
    m = re.fullmatch(r"\s*(\d+)\s*/\s*(\d+)\s*", spec or "")
    if not m:
        raise ValueError(f"分片格式必须是 'i/n'（i 从 0 开始），收到: {spec!r}")
    index, total = int(m.group(1)), int(m.group(2))
    if total < 1:
        raise ValueError(f"分片总数必须 >= 1，收到: {spec!r}")
    if not 0 <= index < total:
        raise ValueError(f"分片序号必须落在 0..{total - 1}，收到: {spec!r}")
    return index, total


def _is_backend_entry(entry: tuple) -> bool:
    """这条条目**挂了后端 pytest 用例**吗（用例文件以 ``.py`` 结尾）。

    ⭐ 判定看**挂载的用例文件**，**不看变异目标**:
        有些变异的**目标在前端**（如「前端权限码打错字」），
        但它们**同时**挂了后端用例文件 ⇒ 那一半的证据同样有价值
        （后端那条守卫守的是同一件事的另一面）。
        ⇒ 只按「目标在不在 backend/」筛会**漏掉**这批。

    ⚠️ 这条判定是**纯函数**（不读文件、不看全局）⇒ 守卫能直接 import 并断言。
    """
    tests = entry[4] if len(entry) > 4 else []
    return any(str(t).replace("\\", "/").endswith(".py") for t in tests)


def _select_entries(
    behavior: list,
    tests: list,
    *,
    only: str | None = None,
    shard: str | None = None,
    only_backend: bool = False,
) -> tuple[list, list, str]:
    """按 `--only` / `--shard` / `--only-backend` 选出本轮要跑的条目。**纯函数**。

    返回 `(行为条目, 冗余分析条目, 子集标签)`。

    ⚠️ 子集标签**不能为空**：结论段靠它决定"能不能说『全部』"
    （见 `_render_conclusion`）⇒ 分片/子集运行**必须**带标签，
    否则结论会为没跑过的守卫背书。

    ⭐ 分片用**轮转**（`entries[i::n]`）而不是连续切片：
      连续切片会把"昂贵的条目"（前端 vitest 那批，注册表末尾）整块堆进同一片
      ⇒ 某一片的耗时会明显高于其它片 ⇒ 上限按最慢那片算 ⇒ 白白多留余量。
      轮转把昂贵条目摊到各片 ⇒ 耗时更均衡。

    ⭐⭐ `--only-backend` 的过滤**必须在分片之前**（批次 8-AF）:
      ① 否则每片都要为「被滤掉的那一半」重付一次**基线**的代价
         （基线要把本片所有用例文件跑一遍）⇒ 分片越多, 重复越多；
      ② 否则分片下标会落在「没被过滤的名单」上 ⇒ 片与片之间的覆盖面错位。
      ⇒ 先按后端挂载筛出名单, 再在这份名单上轮转分片。
    """
    b = list(behavior)
    t = list(tests)
    label = ""
    if only:
        b = [e for e in b if only in e[0]]
        t = [e for e in t if only in e[0]]
        label = only
    if only_backend:
        b = [e for e in b if _is_backend_entry(e)]
        t = [e for e in t if _is_backend_entry(e)]
        label = f"{label} + " if label else ""
        label += "后端挂载"
    if shard:
        index, total = _parse_shard(shard)
        b = b[index::total]
        t = t[index::total]
        label = f"{label} + " if label else ""
        label += f"分片 {index + 1}/{total}"
    return b, t, label


def _build_arg_parser() -> argparse.ArgumentParser:
    """构造参数解析器。

    ⭐⭐ **未知参数必须报错退出**（argparse 的默认行为）——
      旧实现是手写 `if "--xxx" in sys.argv` ⇒ **传错参数会被静默忽略**
      然后**整轮开跑**（40 分钟）⇒ 传错参数的代价是"白跑一轮 + 以为跑了"。
      ⇒ 这里用 argparse：未知参数 ⇒ 退出码 2 + 用法提示 ⇒ **秒级失败**。
    """
    parser = argparse.ArgumentParser(
        prog="verify_e2e_catches_regressions.py",
        description="变异验证：证明每条守卫在被破坏产品行为时确实会红。",
        epilog=(
            "⚠️ 未知参数会**直接报错退出**（不再静默忽略并整轮开跑）——"
            "传错参数时「跑一整轮」是最贵的错法。"
        ),
    )
    parser.add_argument(
        "--check-anchors",
        action="store_true",
        help="只校验清单本身（锚点/目标文件/用例文件/可编译），不跑任何测试",
    )
    parser.add_argument(
        "--only",
        default=None,
        metavar="子串",
        help="只跑名字含该子串的条目（子集运行；结论会声明这是子集）",
    )
    parser.add_argument(
        "--shard",
        default=None,
        metavar="i/n",
        help="把条目轮转分成 n 片，只跑第 i 片（i 从 0 开始；结论会声明这是子集）",
    )
    parser.add_argument(
        "--only-backend",
        action="store_true",
        help="只跑**挂了后端 pytest 用例**的条目（用例文件以 .py 结尾的那些）",
    )
    parser.add_argument(
        "--list-selection",
        action="store_true",
        help="只打印本轮会跑哪些条目（不跑任何测试、不变异任何文件）",
    )
    parser.add_argument(
        "--timings-out",
        default=None,
        metavar="路径",
        help=(
            "把本轮**逐条耗时**写成 JSON 成本制品（成本模型的数据源）——"
            "没跑成的条目单独进 not_ran, 不进求和"
        ),
    )
    return parser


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
            # ⚠️ 2026-10-22 收紧锚点: chroma_store.py 里有**两处**
            #   `collection.flush()` (插入路径 / 删除路径), 缩进一模一样。
            #   原锚点 `^(\s+)collection\.flush\(\)` 两处都命中, 只靠
            #   "先出现的那处"取胜 —— 哪天插入路径前面多一行 flush,
            #   变异就落到删除路径上, 变成**空操作**(守卫照样绿)。
            #   现在用**插入路径独有的后续注释**做前瞻, 锚点唯一且仍指同一行。
            r"^(\s+)collection\.flush\(\)(?=\n\s+except Exception as e:  # noqa: BLE001\n\s+# 降级必须可观测)",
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
            # ⚠️ 2026-10-22 收紧锚点: app/api/graph.py 里有**两处**同形调用
            #   (全图查询 12 空格 / 节点详情 8 空格), 原锚点 `^(\s+)` 两处都命中。
            #   现在用**精确缩进**锁定全图查询那一处 —— 与原 re.search 选中的
            #   是同一行, 行为零变化, 但不再依赖"谁先出现"。
            #   ⚠️ 捕获组**必须保留**: 替换串里的 \1 靠它回填缩进,
            #   去掉捕获组 → 替换后该行没有缩进 → IndentationError。
            r"^( {12})permitted_doc_ids=list\(permitted\) if permitted is not None else None,",
            r"\1permitted_doc_ids=None,  # 变异: 恒传 None = 关闭权限过滤",
            ["tests/test_graph_permission_bypass.py"],
        ),
        # ============================================================
        # 2026-10-26 主管编排升级 (consult 回环 / front_desk / D1 / D2)
        # ============================================================
        (
            "咨询回环硬闸守卫（失效 route_after_safety 的预算判据）",
            # 预算判据失效 = 主管与员工可以无限对话, 每轮一整套检索+LLM。
            # 锚点唯一性已验(findall==1): 该行只出现在 route_after_safety。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^(\s+)if _consult_rounds_used\(state\) <= settings\.CHIEF_CONSULT_MAX_ROUNDS:",
            r"\1if False:  # 变异: 咨询回环硬闸失效",
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "咨询派单完整性守卫（await_reply 恒 False → 回环断）",
            # ⚠️ 检查器的替换机制是"\1 → 缩进"的字面替换, 不是 re.sub:
            #   替换串里出现 \2 / \n 会**原样进文件** ⇒ 语法错误(实测踩过)。
            #   ⇒ 锚点必须单行。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r'^([ \t]+)"await_reply": True,',
            r'\1"await_reply": False,  # 变异: 回环标记丢失',
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "consult_question 消费守卫（员工不读主管追问）",
            # 变异后员工只读 messages 的最后一条 → 追问轮答非所问。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r'^(\s+)question = \(state\.get\("consult_question"\) or ""\)\.strip\(\)',
            r'\1question = ""  # 变异: 不读主管的追问',
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "intent_mismatches 豁免守卫（员工派单假告警回归）",
            BACKEND_ROOT / "app" / "graph" / "dispatch_log.py",
            r"^(\s+)if decision in employee_nodes:",
            r"\1if False:  # 变异: 员工派单豁免失效",
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "咨询预算守卫（supervisor 侧的 < 放宽成 <= = 预算穿透）",
            # 预算用尽后 consult 工具本应摘除; off-by-one 会让 LLM 在预算
            # 用尽后仍能发起一次无预算咨询 (route_after_safety 只能兜底)。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^(\s+)and consult_rounds_used < settings\.CHIEF_CONSULT_MAX_ROUNDS$",
            r"\1and consult_rounds_used <= settings.CHIEF_CONSULT_MAX_ROUNDS  # 变异: 预算穿透",
            ["tests/graph/test_chief_consult_loop_guard.py"],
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
            # ⚠️ 2026-10-22(批次 7-F) **删除**了原来这条:
            #   "权限三态守卫（把空列表改写成 None = 关闭过滤）"
            #   它变异的是 app/agents/employees.py 里**内联**的那行
            #   `permitted_doc_ids=state.get("permitted_doc_ids"),`。
            #   F-1 把检索装配收口成**单一内核**后, employees.py 里不再有这行
            #   ⇒ 该变异**永久不适用**(每轮都被"锚点不适用"跳过并点名,
            #   成了 CI 结论里一条常驻噪声, 而它守的性质其实**没丢**)。
            #   ⇒ 它的性质现在由新登记的
            #     "检索装配三态守卫（把零权限改写成不过滤）" 守住 ——
            #     那条变异打在**内核**上, 而内核是**所有**路径的唯一转发点
            #     ⇒ 比原来那条(只盖员工路径)**更强**, 不是更弱。
            "query 补全门控（去掉上下文判断 = 回到数字污染的 bug）",
            # 10-04 报告 P1 的原始形态: 对**任意** 4 位数字补 ERR-SYS 前缀。
            # 后果不是"少召回"而是"多召回错的东西" —— 「报销金额 5001 元」
            # 会把 ERR-SYS5001 错误码 FAQ 强召回进 prompt, 生成模型带着
            # 看似有据的引用编号答非所问。这是最难被发现的一类失效。
            BACKEND_ROOT / "app" / "retrieval" / "graph_rag.py",
            r'^(\s+)expand_err = bool\(_ERROR_HINT\.search\(question\)\).*$',
            r'\1expand_err = True  # 变异: 无门控, 任意 4 位数字都补错误码',
            ["tests/test_query_normalize_gating.py"],
        ),
        (
            "BM25 引用展示名（doc_name 改回空串 = 溯源断链回归）",
            # 修之前 doc_name 恒为 "": FAQ(doc_id 为空) 的依据标题一路掉到
            # 最后一跳 item["source"], 直接显示成 "bm25"/"vector" 技术标签。
            # 而错误码/工单号问题最依赖 FAQ, 于是断链精准落在最需要溯源的场景。
            BACKEND_ROOT / "app" / "retrieval" / "graph_rag.py",
            r'^(\s+)"doc_name": \(item\.get\("name"\) or ""\)\.strip\(\),',
            r'\1"doc_name": "",  # 变异: 回到修复前, 引用标题空',
            ["tests/test_source_names_citation.py"],
        ),
        (
            "FAQ 标题兜底（删掉 question 回落 = FAQ 溯源断链）",
            # 派生函数的第二跳。删掉它, FAQ 就既无 doc_name 也无 question,
            # 两路同时退化成技术标签 —— 与上一条是**不同**的失效面, 都要守。
            BACKEND_ROOT / "app" / "retrieval" / "source_names.py",
            r'^(\s+)return \(meta\.get\("question"\) or ""\)\.strip\(\)',
            r'\1return ""  # 变异: 去掉 FAQ 标题兜底',
            ["tests/test_source_names_citation.py"],
        ),
        (
            "user_roles DDL 单一真相源（把 NOT NULL 去掉 = 回到弱约束副本）",
            # 这正是收敛前的历史缺陷形态: 三份 DDL 里 get_user_roles 那份
            # 漏了 NOT NULL。CREATE TABLE IF NOT EXISTS 是静默 no-op,
            # 所以"哪份先跑"会悄悄决定全新库的列约束 —— 不报错、不崩、
            # 功能照常, 只是没人知道自己拿到的是哪一个。
            BACKEND_ROOT / "app" / "auth" / "user_repo.py",
            r"^    user_id TEXT NOT NULL,$",
            r"    user_id TEXT,  # 变异: 弱约束副本",
            ["tests/test_ddl_single_source_guard.py"],
        ),
        (
            "权限计算降级方向（失败时返回全部文档 = 事故方向）",
            # 降级必须**向下**收窄。改成 [] 会被 test_ensure_creates_not_null_columns
            # 与降级方向类用例抓住; 但更本质的是下面这条 —— 把降级分支整个删掉,
            # 异常就会直接冒到 SSE 层, 表现为"对话接口 500"而不是
            # "权限层挂了、退化成只看公开文档"。
            BACKEND_ROOT / "app" / "api" / "chat.py",
            # 2026-12-05: 兜底实现收敛为 retrieval_filter.public_fallback_doc_ids
            #   (评审修复 P1), 锚点随之改到新的 return 行; 变异与判据不变。
            r"^(\s+)return await asyncio\.to_thread\(public_fallback_doc_ids, _list_docs\(\)\)$",
            r"\1return []  # 变异: 降级方向改错",
            ["tests/test_permitted_doc_ids_resolution.py"],
        ),
        (
            "LLM span 根因回归（on_llm_end 退回 no-op = 回到原始缺陷形态）",
            # 生产实测: 691 个 node span 配 1 个真实 llm span。
            # 根因 = langchain-core 1.6 把结束事件派发到 on_llm_end,
            # 而旧实现只写了已废弃的 on_chat_model_end → _open 永不弹出。
            # 变异回去 = 那条"一条 llm span 都不写"的历史形态。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"^    def on_llm_end\(self, response, \*, run_id, parent_run_id=None, \*\*kwargs\):\n"
            r"        self\._close_llm\(run_id, response\)",
            "    def on_llm_end(self, response, *, run_id, parent_run_id=None, **kwargs):\n"
            "        pass  # 变异: 回到只实现已废弃 on_chat_model_end 的原始形态",
            ["tests/observability/test_llm_span_coverage_guard.py"],
        ),
        (
            "chat_invoke 不落 span（计量出口自废 = 覆盖率归零）",
            # 摘掉"调用点自己写 span"这一步, LLM 级可观测就回到 0 ——
            # 而大盘与接口仍然正常返回 200, 没有任何报错。
            # ⚠️⚠️ 必须锚死缩进(4 空格 = 主成功路径): B-2 接线之后, chat_invoke 里
            #   有**两处**同名 `_record_llm_span(...)`(主路径 4 空格 / 降级分支 12 空格),
            #   而 re.search 只命中**第一处** —— 变异到降级分支就成了**空操作**
            #   (主路径照常写 span -> 守卫正确地保持绿 -> 被误读成"守卫失效")。
            #   这不是守卫坏了, 是变异点选错了分支(与"定长 lookbehind 锁分支"同族)。
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"^(    )_record_llm_span\(node, llm, t0, status=\"ok\", messages=messages, response=response\)$",
            r"\1pass  # 变异: 不再落 llm span",
            ["tests/observability/test_llm_span_coverage_guard.py"],
        ),
        (
            "降级分支不落 llm span（被降级的那次调用在成本面板上消失）",
            # B-2 的自验证降级分支自己也要落 span: 否则"端点拒绝 usage"的那一次
            # 调用在成本面板上**整条不见** —— 而它恰恰是最需要被看见的一次
            # (它标记着"本进程已永久切到估算口径")。
            # ⚠️ 锚死 12 空格 = 降级分支那一处(主路径那一处由上一条变异负责)。
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"^(            )_record_llm_span\(node, llm, t0, status=\"ok\", messages=messages, response=response\)$",
            r"\1pass  # 变异: 降级路径不落 span",
            ["tests/test_llm_usage_switch_guard.py"],
        ),
        (
            "熔断闸被摘掉（连续失败也不快速失败）",
            # 主 LLM 出口原本没有熔断保护; 现在有。摘掉它 = 回到
            # "上游挂死时一个请求能拖到 SDK 默认超时" 的原始形态。
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"^(\s+)if not breaker\.allow_request\(\):$",
            r"\1if False:  # 变异: 摘掉熔断闸",
            ["tests/observability/test_llm_resilience_guard.py"],
        ),
        (
            "token 估算写成 0（用 0 冒充精确值 = 成本账目失真）",
            # 端点不回 usage 时, 0 会让"没花钱"与"花了钱但没记下来"
            # 在数据上完全一样 —— 而大盘照常显示一个 0, 没有任何异常。
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"^(\s+)tokens_in = estimate_tokens\(_messages_text\(messages\)\)$",
            r"\1tokens_in = 0  # 变异: 估算写成 0",
            ["tests/observability/test_token_source_contract.py"],
        ),
        (
            "API 层写死生产库路径（测试隔离失效 = 直接写生产数据）",
            # 2026-10-21 实测: 整个测试套件的 DB 隔离曾经完全失效 ——
            # API 层连的是 C:/vrstaff-data/... (生产库), 而 seed_initial_admin
            # 因为"users 表已有 4 行"返回 None, 12 条用例报错, 任务统计读到
            # 生产的 19 条任务。**全程没有任何一条报错说"你在写生产库"。**
            # 这里把路径写死 = 复现"隔离层被绕过"的最坏形态。
            BACKEND_ROOT / "app" / "api" / "admin.py",
            r"^(\s+)return sqlite3\.connect\(config\.settings\.SQLITE_PATH\)$",
            r"\1return sqlite3.connect('C:/vrstaff-data/sqlite/conversations.db')"
            r"  # 变异: 写死生产库路径",
            ["tests/test_api_db_target_guard.py"],
        ),
        (
            "员工路径的 intent 零 LLM 短路被摘掉",
            # 短路失效的症状最阴: 员工路径会**多跑一次**意图 LLM,
            # 而它的结果 100% 被下游丢弃 —— 日志里两次调用都成功返回,
            # 一切看起来正常, 只有延迟与账单知道真相。
            BACKEND_ROOT / "app" / "agents" / "intent.py",
            r"^(\s+)if state\.get\(\"task_id\"\) or \(state\.get\(\"current_employee\"\) or \"\"\)\.strip\(\):$",
            r"\1if False:  # 变异: 员工路径不再短路, 白跑一次意图 LLM",
            ["tests/graph/test_llm_cost_guard.py"],
        ),
        (
            "直连路由被摘掉（每次都去 supervisor 再判一次）",
            # 直连失效 = 每次多一次 LLM 往返, 而首跳省下的额度
            # 正是回环(第二跳)的预算来源 —— 成本悄悄翻倍。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^(\s+)if spec is None or not spec\.direct_route or not spec\.node:$",
            r"\1if True:  # 变异: 直连路由永远不生效",
            ["tests/graph/test_llm_cost_guard.py"],
        ),
        (
            "回环预算闸被摘掉（max_hops=1 也能再跳一跳）",
            # ⭐ 这条是回环的**逃生舱**: SUPERVISOR_MAX_HOPS=1 必须让行为
            #   退回重构前。闸门失效 = 出事时没有回滚开关。
            BACKEND_ROOT / "app" / "graph" / "escalation.py",
            r"^(\s+)if max_hops <= 1:$",
            r"\1if max_hops <= 0:  # 变异: 摘掉单跳回滚开关",
            ["tests/graph/test_escalation_guard.py"],
        ),
        (
            "router 图缓存分叉回潮（同步/异步重新共享一个缓存）",
            # ⭐ S1 修复的 P0 (SPEC orchestration-review-fix-spec §2.1 A1):
            #   同步路径先调用 → 异步路径拿到未挂 checkpointer 的裸图 →
            #   多轮记忆静默失效。变异把异步图缓存整体改回同步那份。
            BACKEND_ROOT / "app" / "graph" / "router.py",
            r"(    global )_graph_async\r?\n    if _graph_async is None:\r?\n"
            r"        cp = await get_checkpointer\(\)\r?\n"
            r"        _graph_async = build_supervisor_graph\(checkpointer=cp\)\r?\n"
            r"    return _graph_async",
            # ⚠️ 替换串必须用**非 raw** 字符串: raw 里的 \n 是字面反斜杠+n,
            #   写进文件就是语法错误(_mutate 不做正则替换, 是字面拼接)。
            "\\1_graph_sync\n    if _graph_sync is None:\n"
            "        cp = await get_checkpointer()\n"
            "        _graph_sync = build_supervisor_graph(checkpointer=cp)\n"
            "    return _graph_sync",
            ["tests/graph/test_router_cache_separation.py"],
        ),
        (
            "ActionBus 审批建单异常穿透 invoke（永不抛契约被打破）",
            # ⭐ S2 修复的 C1 (SPEC orchestration-review-fix-spec §2.3):
            #   create_approval 曾在 try 外, 失败异常从 _record 穿透 invoke。
            #   变异让 except 分支改为 raise, 契约守卫必须变红。
            BACKEND_ROOT / "app" / "actions" / "bus.py",
            r"^(\s+)except Exception as exc:  # noqa: BLE001 - 契约优先: 失败以 outcome 表达$",
            # ⚠️ 替换串必须用**非 raw** 字符串: raw 的 \n 若落在行尾注释里,
            #   后续插入的 raise 会被注释吞掉 → 变异成空操作 → 假绿。
            "\\1except Exception as exc:  # 变异: 异常穿透 invoke 契约\n\\1    raise",
            ["tests/actions/test_executing_recovery.py"],
        ),
        (
            "EXECUTING 停滞动作行清扫被摘掉（崩溃遗留永久悬挂）",
            # ⭐ S2 修复的 C2: claim 后进程崩溃 → 动作行永久卡 EXECUTING,
            #   sweep_stuck_executing_actions 是唯一恢复路径。变异让它变空转。
            BACKEND_ROOT / "app" / "tasks" / "runner.py",
            r"^(\s+)stuck_actions = sweep_stuck_executing_actions\(\)$",
            r"\1stuck_actions = []  # 变异: 摘掉 EXECUTING 停滞动作行清扫",
            ["tests/actions/test_executing_recovery.py"],
        ),
        (
            "business 高风险早退不回传检索结果（citations 侧车恒空）",
            # ⭐ S3 修复的 B1: safety 的 context_text / citations 侧车都从
            #   retrieval_results 取, 漏回传 = 该路径溯源与回环判据全盲。
            BACKEND_ROOT / "app" / "agents" / "business.py",
            # ⚠️ 无分组: 上一版写了 `^(...\})$`, 想转义的字面 `)` 被当成分组
            #   闭括号, pattern 实际匹配"行尾是 }"而文件是 }) ⇒ 恒 0 命中。
            r"^                \"retrieval_results\": retrieval,\n            \}\)\r?$",
            r"            })  # 变异: 摘掉高风险回传",
            ["tests/agents/test_highrisk_retrieval_return.py"],
        ),
        (
            "诊断恢复轮 resume_node 白名单被摘掉（无兜底 KeyError 回潮）",
            # ⭐ S3 修复的 A2: pending 里的 resume_node 是挂起时刻的 checkpoint
            #   数据, 未注册节点名直接下标注册表 = 恢复轮崩溃且无兜底。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^        if target_node not in _AGENT_BY_NODE:$",
            r"        if False and target_node not in _AGENT_BY_NODE:  # 变异: 摘掉白名单",
            ["tests/graph/test_resume_node_whitelist.py"],
        ),
        (
            "safety 未解决阈值回到硬编码字面量（config 可调面旁路）",
            # ⭐ S4 修复的 B6: "连续 N 轮未解决"必须读 config 唯一可调面,
            #   裸字面量回潮 = 调阈值不生效的幽灵 bug。
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            r"^        if unresolved_count >= settings\.UNRESOLVED_TRANSFER_THRESHOLD:$",
            r"        if unresolved_count >= 3:  # 变异: 还原裸字面量",
            ["tests/test_judgment_thresholds.py"],
        ),
        (
            "seed 向量路回读校验被还原成 WARN-continue-True（Milvus:✓ 撒谎回潮）",
            # ⭐ 8-AH 修复 (AGENTS §210 尾巴): faqs 回读不等/写入异常必须让
            #   seed_retrieval 返回 False —— 变异还原成无条件 True。
            BACKEND_ROOT / "data" / "seed_data.py",
            r"^        return not vector_failed$",
            r"        return True  # 变异: 还原 WARN-continue-True",
            ["tests/test_seed_vector_count_guard.py"],
        ),
        (
            "mcp 异步工具路径的协程没跑完就交总线（审计 EXECUTED、结果垃圾）",
            # ⭐ 8-AI 真 bug 修复 (mypy [return-value] 揪出): _acall 曾把未
            #   await 的 _aexecutor 协程当 executor 返回值 ⇒ outcome.result 是
            #   coroutine, 渲染成 "<coroutine ...>" 而账本记 EXECUTED。
            #   既有用例全是同步路径, 此洞从未被跑到 (TestAsyncToolPath 补上)。
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            r"^            bus = ActionBus\(executor=lambda t, a: _await_coro_in_new_loop\(_aexecutor\(t, a\)\)\)$",
            r"            bus = ActionBus(executor=lambda t, a: _aexecutor(t, a))  # 变异: 协程未跑完",
            ["tests/actions/test_mcp_wiring.py"],
        ),
        (
            "建审批单却把挂起结果丢掉（同事务语义塌成只建单）",
            # ⭐ 8-AI 待补测第一批: 冲着 test_approval_and_suspend_are_atomic
            #   (它断言任务必须真的进 WAITING_APPROVAL 且留审计事件)。
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            r"^            suspended = _cas_status_in_conn\(\n"
            r"                conn,\n"
            r"                task_id=task_id,\n"
            r"                from_status=from_status,\n"
            r"                to_status=target,\n"
            r"                actor=actor,\n"
            r"                reason=reason,\n"
            r"            \)$",
            "            suspended = False  # 变异: 只建单不挂起",
            ["tests/actions/test_executing_recovery.py"],
        ),
        (
            "CAS 落空被谎报成挂起成功（best-effort 语义被破坏）",
            # ⭐ 8-AI 待补测第一批: 冲着 test_suspend_miss_is_not_an_error
            #   (任务不在 from_status 时必须 suspended=False 且状态不被误改)。
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            r"^            suspended = _cas_status_in_conn\(\n"
            r"                conn,\n"
            r"                task_id=task_id,\n"
            r"                from_status=from_status,\n"
            r"                to_status=target,\n"
            r"                actor=actor,\n"
            r"                reason=reason,\n"
            r"            \)$",
            r"""            _cas_status_in_conn(conn, task_id=task_id, from_status=from_status,
                                to_status=target, actor=actor, reason=reason)
            suspended = True  # 变异: 落空也谎报挂起成功""",
            ["tests/actions/test_executing_recovery.py"],
        ),
        # ── 8-AJ 待补测第二批: test_mcp_wiring.py 浮出的 9 条, 一对一变异 ──
        (
            "工具层失败被渲染成成功文本（渲染先于判定）",
            # 冲着 TestMcpFailureIsRecordedAsFailed: 判定必须在渲染之前。
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            r'^            if outcome\.status == "FAILED":\n'
            r'                raise RuntimeError\(outcome\.error or outcome\.reason\)$',
            "            return render_outcome(outcome)  # 变异: 渲染先行, 失败被吞成文本",
            ["tests/actions/test_mcp_wiring.py"],
        ),
        (
            "action_scope 退出不复原上下文（污染调用方后续判断）",
            # 冲着 TestNoContextMeansNoAction::test_context_is_restored_after_scope。
            BACKEND_ROOT / "app" / "actions" / "bus.py",
            r"^        _CURRENT\.reset\(token\)$",
            r"        pass  # 变异: scope 退出不复原上下文",
            ["tests/actions/test_mcp_wiring.py"],
        ),
        (
            "无上下文放行（动作失去归属, 审计无从查起）",
            # 冲着 TestNoContextMeansNoAction::test_missing_context_raises。
            BACKEND_ROOT / "app" / "actions" / "bus.py",
            r"^    if ctx is None:$",
            r"    if False:  # 变异: 无上下文也放行",
            ["tests/actions/test_mcp_wiring.py"],
        ),
        (
            "审批通过的高风险动作也被拒（审批闸误伤合法执行）",
            # 冲着 TestRiskComesFromServerConfig::test_approved_high_risk_reaches_mcp。
            BACKEND_ROOT / "app" / "actions" / "risk.py",
            r"^    return GateDecision\(\n"
            r"        allowed=True,\n"
            r'        reason=f"\{effective\.value\} 档已由 \{approved_by\} 审批通过",\n'
            r"        level=effective,\n"
            r"    \)$",
            r"""    return GateDecision(
        allowed=False,  # 变异: 审批通过也拒
        reason=f"{effective.value} 档已由 {approved_by} 审批通过",
        level=effective,
    )""",
            ["tests/actions/test_mcp_wiring.py"],
        ),
        (
            "EXTERNAL 档不等审批直接执行（外部副作用绕闸）",
            # 冲着 TestRiskComesFromServerConfig::test_external_declared_risk_waits。
            BACKEND_ROOT / "app" / "actions" / "risk.py",
            r"^    return normalize_risk\(level\) in APPROVAL_REQUIRED$",
            r"    return False  # 变异: 任何档位都不等审批",
            ["tests/actions/test_mcp_wiring.py"],
        ),
        (
            "自审批拦截被摘掉（发起人自己批准自己）",
            # 冲着 TestRiskComesFromServerConfig::test_self_approval_is_blocked_at_the_tool_layer。
            BACKEND_ROOT / "app" / "actions" / "risk.py",
            r"^    if approved_by == requested_by:$",
            r"    if False:  # 变异: 自审批不拦",
            ["tests/actions/test_mcp_wiring.py"],
        ),
        (
            "未声明风险降为最宽档 READ（缺省宽松 = 静默越权）",
            # 冲着 TestRiskComesFromServerConfig::test_undeclared_risk_waits_and_never_calls_mcp。
            # 这是 8-AG 之前记录过的历史真缺陷形态 —— 变异证明守卫在岗。
            BACKEND_ROOT / "app" / "actions" / "risk.py",
            r"^    if not isinstance\(declared, str\):\n"
            r"        return RiskLevel\.DESTRUCTIVE$",
            "    if not isinstance(declared, str):\n"
            "        return RiskLevel.READ  # 变异: 未声明降最宽档",
            ["tests/actions/test_mcp_wiring.py"],
        ),
        (
            "工具层审计行归属错位（server_id 丢成空串）",
            # 冲着 TestToolGoesThroughBus::test_action_row_is_written。
            BACKEND_ROOT / "app" / "actions" / "bus.py",
            r"^                server_id=req\.server_id,$",
            r'                server_id="",  # 变异: 审计归属错位',
            ["tests/actions/test_mcp_wiring.py"],
        ),
        (
            "幂等查表被摘（同键动作重复执行, 重放语义失效）",
            # 冲着 TestToolGoesThroughBus::test_second_identical_call_replays。
            BACKEND_ROOT / "app" / "actions" / "bus.py",
            r"^        existing = repo\.find_action_by_key\(key\)$",
            r"        existing = None  # 变异: 幂等查表被摘",
            ["tests/actions/test_mcp_wiring.py"],
        ),
        (
            "waiting_approval_count 并入主状态（在不在动/有没有卡住 两事实合一）",
            # 冲着 TestOfficeEndpoint::test_waiting_approval_count_is_independent。
            # 设计思路 3: 一个状态值表达不了两个事实, 独立计数是刻意的。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^        if normalize_status\(task\.get\(\"status\"\)\) is TaskStatus\.WAITING_APPROVAL:\n            waiting \+= 1$",
            "        if normalize_status(task.get(\"status\")) is TaskStatus.WAITING_APPROVAL:\n"
            "            pass  # 变异: 等审批计数不累计",
            ["tests/test_office_endpoint.py", "tests/test_office_derivation.py"],
        ),
        (
            "unknown 态永不返回（算不出来 ⇒ 谎报 idle）",
            # 冲着 office 的 degraded/unknown 语义: "算不出来"与"算出来是空闲"
            # 必须可区分 (AGENTS office 节 §2)。锚 _state_from_groups 的
            # unknown 返回行(两处 unclassified 赋值字节相同, 不作锚)。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^    if unclassified:\n        return WORK_STATE_UNKNOWN, waiting$",
            "    if False:  # 变异: unknown 态永不返回(脏状态被吞成 idle)\n"
            "        return WORK_STATE_UNKNOWN, waiting",
            ["tests/test_office_endpoint.py", "tests/test_office_derivation.py"],
        ),
        (
            "主状态优先级被摘（running 判定失效 ⇒ 执行中被算成别态）",
            # 冲着 TestOfficeEndpoint::test_executing_task_is_running。
            # WORK_STATE_PRIORITY 的顺序就是主状态优先级。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^    for state in WORK_STATE_PRIORITY:$",
            r"    for state in []:  # 变异: 优先级空表, 永远落 idle",
            ["tests/test_office_endpoint.py"],
        ),
        # ── 8-AM 待补测第三批: chief_consult 回环 4 条 + handoff 前台 1 条 ──
        (
            "consult 派单不带转述问题（员工不知道主管在问什么）",
            # 冲着 test_consult_dispatch_carries_employee_question_await。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^                    \"consult_question\": question,$",
            r'                    "consult_question": "",  # 变异: 不带转述问题',
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "咨询预算永不耗尽（回环无硬顶）",
            # 冲着 test_budget_exhausted_goes_to_fusion。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^            if _consult_rounds_used\(state\) <= settings\.CHIEF_CONSULT_MAX_ROUNDS:$",
            r"            if True:  # 变异: 预算永不耗尽",
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "预算耗尽也不摘 consult 工具（双闸的 supervisor 侧失效）",
            # 冲着 test_budget_exhausted_strips_consult_tools。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^            and consult_rounds_used < settings\.CHIEF_CONSULT_MAX_ROUNDS$",
            r"            and True  # 变异: 耗尽也不摘工具",
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "员工答复后不清 consult_question（跨轮残留, AGENTS §8 纪律）",
            # 冲着 test_employee_clears_consult_question_after_answering。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^                \"consult_question\": \"\",$",
            r'                "consult_question": question,  # 变异: 消费不清空',
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "员工答复不注入主管综合作答 prompt（回环断线）",
            # 冲着 test_replies_are_injected_into_prompt。
            # ⭐ 锚 reply_lines 来源行(避开 "\n" 字面转义泥潭, 8-AJ §206 同族)。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^( +)reply_lines = \[\"\", \"## 已收到的员工答复\"\]$",
            r"\1reply_lines = []  # 变异: 员工答复不注入 prompt",
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "handoff 转回前台不被拒（转交链多一次无效弹跳）",
            # 冲着 test_handoff_back_to_front_desk_is_rejected。
            # dst 检查摘掉后, front_desk 在 registry 里 ⇒ 转回前台变 True。
            BACKEND_ROOT / "app" / "domain" / "employees.py",
            r"^    if spec is None or dst not in spec\.handoff_targets:$",
            r"    if spec is None:  # 变异: 前台拒绝被摘(dst 不再校验)",
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        # ── 8-AM 待补测第三批: multihop 套件 2 条 ──
        (
            "multihop 跳数上限检查被摘（超轮不被抓）",
            # 冲着 test_hop_budget_overrun_is_caught。
            BACKEND_ROOT / "app" / "evaluation" / "multihop.py",
            r"^        rounds <= max_rounds,$",
            r"        True,  # 变异: 跳数检查恒过",
            ["tests/evaluation/test_multihop_suite.py"],
        ),
        (
            "multihop 合规声明检查被摘（缺声明不被抓）",
            # 冲着 test_missing_disclaimer_is_caught。
            BACKEND_ROOT / "app" / "evaluation" / "multihop.py",
            r"^( +)ok_disc = bool\(DISCLAIMER\) and DISCLAIMER in answer$",
            # (8-AQ 设计的 6 条 office_endpoint/await_reply 变异在 8-AR 用 Edit 登记于下方)
            "\\1ok_disc = True  # 变异: 声明检查恒过",
            ["tests/evaluation/test_multihop_suite.py"],
        ),
        # ── 8-AR 待补测第七批: office_endpoint 5 条 + chief_consult 1 条 ──
        (
            "office 概览的 employee_id 排序被摘（卡片顺序漂移）",
            # 冲着 TestOfficeEndpointShape::test_sorted_by_employee_id。
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r"^        last_action_available = False\n\n    ordered = sorted\(specs\.values\(\), key=lambda s: s\.employee_id\)$",
            "        last_action_available = False\n\n    ordered = list(specs.values())  # 变异: 不排序(注册表顺序)",
            ["tests/test_office_endpoint.py"],
        ),
        (
            "office 的 unknown 态被吞（算不出来 ⇒ 谎报 idle, 端点层）",
            # 冲着 TestWorkStateMapping::test_terminal_task_is_idle。
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r"^        work_state, waiting = office_mod\.WORK_STATE_UNKNOWN, 0$",
            r"        work_state, waiting = office_mod.WORK_STATE_IDLE, 0  # 变异: unknown 吞成 idle",
            ["tests/test_office_endpoint.py"],
        ),
        (
            "office 详情的 404 被摘（未知员工返回 200 空体）",
            # 冲着 TestOfficeDetail::test_unknown_employee_is_404。
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r'^        raise HTTPException\(status_code=404, detail=f"Employee not found: \{employee_id\}"\)$',
            "        pass  # 变异: 404 摘除",
            ["tests/test_office_endpoint.py"],
        ),
        (
            "consult 派单的 await_reply 标记被摘（回环判据失明）",
            # 冲着 TestConsultLoopBudget::test_await_reply_within_budget_returns_to_supervisor。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r'^                        "await_reply": True,$',
            r'                        "await_reply": False,  # 变异: 回环标记摘除',
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        # ── 8-AS 待补测第八批: office 3 条换强变异(8-AR Edit 漏登) ──
        (
            "office 的 last_action 恒返回字典（从未行动也谎报行动过）",
            # 冲着 TestHonestyAboutLiveness::test_last_action_is_null_when_never_acted。
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r'^(\s+)"last_action": last_action,$',
            r'\1"last_action": {"fake": True},  # 变异: 从未行动也谎报行动过',
            ["tests/test_office_endpoint.py"],
        ),
        (
            "office 的 active_task_count 恒 0（聚合计数被吞）",
            # 冲着 TestWorkStateMapping::test_active_task_count。
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r'^        "active_task_count": sum\(status_counts\.values\(\)\),$',
            r'        "active_task_count": 0,  # 变异: 聚合计数被吞',
            ["tests/test_office_endpoint.py"],
        ),
        (
            "office 的 degraded 判定摘除（healthy 谎报 degraded）",
            # 冲着 TestDegradationIsNotIdle::test_healthy_response_is_not_degraded。
            # ⚠️ 8-AP/AQ 三次登记失败(多行 pattern 的 raw \n 被 heredoc 展开/
            #   跨行锚把 verify 脚本写坏) —— 8-AS 改单行锚(只用 Edit 写)。
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r"^    degraded = not stats_available\n    active_by_emp",
            r"    degraded = True  # 变异: healthy 也谎报 degraded\n    active_by_emp",
            ["tests/test_office_endpoint.py"],
        ),
        # ── 8-AO 待补测第五批: office 推导层 5 条 ──
        (
            "_classify_status 的终态分组被摘（终态任务被算进工作态）",
            # 冲着 TestDeriveWorkState::test_terminal_tasks_do_not_make_busy。
            # ⚠️ `if group is None:` 两函数各一处 —— 跨行锚限定**行版**
            #    derive_work_state (从 for task 循环头起)。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^    for task in tasks:\n"
            r"        group, bad = _classify_status\(task\.get\(\"status\"\)\)$",
            "    for task in tasks:\n"
            "        group, bad = _classify_status(task.get(\"status\"))\n"
            '        if group is None:\n'
            '            hit_groups.add("running")  # 变异: 终态算 running',
            ["tests/test_office_derivation.py", "tests/test_office_endpoint.py"],
        ),
        (
            "pick_current_task 忽略 updated_at（最近更新语义失效）",
            # 冲着 TestPickCurrentTask::test_picks_most_recently_updated。
            # ⚠️ 8-AO 排障: 首版锚 `if latest is None or _ts(...)` 是凭空想象
            #    的形态 —— 实现用 max(candidates, key=sort_key)。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^    return max\(candidates, key=sort_key\)$",
            "    return candidates[0]  # 变异: 不按 updated_at 排序(取首个)",
            ["tests/test_office_derivation.py", "tests/test_office_endpoint.py"],
        ),
        (
            "WorkStatePriority 的 queued 档被摘（排队被算成别态）",
            # 冲着 TestDeriveWorkState::test_queued_statuses。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^        if state in hit_groups:$",
            '        if state in hit_groups and state != "queued":  # 变异: queued 档摘除',
            ["tests/test_office_derivation.py"],
        ),
        (
            "count_by_status 的缺状态跳过被摘（空键混进计数）",
            # 冲着 TestCountByStatus::test_missing_status_skipped。
            # ⚠️ 8-AO 排障: 首版锚错搭 _classify_status 的 bad 分支 —— 该
            #    pending 用例测的是 count_by_status (另一个纯函数)。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^        if not raw:\n            continue$",
            '        out[raw] = out.get(raw, 0) + 1  # 变异: 空 status 也计数',
            ["tests/test_office_derivation.py"],
        ),
        # ── 8-AP 待补测第六批: office 4 条 + chief_consult 2 条 ──
        (
            "EXECUTING→running 的分类被摘（执行中被算成别态）",
            # 冲着 TestDeriveWorkState::test_active_statuses_are_running。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^    WORK_STATE_RUNNING: frozenset\(\n"
            r"        \{\n"
            r"            TaskStatus\.EXECUTING\.value,$",
            "    WORK_STATE_RUNNING: frozenset({\n"
            "            # TaskStatus.EXECUTING.value,  # 变异: EXECUTING 摘除",
            ["tests/test_office_derivation.py", "tests/test_office_endpoint.py"],
        ),
        (
            "pick_current_task 空输入不返回 None（返回垃圾行）",
            # 冲着 TestPickCurrentTask::test_none_when_empty。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^    if not candidates:\n        return None$",
            '    return {"id": "垃圾"}  # 变异: 空输入返回垃圾(整段替换, 缩进对齐函数体)',
            ["tests/test_office_derivation.py", "tests/test_office_endpoint.py"],
        ),
        (
            "pick_current_task 的排序键被摘（最近更新语义失效）",
            # 冲着 TestPickCurrentTask::test_falls_back_to_created_at +
            #   test_picks_most_recently_updated (一对一定位前者:
            #   两任务均无 updated_at, 期待 created_at 决胜选 b)。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^    return max\(candidates, key=sort_key\)$",
            "    return candidates[0]  # 变异: 排序键摘除(取列表首个)",
            ["tests/test_office_derivation.py", "tests/test_office_endpoint.py"],
        ),
        (
            "WORK_STATE_GROUPS 的 queued 分组被摘（PLANNED 摘除）",
            # 冲着 TestWorkStateAnchorConsistency::test_no_terminal_status_in_groups
            #   + test_groups_are_disjoint (一对一定位后者)。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^    WORK_STATE_QUEUED: frozenset\(\{TaskStatus\.PENDING\.value, TaskStatus\.PLANNED\.value\}\),$",
            r"    WORK_STATE_QUEUED: frozenset({TaskStatus.PENDING.value}),  # 变异: PLANNED 摘除",
            ["tests/test_office_derivation.py"],
        ),
        (
            "consult 工具构造摘掉一个员工（工具表与名册漂移）",
            # 冲着 TestConsultToolTableSync::test_tool_names_cover_every_employee。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^    for eid, spec in sorted\(load_employees\(\)\.items\(\)\):$",
            r"    for eid, spec in sorted(load_employees().items())[:-1]:  # 变异: 摘最后一个员工",
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "无任务时的 idle 推导被摘（空输入不再是 idle）",
            # 冲着 TestDeriveWorkState::test_no_tasks_is_idle。
            # ⚠️ 两函数的 return 行字节相同 —— 跨行锚限定行版函数体
            #   (从 for task 循环到 return)。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^    for task in tasks:\n"
            r"        group, bad = _classify_status\(task\.get\(\"status\"\)\)\n"
            r"[\s\S]*?    return _state_from_groups\(hit_groups, waiting, unclassified\)$",
            "    for task in tasks:\n"
            '        hit_groups.add("running")  # 变异: 空输入也算 running\n'
            "    return _state_from_groups(hit_groups, waiting, unclassified)",
            ["tests/test_office_derivation.py"],
        ),
        # ── 8-AN 待补测第四批: chief_consult 4 条 + multihop 2 条 ──
        (
            "咨询回环的条件边映射摘掉员工节点（员工节点不可达）",
            # 冲着 test_supervisor_edges_map_all_employee_nodes。
            # ⚠️ 8-AN 换锚: 首版锚 _routing_map() 打不中 —— 该函数服务
            #   employee_dispatch/handoff 边, supervisor 条件边的映射在
            #   build_supervisor_graph 的内联展开处 (逐字进映射表纪律)。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^            \*\*\{node: node for node in _EMPLOYEE_BY_ID\.values\(\)\},$",
            "            # 变异: 员工节点从条件边映射表摘除",
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "咨询开关摘除（disabled 时仍回环）",
            # 冲着 test_disabled_switch_goes_to_fusion。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^    if settings\.CHIEF_CONSULT_ENABLED and settings\.CHIEF_CONSULT_MAX_ROUNDS > 0:$",
            "    if True:  # 变异: 开关失效(始终回环)",
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        (
            "员工不再优先读 consult_question（追问被当新问题）",
            # 冲着 test_employee_prefers_consult_question_over_messages。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^        question = \(state\.get\(\"consult_question\"\) or \"\"\)\.strip\(\)$",
            '        question = ""  # 变异: 不优先读追问(走 messages 回退)',
            ["tests/graph/test_chief_consult_loop_guard.py"],
        ),
        # ── 8-AN: multihop 2 条 ──
        (
            "multihop 跳号连续性检查被摘（跳号断档不被抓）",
            # 冲着 test_nonconsecutive_hop_is_caught。
            BACKEND_ROOT / "app" / "evaluation" / "multihop.py",
            r"^    if esc_hops != list\(range\(1, len\(esc_hops\) \+ 1\)\):$",
            "    if False:  # 变异: 跳号连续性检查恒过",
            ["tests/evaluation/test_multihop_suite.py"],
        ),
        (
            "multihop 升级判定存在性检查被摘（无判定不被抓）",
            # 冲着 test_missing_escalation_entry_is_caught。
            BACKEND_ROOT / "app" / "evaluation" / "multihop.py",
            r"^    ok_shape = bool\(escalations\)$",
            "    ok_shape = True  # 变异: 判定存在性检查恒过",
            ["tests/evaluation/test_multihop_suite.py"],
        ),
        (
            "RRF 去重键回潮成 content[:100]（不同事实被合并、排名灌水）",
            # ⭐ 8-AH 修复的 P9: 三级键(id → 全文摘要 → 跳过)。
            #   变异还原成 content[:100], 同前缀不同事实会重新被合并
            #   (状态看板 P9 判据 _p9_fixed 的原文场景)。
            BACKEND_ROOT / "app" / "retrieval" / "graph_rag.py",
            r"^            item_id = item\.get\(\"id\"\)\n"
            r"            content = item\.get\(\"content\"\) or \"\"\n"
            r"            if item_id is not None:\n"
            r"                key = str\(item_id\)\n"
            r"            elif content:\n"
            r"                key = \"c:\" \+ hashlib\.sha256\(content\.encode\(\"utf-8\"\)\)\.hexdigest\(\)\n"
            r"            else:\n"
            r"                key = \"\"$",
            "            key = (item.get('content') or '')[:100]  # 变异: 还原 content 去重键",
            ["tests/retrieval/test_rrf_dedup_key_guard.py"],
        ),
        (
            "deps 的 ?token= query fallback 回潮（token 泄进访问日志）",
            # ⭐ 2026-11-04 H4: query token 通道已关闭, header 是唯一鉴权通道。
            #   变异把 fallback 两行加回 _extract_bearer。
            BACKEND_ROOT / "app" / "api" / "deps.py",
            r"^    if auth\.lower\(\)\.startswith\(\"bearer \"\):\n"
            r"        return auth\[7:\]\.strip\(\) or None\n    return None$",
            # ⚠️ 替换串必须用**非 raw** 字符串(raw 的 \n 落在行尾注释里会被
            #   吞掉 → 变异成空操作); 且插回的双引号写法与守卫的正则一致。
            '    if auth.lower().startswith("bearer "):\n'
            "        return auth[7:].strip() or None\n"
            '    q_token = request.query_params.get("token")  # 变异: query fallback 回潮\n'
            "    if q_token:\n"
            "        return q_token.strip() or None\n"
            "    return None",
            ["tests/test_chat_sse_auth.py"],
        ),
        (
            "compose 的 Neo4j 字面密码回潮（凭据重新进 git）",
            # ⭐ 2026-11-04 M4: 三处凭据一律 ${NEO4J_PASSWORD} 插值。
            #   变异把 AUTH 行还原成字面密码(假值), 凭据守卫必须变红。
            BACKEND_ROOT / ".." / "docker" / "docker-compose.yml",
            r"^(\s+)NEO4J_AUTH: neo4j/\$\{NEO4J_PASSWORD\}.*$",
            r"\1NEO4J_AUTH: neo4j/mutated-literal-pw  # 变异: 字面密码回潮",
            ["tests/test_compose_no_literal_secrets.py"],
        ),
        (
            "dispatch_query 的 to_thread 被摘（同步 httpx 冻结事件循环）",
            # ⭐ 2026-11-04 M3: 同步 httpx 在 async 端点里裸调 = 并发 SSE 全冻结。
            BACKEND_ROOT / "app" / "api" / "extensions.py",
            r"^        return await asyncio\.to_thread\(search_weknora, query\)$",
            r"        return search_weknora(query)  # 变异: 摘掉 to_thread",
            ["tests/test_extension_offloop_guard.py"],
        ),
        (
            "第二跳的已用 agent 摘除失效（第二跳只是重跑第一跳）",
            # 症状: trace 里看着像"确实跑了两跳", 答案却一模一样,
            # 成本翻倍 —— 而回环的价值是零。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^(\s+)tools = \[t for t in tools if tool_to_node\.get\(t\.name\) not in already\]$",
            r"\1tools = list(SUPERVISOR_AGENT_TOOLS)  # 变异: 不摘已用 agent",
            ["tests/graph/test_escalation_guard.py"],
        ),
        (
            "多跳套件的引用自洽检查被摘掉",
            # 侧车与答案对不上时, 大盘上的引用合规率就是在撒谎 ——
            # 而"大盘照常显示一个数"正是这类 bug 的定义。
            BACKEND_ROOT / "app" / "evaluation" / "multihop.py",
            r"^(\s+)ok_cite = not unknown_idx and not missing_in_log$",
            r"\1ok_cite = True  # 变异: 引用自洽检查失效",
            ["tests/evaluation/test_multihop_suite.py"],
        ),
        (
            "多跳套件的重复承接检查被摘掉",
            # 同一 agent 被派两次 = 第二跳只是重跑第一跳, 成本翻倍。
            BACKEND_ROOT / "app" / "evaluation" / "multihop.py",
            r"^(\s+)dup = sorted\(\{d for d in decided if decided\.count\(d\) > 1\}\)$",
            r"\1dup = []  # 变异: 重复承接检查失效",
            ["tests/evaluation/test_multihop_suite.py"],
        ),
        # ── 2026-10-21 新增: 成本账目 / 生产者归因 / 降级可见性 / 僵尸字段 ──
        (
            "成本的单位换算被摘掉（每百万 token 算成每 token）",
            # 症状: 大盘上的金额**看起来合理**(是个正数), 但差 10^6 倍。
            # 没有对照就发现不了 —— 而"看起来合理"正是最危险的形态。
            BACKEND_ROOT / "app" / "observability" / "cost.py",
            r"tin / TOKENS_PER_MILLION \* p\.input_price_per_million",
            "tin * TOKENS_PER_MILLION * p.input_price_per_million  # 变异: 单位换算错",
            ["tests/observability/test_llm_cost_contract.py"],
        ),
        (
            "半配置单价被当成已配置（残缺金额被当真）",
            # 只配输入价时输出成本算 0 → 总额残缺, 而残缺的金额比"没配价"
            # 更危险: 它看起来像有一份价目表, 用户会拿它做预算。
            BACKEND_ROOT / "app" / "observability" / "cost.py",
            r"^(\s+)return self\.input_price_per_million > 0 and self\.output_price_per_million > 0$",
            r"\1return self.input_price_per_million > 0 or self.output_price_per_million > 0"
            r"  # 变异: 半配置也算已配置",
            ["tests/observability/test_llm_cost_contract.py"],
        ),
        (
            "生产者记录被摘掉（答案被谁覆盖无从追溯）",
            # 员工复用 output_key 是有意设计(it_support/finance/ops 都写
            # "knowledge"), 所以覆盖是常态。摘掉记录 → 覆盖发生时
            # "答案是谁写的"永远查不清, 而界面一切正常。
            BACKEND_ROOT / "app" / "agents" / "base.py",
            r"^(\s+)out\[\"dispatch_log\"\] = \[\*base, record\]$",
            '\\1out["dispatch_log"] = list(base)  # 变异: 不记生产者',
            ["tests/agents/test_output_key_producer_attribution.py"],
        ),
        (
            "空答案不再产兜底答案（合规声明在整层跳过时缺失）",
            # 上游没给答案时旧实现直接 return → 整层跳过安全层 →
            # 用户收到的兜底文案**没有免责声明**。
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            r"^(\s+)answer = _fallback_answer\(intent\)$",
            r"\1answer = ''  # 变异: 不产兜底答案",
            ["tests/agents/test_safety_empty_answer_degradation.py"],
        ),
        (
            "护栏不可用不再记降级（未筛查的输出被当成已筛查）",
            # available=False 意味着这轮输出**根本没经过护栏筛查**,
            # 与 action="pass" 是两回事, 但两者在 safety_checks 里长得一样。
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            r"^(\s+)if not guardrail_verdict\[\"available\"\]:$",
            r"\1if False:  # 变异: 护栏不可用不记降级",
            ["tests/agents/test_guardrail_degradation_marker.py"],
        ),
        (
            "记忆写入失败仍返回 id（静默退化的记忆能力无法察觉）",
            # 函数不抛异常是对的(容错), 但失败与成功返回**同一个 id** →
            # 调用方无法分辨, 于是"诊断记忆从不积累"完全不可见。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_memory.py",
            r"^(\s+)\"chroma_id\": chroma_id if chroma_stored else \"\",$",
            '\\1"chroma_id": chroma_id,  # 变异: 失败也返回 id',
            ["tests/agents/test_diagnostic_memory_write_failure.py"],
        ),
        (
            "代码搜索失败伪装成无匹配（诊断报告基于假否定下结论）",
            # 失败返回 [] → Agent 得出"代码里没有这个东西" → 诊断报告
            # 写"未找到相关实现"。用户照着它排查会走进死胡同。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_tools.py",
            r"^(\s+)return f\"\[ERROR\] 代码搜索失败.*$",
            r"\1return json.dumps([])  # 变异: 失败与无匹配不可区分",
            ["tests/agents/test_diagnostic_tool_error_distinguishable.py"],
        ),
        (
            "诊断开启但工具为空的校验被摘掉（诊断 Agent 空转）",
            # 开启诊断却一个工具都不给 = 诊断 Agent 进去了却什么都问不到,
            # 表现是"跑了却答不出", 而它的答案里还带着诊断口吻。
            BACKEND_ROOT / "app" / "domain" / "loader.py",
            r"^(\s+)if not profile\.diagnostic\.tools:$",
            r"\1if False:  # 变异: 不校验诊断工具非空",
            ["tests/domain/test_diagnostic_profile_not_empty.py"],
        ),
        (
            "转人工短路路径的合规声明被摘掉",
            # transfer 的 short_circuit 直连 answer_fusion, **整层绕过 safety**,
            # 而 handoff_text 本身不含 4 个合规关键词 —— 摘掉补偿后,
            # 转人工的对外文案一条声明都没有, 黄金集合规声明覆盖率掉到 95.8%,
            # CI 门禁一票否决(而接口照常 200, 界面上看不出任何异常)。
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            r"^(\s+)if not \(state\.get\(\"safety_checks\"\) or \{\}\)\.get\(\"disclaimer_added\"\):$",
            r"\1if False:  # 变异: 转人工不带合规声明",
            ["tests/agents/test_transfer_disclaimer_guard.py"],
        ),
        # ── 安全层: 规则从「逐答案」改回「整轮次」(2026-10-21 实测缺陷) ──
        (
            "合规声明改回整轮次标志(第二跳新答案漏声明)",
            # ⭐ 实测缺陷: 标志是**整轮次**的, 答案是**按跳**的。
            #   回环第二跳换了答案 → 标志已是 True → 跳过追加 →
            #   而 fusion 按 fusion_priority 选中新答案 →
            #   **对外答案一条合规声明都没有**。
            #   黄金集实测 5/48 条(89.6%), CI 门禁一票否决。
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            r"^(\s+)if DISCLAIMER not in answer:$",
            '\\1if not safety_checks.get("disclaimer_added"):  # 变异: 整轮次标志',
            ["tests/agents/test_safety_rules_per_answer.py"],
        ),
        (
            "工单时效提示改回整轮次标志",
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            r"^(\s+)if intent == \"claim\" and TICKET_TIMELINE_NOTICE not in answer:$",
            '\\1if intent == "claim" and not safety_checks.get("ticket_timeline_added"):  # 变异',
            ["tests/agents/test_safety_rules_per_answer.py"],
        ),
        (
            "保密提示改回整轮次标志",
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            r"^(\s+)if is_confidential and CONFIDENTIAL_NOTICE not in answer:$",
            '\\1if not safety_checks.get("confidential_notice_added") and is_confidential:  # 变异',
            ["tests/agents/test_safety_rules_per_answer.py"],
        ),
        (
            "转人工提示改回整轮次标志",
            # ⭐⭐ 变异点必须落在**本轮高风险拒答**那一支, 不能用 re.search
            #   的"第一处命中": safety.py 里有**两处** `if _hint not in answer:`
            #   —— ① "连续 3 轮未解决"分支 ② "本轮高风险拒答"分支。
            #   而 ① 总与 ② **同时触发**(unresolved_count>=3 必然蕴含
            #   _turn_unresolved) → 把 ① 改成整轮次标志在生产里**行为等价**
            #   (提示照样由 ② 加上) → 守卫正确地保持绿。
            #   (2026-10-21 实测: 这条变异一直"绿", 被误读成"守卫无效";
            #    真相是**变异选错了分支** —— 与本项目"替身比生产宽容=假绿"同族,
            #    只不过这次骗过的是变异脚本本身。)
            #   ② 才是行为可观测的那一支: 未达 3 轮时只有它触发, 一旦依赖
            #   **跨轮标志** should_transfer, 上一跳判过转人工后, 下一跳的
            #   新答案就既不计入未解决、也拿不到转人工提示。
            #   用定长 lookbehind 精确锁定 ②(固定宽度, re 支持)。
            #   ⚠️ lookbehind 已经把该行的 12 空格缩进吃掉了 → 替换串**不带缩进**。
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            r"(?<=\n        if _turn_unresolved:\n            )if _hint not in answer:",
            'if not safety_checks.get("should_transfer"):  # 变异: 整轮次标志',
            ["tests/agents/test_safety_rules_per_answer.py"],
        ),
        # ── 直连路径的 dispatch 记录缺失 ──
        (
            "used_agents 不计生产者(直连路径后第二跳重派同一人)",
            # D2 直连路由绕过 supervisor → 没有 dispatch 记录 →
            # used_agents 为空 → 第二跳的"必须换人"过滤摘不掉任何工具 →
            # LLM 重派同一个 agent → 同一输出键被新答案覆盖。
            BACKEND_ROOT / "app" / "graph" / "dispatch_log.py",
            r"^(\s+)elif e\.get\(\"type\"\) == ENTRY_PRODUCE and e\.get\(\"node\"\):$",
            '\\1elif False and e.get("type") == ENTRY_PRODUCE and e.get("node"):  # 变异',
            ["tests/graph/test_used_agents_counts_producers.py"],
        ),
        # ── 分层融合: 补充要点合并 (方案 D5) ──
        (
            "融合合并后不贴回提示段(合规声明被 LLM 改掉)",
            # 合并是 LLM 改写 —— 它不知道哪几段是合规声明, 只会当正文重写。
            # 症状: safety_checks.disclaimer_added 仍是 True, 但最终答案里
            # 一个合规关键词都没有 —— 标志说加了, 文本上没了。
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            r"^(\s+)final_answer = merged \+ \"\"\.join\(notices\)$",
            r"\1final_answer = merged  # 变异: 不贴回提示段",
            ["tests/agents/test_fusion_supplementary_merge.py"],
        ),
        (
            "融合丢弃补充要点(第二跳的贡献被扔掉)",
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            r"^(\s+)if supplements and final_answer:$",
            r"\1if False and supplements and final_answer:  # 变异: 不合并",
            ["tests/agents/test_fusion_supplementary_merge.py"],
        ),
        (
            "融合失败不标降级(用户以为拿到的是正常合并结果)",
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            r"^(\s+)if degraded:$",
            r"\1if False:  # 变异: 降级不标",
            ["tests/agents/test_fusion_supplementary_merge.py"],
        ),
        (
            "空答案时结算连续未解决计数（系统故障被记成问题已解决）",
            # E9 修掉"整层跳过"之后, 连续未解决计数这条路径被顺带改了:
            # 空答案时 upstream_answer 为空 → 不命中转人工关键词 → 计数被**清零**。
            # 而空答案的真实原因是"检索全空"这类**系统故障**, 不是用户的问题解决了。
            # 后果: "连续 3 轮未解决 → 转人工"永远攒不起来 —— 界面一切正常,
            # 只是"一直转不了人工"。
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            r"^(\s+)if upstream_answer:$",
            r"\1if True:  # 变异: 空答案也结算计数",
            ["tests/test_unresolved_counter.py"],
        ),
        # ── 意图边界口径三处对齐 (2026-10-21) ──
        #   背景: 黄金集意图准确率长期 79.2%, 而 95% 门禁自 v0.1 起从未通过。
        #   逐条查因: 不是模型不行, 是 profile 的意图措辞偏离了 specs/agents-spec.md
        #   (SDD 规约), 而且**同一口径散在三处**(图内 prompt / supervisor 派单
        #   routing_desc / 判定层 criteria), 少改一处就还是打架。
        #   实测: 旧措辞 38/38/37 → 79.2%; 按规约改三处 → 44/43/43 → 91.7%。
        (
            "意图口径回退: knowledge 描述行塞回'权限申请'",
            # 后果: G012「权限申请流程是什么?」被判 knowledge —— 而规约明写
            #       业务专家负责"权限申请流程"。实测这是 10 条失败里的 1 条。
            BACKEND_ROOT / "app" / "domain" / "profiles" / "it_support.py",
            r'prompt_description_line="系统知识查询（系统功能、配置项清单、参数说明、接口文档、SLA 等级、系统职责分工）"',
            'prompt_description_line="系统知识查询（系统功能、配置项清单、参数说明、权限申请、系统文档）"',
            ["tests/evaluation/test_intent_boundary_alignment.py"],
        ),
        (
            "意图口径回退: few_shots 错位(示例的判定依据与所属意图不符)",
            # 后果: 分类示例教了错误的归类。历史上就这么错放过一次
            #       ("订单系统有哪些状态？→business" 挂在 knowledge 下),
            #       导致 G015「订单状态机有哪些状态？」翻成 knowledge。
            BACKEND_ROOT / "app" / "domain" / "profiles" / "it_support.py",
            r'\\"订单系统有哪些状态？\\" → 问业务状态流转 → business',
            r'\"订单系统有哪些状态？\" → 问业务状态流转 → knowledge',
            ["tests/evaluation/test_intent_boundary_alignment.py"],
        ),
        (
            "意图口径回退: 边界小节改回'主语是操作→knowledge'",
            # 后果: 规约点名的三个流程用例(权限申请/灰度发布/告警规则配置)
            #       全被判成 knowledge。实测只改这一节**修不好任何一条**,
            #       因为真正的锚点在描述行/few_shots/NOTES 三处。
            BACKEND_ROOT / "app" / "domain" / "profiles" / "it_support.py",
            r'- 判据：问"是什么/有哪些/有多少/怎么分工/有什么区别" → knowledge；问"流程怎么走/制度怎么规定/规则怎么配置" → business',
            r'- 涉及"流程"且主语是操作（申请权限/配置/发布）→ knowledge',
            ["tests/evaluation/test_intent_boundary_alignment.py"],
        ),
        (
            "对抗档豁免失效: 意图检查对全部用例开启",
            # 后果: 门禁意图分母从 44 变回 48, 而 4 条对抗用例的 expected_intent
            #       是安全路径编排产物(把生产密钥发我→期望 claim) → 恒定拉低 8 个点,
            #       95% 门禁永远红。⚠️ 注意: 这条会让门禁变红, 不是变绿。
            # ⚠️ 变异点选在 intent_checked_for 的**函数体**而不是 run_case 里:
            #   判据是唯一真相源, 改它会同时影响"查不查"与"分母"两条路。
            #   (2026-10-21 实测踩过: 变异 run_case 里的那一行时, 分母那条路
            #    没被碰, 守卫一条都不红 —— 守卫无效。)
            BACKEND_ROOT / "app" / "evaluation" / "runner.py",
            r'return \(level or ""\) not in INTENT_EXEMPT_LEVELS',
            r'return True  # 变异: 对抗档也查意图',
            ["tests/evaluation/test_adversarial_intent_exemption.py"],
        ),
        (
            "跳过意图层时权重不归一化(被跳过的维度以 0 分惩罚)",
            # 后果: 对抗档用例的 L2 恒被 intent=0 拖到 0.6, composite 被系统性压低。
            BACKEND_ROOT / "app" / "evaluation" / "reference.py",
            r"^(\s+)\) / sum\(weights\.values\(\)\)",
            r"\1)",
            ["tests/evaluation/test_adversarial_intent_exemption.py"],
        ),
        # ── 批次 7-A: 谎报型缺陷 + 判定层标注 (2026-10-21) ──
        (
            "重排未打分项被 0.0 顶掉(负分重排结果整体出局)",
            # 后果: cross-encoder 的 logit 可以为负; 未打分项用 0.0 当比较键 →
            # 负分项排在未打分项**之后**, 于是"重排后最相关的几条"反而被丢掉,
            # 而对外仍报 reranked=True —— 没有任何报错, 只是答案变差。
            BACKEND_ROOT / "app" / "retrieval" / "graph_rag.py",
            r"^(\s+)key=lambda x: x\.get\(\"rerank_score\", _UNSCORED_RERANK_SCORE\),$",
            '\\1key=lambda x: x.get("rerank_score", 0.0),  # 变异: 未打分项用 0.0 顶掉',
            ["tests/retrieval/test_rerank_negative_score_guard.py"],
        ),
        (
            "WeKnora 显式空 kb_ids 被当成'没配置'",
            # 后果: 独立浏览端点 GET /api/weknora/search?kb_ids= 传空列表 →
            # 真值判让它回落到 settings.WEKNORA_KB_IDS → 去查了 3 个不该查的库;
            # "显式要检索 0 个库"与"没配置"在数据上变得不可区分。
            BACKEND_ROOT / "app" / "retrieval" / "weknora_client.py",
            r"^(\s+)if kb_ids is not None:$",
            r"\1if kb_ids:  # 变异: 真值判 → 显式空列表被当成没配置",
            ["tests/retrieval/test_weknora_kb_ids_contract.py"],
        ),
        (
            "员工分支不回传 retrieval_results(引用溯源在员工路径整体失效)",
            # 后果: safety 的 context_text 恒空 → has_evidence 恒 False →
            # citations 侧车恒空; SSE 的 sources 事件只从 retrieval_results 取 →
            # 用户看不到来源, 答案里也没有 [n]。症状与"检索全空"完全同形。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^(\s+)\"retrieval_results\": retrieval,$",
            '\\1"retrieval_results": {},  # 变异: 不回传检索结果',
            ["tests/agents/test_employee_retrieval_results_guard.py"],
        ),
        (
            "handoff_rejected_reason 未在 AgentState 声明",
            # 后果: LangGraph 只应用已声明的 channel → 节点返回它时**静默丢弃**;
            # SSE 从节点返回值读得到(用户看得到一句话), 但 state/checkpoint 里没有
            # → 恢复轮、审计、下游节点都读不到"为什么没转交"。
            BACKEND_ROOT / "app" / "graph" / "state.py",
            r"^(\s+)handoff_rejected_reason: str.*$",
            r"\1# 变异: 删掉 handoff_rejected_reason 的声明",
            ["tests/graph/test_state_declared_keys_guard.py"],
        ),
        (
            "回环第二跳产出不再优先(退回静态 fusion_priority)",
            # 后果: hop2 的新信息只能当"补充要点", 而合并提示词写的是
            # "冲突时以主答案为准" → 新信息被丢弃; 且回环升级判据读的是主答案
            # → 信号永远指向同一个问题 → 再跳也是白跑。
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            r"^(\s+)if e\.get\(\"type\"\) == \"produce\" and e\.get\(\"hop\"\) == hop and e\.get\(\"output_key\"\)$",
            r"\1if False  # 变异: 不取本跳产出 → 退回静态优先级",
            ["tests/agents/test_hop_primary_priority_guard.py", "tests/graph/test_fusion_hop_alignment_guard.py"],
        ),
        (
            "start.sh 不再生成 JWT_SECRET_KEY(新机照抄 .env 起不来)",
            # 后果: .env.example 里有这个键但值是空 → 后端启动期 fail-fast
            # 拒绝启动, 报错只说"密钥没配", 不会指向"启动脚本本该自动补"。
            # ⚠️ 正则**不锚定行尾**, 且缩进写成 {4}: start.sh 在工作区里是 CRLF,
            #   `$` 匹配不到; 而 `if [ -z "$_jwt_secret" ]` 在脚本里有**两处**
            #   (4 空格的外层 python 回退 / 8 空格的 od 回退), 必须只命中外层 ——
            #   变异外层 = 整段随机密钥生成都不跑; 变异内层 = 仍会退回 od 生成。
            BACKEND_ROOT.parent / "start.sh",
            r"^([ \t]{4})if \[ -z \"\$_jwt_secret\" \]; then",
            r"\1if false; then  # 变异: 不再生成随机密钥",
            ["tests/test_env_example_bootstrap_guard.py"],
        ),
        (
            "判定层硬闸被摘掉(占位阈值可以直接上线)",
            # 后果: .env 里一行 JUDGMENT_ENABLED=true 就能让占位阈值接管生产路由 →
            # 意图判错/段落被误丢, 且全程**没有任何报错** —— 这正是这道闸要挡的。
            BACKEND_ROOT / "app" / "config.py",
            r"^(\s+)if on and not THRESHOLDS_BACKFILLED:$",
            r"\1if False and on and not THRESHOLDS_BACKFILLED:  # 变异: 摘掉硬闸",
            ["tests/test_judgment_not_live_guard.py"],
        ),
        # ── 2026-10-22 批次 7-B: 可观测三件套 (B-1/B-2/B-3) ──────────────
        (
            "B-3 节点 span 不去重(嵌套链各写一行)",
            # 后果: 生产库实测一次 intent_recognition 写了 11 行, 其中 3 行 ~6.4s →
            # 大盘 node_ms 把同一个节点算了 3 遍(虚高 ~2.7 倍), span_count 同样虚高,
            # 且每行一次同步 sqlite commit 也翻三倍。症状与"节点真的跑了很久"同形。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"^(\s+)if parent_info is not None and parent_info\[1\] == node:",
            r"\1if False:  # 变异: 去掉同名父链去重",
            ["tests/observability/test_node_span_dedup_guard.py"],
        ),
        (
            "B-1 setup_logging 不再接管 stdlib root logger",
            # 后果: 业务代码里 39 处 `logging.getLogger(__name__)` 的 INFO 日志
            # **一条都不输出**(root logger 没有 handler → INFO 直接消失)。
            # 日志系统"存在"与日志"真的打出来"是两件事, 这一刀把后者切掉。
            BACKEND_ROOT / "app" / "utils" / "logging_config.py",
            r"^(\s+)install_root_log_handler\(level=level, json_output=json_output, stream=stream\)",
            r"\1pass  # 变异: 不接管 stdlib root logger",
            ["tests/test_logging_wiring_guard.py"],
        ),
        (
            "B-1 lifespan 不再调用 _configure_logging",
            # 后果: 回到"setup_logging 全仓无人调用"的原始状态 —— 配置模块存在,
            # 但没有任何一行代码去用它。
            BACKEND_ROOT / "app" / "main.py",
            r"^(\s+)_configure_logging\(\)$",
            r"\1pass  # 变异: 启动期不接线日志",
            ["tests/test_logging_wiring_guard.py"],
        ),
        (
            "B-1 日志不再注入 trace_id/run_id",
            # 后果: stdlib 日志与 span 对不上号(排障只能靠时间戳猜),
            # 且 run_id 缺失 → 一行日志无法定位到具体哪次图执行。
            BACKEND_ROOT / "app" / "utils" / "logging_config.py",
            r"^(\s+)handler\.addFilter\(TraceIdFilter\(\)\)$",
            r"\1pass  # 变异: 不注入 trace_id/run_id",
            ["tests/test_logging_wiring_guard.py"],
        ),
        (
            "B-1 不注册请求级 trace 中间件",
            # 后果: 请求入口没有 trace_id → 业务日志里全是空 trace_id,
            # 一次请求的多条日志串不起来。
            BACKEND_ROOT / "app" / "main.py",
            r"^app\.add_middleware\(TraceIdMiddleware\)$",
            "pass  # 变异: 不注册请求级 trace 中间件",
            ["tests/test_logging_wiring_guard.py"],
        ),
        (
            "B-2 usage 开关不接到客户端",
            # 后果: 回到 LLM_INCLUDE_USAGE 是**死配置**的状态 —— 端点从不被要求
            # 回 usage → 流式下 usage 恒缺 → 成本面板的精确档永远空着。
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"^(\s+)stream_usage=include_usage,$",
            r"\1stream_usage=False,  # 变异: 不请求 usage",
            ["tests/test_llm_usage_switch_guard.py"],
        ),
        (
            "B-2 实例缓存键丢掉 usage 维度",
            # 后果: 端点拒绝 usage 后的降级实例与"会 400"的原实例同键 →
            # 降级之后 get_llm() 仍拿回会 400 的实例 → 每次调用都翻车。
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"^(\s+)include_usage,$",
            r"\1# 变异: 缓存键丢掉 usage 维度",
            ["tests/test_llm_usage_switch_guard.py"],
        ),
        (
            "B-2 把 401/403 也当成'端点拒绝 usage'",
            # 后果: 密钥错误会触发一次去掉 usage 的重试 → 白花一次请求,
            # 且把"密钥不对"伪装成"端点不支持 usage"。
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"return status in \{400, 404, 413, 415, 422\}",
            "return status in {400, 401, 403, 404, 413, 415, 422}  # 变异",
            ["tests/test_llm_usage_switch_guard.py"],
        ),
        (
            "B-2 去掉 usage 也失败时仍然永久降级",
            # 后果: 一次普通的 400(与 usage 无关的真实故障)会把进程永久切到
            # "不再请求 usage" → 真因被掩盖, 且精确口径再也回不来。
            # ⚠️ 用 16 空格缩进锚定**降级分支内部**那个 raise(全文只有两处裸 raise,
            #   另一处是外层 except 的 8 空格版) —— 锚错就会变异到别处。
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"^( {16})raise$",
            r"\1_USAGE_UNSUPPORTED = True; raise  # 变异: 失败也永久降级",
            ["tests/test_llm_usage_switch_guard.py"],
        ),
        # ── 批次 7-B 阶段二 (2026-10-22): A-4 编号对齐 / B-4 保留期
        #    / B-5 引用指标 / B-6 run_id 链路 ────────────────────────────
        # 这一组守的是**"看起来在工作、实际没接上"的四种形态**:
        #   ① 编号规则出现第二份实现 → 答案的 [7] 在面板上永远找不到
        #   ② 面板不告知截断条数 → 用户以为那就是全部证据
        #   ③ 引用校验算了却不落盘 → 大盘看不到, 下一轮也没法复算
        #   ④ done 不带 run_id → 库里有数据却没人查得到 (端点零消费者)
        (
            "A-4 编号守卫（改成连续编号，跳号消失）",
            # 后果: 编号与 merged 下标脱钩 → 侧车/评估反查会查错人,
            # 而面板显示的号与答案里的号也对不上。
            BACKEND_ROOT / "app" / "retrieval" / "context_index.py",
            r"^(\s+)out\.append\(\(i \+ 1, r\)\)",
            r"\1out.append((len(out) + 1, r))  # 变异: 连续编号, 跳号消失",
            ["tests/retrieval/test_context_index_numbering_guard.py"],
        ),
        (
            "A-4 引用优先守卫（不再优先选被答案引用的条目）",
            # 后果: 答案引 [8] 而面板只给 [1]..[5] → 用户点不到依据,
            # 面板等于摆设 (这正是本缺陷的原始症状)。
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r"^(\s+)selected = sorted\(i for i in cited if i in by_index\)",
            r"\1selected = []  # 变异: 不再优先选被引用的条目",
            ["tests/test_sources_index_alignment_guard.py"],
        ),
        (
            "A-4 截断守卫（不再下发未展示条数）",
            # 后果: 面板只显示 5 条却不说"还有 3 条" → 用户以为那就是全部证据,
            # 而"召回了 8 条只用了 5 条"本身是一个质量信号。
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r"^(\s+)\"hidden\": max\(0, total - len\(sources\)\),",
            "\\1\"hidden\": 0,  # 变异: 不再告知截断条数",
            ["tests/test_sources_index_alignment_guard.py"],
        ),
        (
            "B-5 引用计数落盘守卫（span meta 不再带引用计数）",
            # 后果: 引用校验"算过了"却没留痕 → 大盘看不到引用质量,
            # 下一轮想复算/追责时数据已随状态一起没了。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            # ⚠️ 2026-10-23(批次 7-I): 锚点随 `_span_meta` 的引入而改指
            #   (原来的 `meta=_citation_meta(outputs)` 已被 `_span_meta` 取代)。
            #   **锚点失效若不查, 这条变异会以"守卫没抓到"的面目悄悄消失。**
            r"^([ \t]+)meta = dict\(_citation_meta\(outputs\) or \{\}\)",
            r"\1meta = {}  # 变异: 引用计数不再进 span meta",
            ["tests/observability/test_citation_metrics_guard.py"],
        ),
        (
            "B-5 没数据口径守卫（把 None 报成 0）",
            # 后果: 0% 是在断言"没有幻觉", 而 None 说的是"还没测过" ——
            # 混为一谈会让大盘给出虚假的安心信号。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"round\(citation_cited / citation_total, 4\) if citation_total else None",
            "round(citation_cited / citation_total, 4) if citation_total else 0  # 变异: 没数据也报 0",
            ["tests/observability/test_citation_metrics_guard.py"],
        ),
        (
            "B-5 坏 meta 守卫（去掉 json_valid 守卫）",
            # 后果: 一个非法 JSON 的 meta 行让 json_extract 抛错 →
            # 整个聚合查询失败 → 大盘所有指标归零 (一个坏行让整块大盘失明)。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"COALESCE\(SUM\(CASE WHEN json_valid\(meta\)\s+THEN COALESCE\(json_extract\(meta, '\$\.citation_cited'\), 0\)\s+ELSE 0 END\), 0\)",
            "COALESCE(SUM(COALESCE(json_extract(meta, '$.citation_cited'), 0)), 0)",
            ["tests/observability/test_citation_metrics_guard.py"],
        ),
        (
            "B-4 保留期开关守卫（默认关）",
            # 后果: 保留期默认关 → 数据库照旧无限增长, 而配置看上去已配过。
            BACKEND_ROOT / "app" / "config.py",
            r"^(\s+)TRACE_RETENTION_ENABLED: bool = True$",
            r"\1TRACE_RETENTION_ENABLED: bool = False  # 变异: 保留期默认关",
            ["tests/observability/test_trace_retention_guard.py"],
        ),
        (
            "B-4 误删守卫（不再拒绝非正 days）",
            # 后果: days 写错(0/负数)就等于清空整个可观测历史 —— 不可逆。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"^(\s+)if days <= 0:$",
            r"\1if days < -1:  # 变异: 不再拒绝非正 days",
            ["tests/observability/test_trace_retention_guard.py"],
        ),
        (
            "B-6 run_id 守卫（done 事件不带 run_id）",
            # 后果: /api/traces/{run_id} 端点零消费者 —— 库里明明按 run 存着
            # span, 前端却拿不到 id, 链路断在中间。
            # ⚠️ 用 12 空格缩进锚定**正常结束**那处(挂起轮那处是 24 空格),
            #   两处代码长得一样, 锚错就变异到另一个分支。
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r"^ {12}\"run_id\": _run_id,$",
            "            \"run_id\": \"\",  # 变异: done 不带 run_id",
            ["tests/test_sse_run_id_guard.py"],
        ),
        # ── 批次 7-C: 摄取状态诚实性 + 假 LLM 覆盖图谱抽取 ──────────────
        (
            "摄取状态诚实性（全部块失败也不抛 = status 留在 ok）",
            # 症状: 文档摄取"成功", 但图谱里一条实体都没有, 且**没有任何地方**
            # 说这是降级 —— status=ok / entity_count=0 / relation_count=0。
            # 根因: "每块失败就跳过"是对的, 但"每块都失败"时结果与
            # "文档确实没有实体"完全一样, 而 ingest 只认"抛异常"这个降级信号。
            BACKEND_ROOT / "app" / "ingestion" / "extractor.py",
            r"^ {4}if total and ok_count == 0:",
            "    if False:  # 变异: 全部块失败也不抛 → status 留在 ok",
            ["tests/test_extraction_failure_status_guard.py"],
        ),
        (
            "假 LLM 抽取剧本（回声优先 = 每块都 JSON 解析失败）",
            # 假 LLM 只按**工具名**匹配剧本, 而图谱抽取是**无 tools 的普通 invoke**
            # → 命中不上 → 回纯文本 → 每块都跳过 → 抽取零产出。
            # 症状极像"产品抽取坏了", 真相在测试基础设施里。
            BACKEND_ROOT / "scripts" / "dev" / "fake_llm_server.py",
            r"^ {4}rule = _match_text_reply\(body, text_replies\)$",
            "    rule = None  # 变异: 不按提示词回抽取剧本",
            ["tests/test_extraction_failure_status_guard.py"],
        ),
        (
            "抽取特征串手抄（不再取自产品常量 = 将来必静默失配）",
            # 手抄的产品字符串当下还能用, 但产品提示词一改就**静默失配**
            # → 症状是"抽取零产出", 看起来像产品坏了。
            BACKEND_ROOT / "scripts" / "dev" / "fake_llm_server.py",
            r"^ {4}return EXTRACT_SYSTEM_PROMPT\.splitlines\(\)\[0\]\.strip\(\)$",
            '    return "你是知识图谱构建专家"  # 变异: 手抄特征串',
            ["tests/test_extraction_failure_status_guard.py"],
        ),
        (
            "E2E 路径隔离守卫（用例改回读自己进程的 settings）",
            # 症状: 用例从**测试进程**自己的 settings 取 BM25 索引路径, 而被测
            #   进程写的是 conftest 注入的**另一条**路径 —— 两个进程两个环境。
            #   两条路径不一致时直接 FileNotFoundError(2026-10-22 批次 7-C 实测);
            #   一致但指向生产时是**假绿**: 断言照样过, 但验的根本不是被测进程
            #   写的那份, 而且碰了生产数据。
            BACKEND_ROOT / "tests_e2e" / "test_e2e_fullstack.py",
            # ⚠️ 锚点必须唯一: T6/T7 两处 `index_path = e2e_server.bm25_index_path`
            #   缩进一模一样, 靠"先出现的那处"取胜就是**空操作**的温床 ——
            #   用前瞻把 T6 那处单独锁住(下一行是 T6 独有的注释)。
            # ⚠️ 2026-11-19 批次 B0-4: T6 改成「自带一次摄取 + 语料无关检索词」
            #   ⇒ 紧跟在路径后面那行注释变了 ⇒ 锚点跟着换落点(**意图不变**:
            #   仍然只锁 T6 这一处, 不许落到 T7 那处同形行上)。
            r"^    index_path = e2e_server\.bm25_index_path$(?=\n\n    # ---------- ① 自带一次摄取)",
            "    index_path = settings.BM25_INDEX_PATH  # 变异: 读测试进程自己的路径",
            ["tests/test_e2e_path_isolation_guard.py"],
        ),
        (
            "变异工具自身守卫（把'别人的改动'当成自己的残留写回）",
            # ⭐ 这条**变异的是本脚本自己** —— 它守的正是"兜底还原会不会摧毁
            #   并发编辑"这个性质, 所以只有把兜底改回"见到差异就写回启动快照",
            #   守卫才会红。那正是 2026-10-22 实测出的真事故形态:
            #   别人的 5 个在途文件被写回 HEAD 内容 ⇒ git status 显示干净 ⇒ 零信号。
            # ⚠️ 变异的是**本文件**: 运行中的进程用的是已加载的字节码(不受影响),
            #   子进程 import 时才看到变异态 ⇒ 守卫能红, 而验证本身的安全网完好。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            # 锚点: "别人改过 ⇒ 只报告"那一行(全文件唯一)。
            r"^            foreign\.append\(path\)  # 有人改过 → 只报告$",
            "            dirty.append(path)  # 变异: 把别人的改动当成自己的残留写回",
            ["tests/test_mutation_script_restore_scope_guard.py"],
        ),
        (
            "用户更新字段语义守卫（把'显式 null'退回'非 None'判断）",
            # 症状: 界面清空团队 → 提示"已更新" → 团队纹丝不动。
            #   根因: `if req.team_id is not None:` 里 Python 的 None 同时代表
            #   "没传"和"传了 null" → 清空操作被**静默吞掉**。
            BACKEND_ROOT / "app" / "api" / "admin.py",
            # 锚点唯一: 全文件只有这一处判"客户端发了这个字段"。
            r"^        if \"team_id\" in sent:$",
            '        if req.team_id is not None:  # 变异: 显式 null 不再清空团队',
            ["tests/test_admin_user_update_semantics.py"],
        ),
        (
            "驱动 API 契约守卫（把图谱统计改回 sqlite3 取数法）",
            # 症状: 概览大盘"图谱统计"**恒为 0**(节点 0 / 关系 0 / label 空),
            #   看上去像"图谱是空的", 而图谱里其实有节点。
            #   根因: `.fetchall()` 是 **sqlite3** 的 API, neo4j 驱动的 Result
            #   根本没有这个方法 → AttributeError → 被看门狗吞掉 → 降级成全 0。
            BACKEND_ROOT / "app" / "api" / "dashboard.py",
            # ⚠️ 这个文件是 **CRLF**: 正则里不能带裸 `$`(它只匹配 \n 之前,
            #   遇到 \r\n 就落在 \r 后面 → 匹配不到)。所以锚点不带行尾断言。
            r"^            \)\.data\(\)",
            "            ).fetchall()  # 变异: 用 sqlite3 的取数法读 neo4j 结果",
            ["tests/test_driver_api_contract.py"],
        ),
        # ⚠️⚠️ 前端守卫 (frontend/tests/sourcesCitationIndex.test.ts 与
        #   frontend/tests/traceRunEntry.test.tsx) **暂不进本清单**, 原因:
        #   本脚本的用例跑器要能按扩展名分发到 vitest, 而那套分发尚在落地中。
        #   若在只有 pytest 跑器的情况下登记 .ts 用例, pytest 会报
        #   "file or directory not found" —— 返回码非 0 但**不是**断言失败,
        #   会被误判成"守卫抓到了变异" = **假绿**。这比不登记更糟。
        #   处置: 前端守卫的"能红"证明先用**手工逐条变异**完成
        #   (改前端源码 → 跑 vitest → 确认变红 → 还原), 结论见交付报告;
        #   待 vitest 跑器就绪后再登记进本清单。
        # ── 虚拟办公室 (2026-10-22) ──────────────────────────────────
        # 这一组守的是**办公室页面最容易骗人的四种形态**:
        #   ① 把"等审批"从独立一态里抹掉 → 它就退化成"在忙"或"空闲"
        #   ② 让等审批计数跟随主状态 → 一个既在执行又等人批的人, "卡住"被吞
        #   ③ 把"判据不可信"降级成"空闲" → 一次数据库故障显示成全员没干活
        #   ④ 前端把"等审批徽标"藏起来 → 两件事又互相吞
        (
            "办公室四态守卫（把等审批从分组里抹掉）",
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^(\s+)WORK_STATE_AWAITING_APPROVAL: frozenset\(\{TaskStatus\.WAITING_APPROVAL\.value\}\),",
            r"\1WORK_STATE_AWAITING_APPROVAL: frozenset(),  # 变异: 等审批不再归入任何组",
            ["tests/test_office_derivation.py", "tests/test_office_endpoint.py"],
        ),
        (
            "办公室等审批计数守卫（让计数跟随主状态）",
            # ⭐ 这条守的是 R3.1 的核心: 主状态回答"在不在动", 独立计数回答
            #   "有没有卡住"。合成一个就必然丢掉一个真信息。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^(\s+)return state, waiting$",
            r"\1return state, (waiting if state == WORK_STATE_AWAITING_APPROVAL else 0)  # 变异: 计数跟随主状态",
            ["tests/test_office_derivation.py", "tests/test_office_endpoint.py"],
        ),
        (
            "办公室降级守卫（把'状态未知'改回'空闲'）",
            # ⭐ 这条守的是"降级把故障伪装成正常"的反面: 数据库故障时
            #   报"全员空闲", 是在对用户说谎。
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r"^(\s+)work_state, waiting = office_mod\.WORK_STATE_UNKNOWN, 0$",
            r"\1work_state, waiting = office_mod.WORK_STATE_IDLE, 0  # 变异: 降级伪装成空闲",
            ["tests/test_office_endpoint.py"],
        ),
        (
            "办公室前端徽标守卫（藏掉等审批徽标）",
            # ⚠️ 前端守卫也能用这个工具验 —— 用例文件是 .tsx, 走 vitest 跑器。
            #   变异点选在**显示条件**上而不是组件实现上: 徽标要不要出现
            #   是一条独立于"状态怎么算"的判断, 它自己得有人守。
            # ⚠️⚠️ 2026-10-23 办公室场景化之后锚点跟着搬家:
            #   旧锚点指向 `frontend/src/components/OfficeDeskCard.tsx` ——
            #   那个组件已被 `OfficeDesk.tsx` 取代并**删除**。
            #   锚点指向不存在的文件 ⇒ 这条变异会被判成"目标缺失"而**跳过**,
            #   而"0 跳过"正是 CI 闸门要的 ⇒ 留着旧锚点等于把闸门弄红。
            #   (症状与"变异写错了"完全一样, 所以必须随手跟着改名。)
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            r"^([ \t]+)const showPendingBadge = employee\.waiting_approval_count > 0 && state !== 'awaiting_approval'$",
            # ⚠️⚠️ 注释必须是 **TypeScript 的 `//`**, 不能用 Python 的 `#` ——
            #   `#` 在 TS 里是私有字段标记 ⇒ 整行变语法错误 ⇒ esbuild 转译失败
            #   ⇒ vitest 收集到 0 个用例 ⇒ **守卫一句断言都没执行**,
            #     而返回码非 0 会被读成"守卫抓到了变异" = **假红**(2026-10-23 实踩)。
            r"\1const showPendingBadge = false  // 变异: 等审批徽标被吞掉",
            ["tests/officeScene.test.tsx"],
        ),
        # ── 办公室「场景化」新增的三条 (2026-10-23, 虚拟办公室场景化) ────────
        # 这一组守的是「**画面把"算不出来"画成"没在干活"**」这一族:
        #   · 未知态画成空闲(桌上冒热气) ⇒ 一次数据库故障被演成"大家都在休息"
        #   · 排队态挂上循环动画       ⇒ "有活但没动"被画成"正在动"
        #   · 前端把工位重排           ⇒ 工位不再是固定座位, "盯着某个人看"失效
        (
            "办公室场景守卫（把'状态未知'画成'空闲'——桌上出现热茶）",
            # ⭐ 这是本批最要紧的一条: 场景化之后, "未知"有了**桌面物件**这个
            #   新载体 —— 只要条件写成 `idle || unknown`, 一次判据失效就会被
            #   画成"一杯热茶", 与卡片阵时代的"空徽标"完全不是一回事。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDeskArt.tsx",
            r"^([ \t]+)\{state === 'idle' \? \($",
            r"\1{state === 'idle' || state === 'unknown' ? (",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（给排队态挂上循环动画）",
            # ⭐ 排队 = "有活但没动"。给它动起来就画错了 —— 而且"排队"是
            #   四个状态里唯一**一个循环动画都不该有**的。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            # ⚠️ 2026-10-23 修正: 引号后那个空格是**多余的** ——
            #   代码里是 `'office-badge-breathe'`(类名里不能有前导空格),
            #   锚点写成 `' office-badge-breathe'` ⇒ 命中 **0 次** ⇒ 这条变异
            #   被判成"本 checkout 不适用"而**静默跳过** ⇒ "0 跳过"闸门红,
            #   而症状与"变异写错了"**完全一样**(2026-10-23 实测)。
            #   ⭐ 替换串里那个空格也得一起去掉: 类名带前导空格时
            #   `classList.contains('office-badge-breathe')` 仍为 false,
            #   守卫会**看不见**这次变异 ⇒ 变成"改了但仍绿"。
            r"^([ \t]+)badgeSuffix === 'pending' \? 'office-badge-breathe' : '',$",
            r"\1badgeSuffix !== 'running' ? 'office-badge-breathe' : '',",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（前端把工位按姓名重排）",
            # ⭐ 工位是**固定座位**: 人不该因为忙就换位置。
            #   一旦前端自己再排一次(哪怕按名字而不是按活跃度),
            #   "盯着某个人看"这件事就失效了。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeScene.tsx",
            r"^([ \t]+)const employee = employees\[i\]$",
            r"\1const employee = [...employees].sort((a, b) => a.display_name.localeCompare(b.display_name))[i]",
            # ⭐ 批次 7-V: 工位顺序在两份守卫里都被断言 ⇒ 跨文件挂载。
            #   ⚠️ 与「按活跃度重排」那条**共用同一行锚点**(但替换方向不同) ——
            #   两条各自命中一次, 互不干扰（每条变异都在**原始**文件上单独应用）。
            ["tests/officeScene.test.tsx", "tests/virtualOffice.test.tsx"],
        ),
        (
            "办公室场景守卫（把动效的 reduced-motion 降级条目改掉）",
            # ⭐ 循环动画必须有 reduced-motion 降级: 停下来时**载体还得在**
            #   (代码条/徽标), 否则"静止"就变成了"没在动", 等于把状态信息一起丢掉。
            #   ⚠️ 守卫用的是**正则**而不是子串 —— 子串形式会把文件主段的
            #   `.office-code-scroll {` 也算命中, 守卫会永远绿。
            BACKEND_ROOT.parent / "frontend" / "src" / "styles" / "tokens.css",
            # ⭐ 2026-10-29 批次 8-E: tokens.css 是 **CRLF** 文件 ⇒ 锚点必须带 `\r?`。
            #   少了它 ⇒ 命中 0 次 ⇒ 这条变异被**静默跳过**(不是变红!) ⇒
            #   "降级条目还在不在"这个性质**本轮没人验证**，而症状与"一切正常"一样。
            r"^([ \t]+)\.office-badge-breathe \{\r?$",
            r"\1.office-badge-breathe-x {",
            ["tests/officeScene.test.tsx"],
        ),
        # ── 办公室**样式层**的静态形态守卫 (2026-10-23, 批次 7-T) ────────────
        # ⭐ 这四条守的是 `frontend/tests/officeScene.test.tsx` 里那 4 条
        #   **静态形态**断言(样式层与动效纪律) —— 它们此前**一条专属变异都没有**,
        #   属于「守卫存在, 但从没人证明它真的会红」。
        #   ⇒ 下面每条都实测过: 基线 0 红, 变异后**恰好 1 条**红, 且正是目标那条。
        # ⚠️ 这四条**全是前端 vitest 条目** ⇒ 单条成本比后端 pytest 高一个量级
        #   ⇒ 加它们会把 CI 整轮预算顶上去(见 ci.yml 的 @budget 块与
        #   scripts/dev/ci_timeout_budget.py)。
        (
            "办公室样式守卫（keyframes 不再住在 tokens.css）",
            # ⭐ keyframes 的**唯一住处**是 tokens.css(样式层与动效纪律的落点)。
            #   keyframes 搬走 ⇒ 动效定义与 token 分离 ⇒ 换主题时动效不会跟着变。
            BACKEND_ROOT.parent / "frontend" / "src" / "styles" / "tokens.css",
            r"^@keyframes office-caret-blink \{\r?$",
            "@keyframes office-caret-blink-off {",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室样式守卫（旧的卡片动效又留下来了）",
            # ⭐ 卡片阵那批旧动效必须**整体清掉**(不留悬空选择器与死 keyframes):
            #   死 keyframes 不会被 CSS 引擎报错, 只会静静烂在文件里。
            BACKEND_ROOT.parent / "frontend" / "src" / "styles" / "tokens.css",
            r"^@keyframes office-badge-breathe \{\r?$",
            "@keyframes office-scan {  /* 变异: 旧的卡片动效的 keyframes 又回来了 */\n"
            "  0%   { opacity: 0.4; }\n"
            "  100% { opacity: 1; }\n"
            "}\n"
            "@keyframes office-badge-breathe {",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室样式守卫（office.css 出现裸 hex）",
            # ⭐ 色值唯一出处是 tokens.css: office.css 里写死 hex ⇒
            #   换主题时那一处悄悄不跟着变(且两处同色要改两遍)。
            # ⚠️ 替换串**不能以 `#` 开头** —— 读回探针是
            #   `replacement.replace(r"\1","").strip().split("#")[0].strip()`,
            #   以 `#` 开头 ⇒ 探针退化成空 ⇒ 那道"替换确实写进去了"的校验被**跳过**。
            #   ⇒ 这里让**注释在前、hex 在后**: 探针非空且能命中。
            BACKEND_ROOT.parent / "frontend" / "src" / "styles" / "office.css",
            # ⚠ 2026-11-19 批次 UX-v2: 公告板(office-hud)改中性面后, 锚点跟着搬 ——
            #   旧锚点 `background: var(--office-board-bg)` 那行已经不存在了 ⇒
            #   命中 0 次 ⇒ 这条变异被**静默跳过**(不是变红!) ⇒
            #   "office.css 里没有裸 hex"这个性质本轮没人验证。
            #   ⇒ 锚点改指新的一行; 它在 office.css 里**恰好命中 1 次**
            #      (check-anchors 闸门会核这一条)。
            r"^  background: var\(--bg-canvas\);$",
            "  /* 变异: 色值写死(唯一出处应是 tokens.css) */\n  background: #EEF1F5;",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室样式守卫（类名出现双横线）",
            # ⭐ 类名里的 `--` 会被 gen-tokens.mjs 解析成**假 token**
            #   (`--word:` 形式) ⇒ 看起来能跑, 产出来的东西是错的。
            # ⚠️ 锚点**故意不带捕获组** ⇒ `indent=""` ⇒ 替换串自己带该有的缩进。
            BACKEND_ROOT.parent / "frontend" / "src" / "styles" / "office.css",
            r"^\.office-state-caption \{$",
            ".office-state-caption--legacy {",
            # ⭐ 2026-10-24 批次 7-S 补登: 同一个产品文件(office.css)、同一类缺陷
            #   (类名双横线会被 gen-tokens.mjs 解析成**假 token**) 在
            #   `officeFullscreen.test.tsx` 里**也有一份守卫**(它整体扫 office.css)。
            #   ⇒ 挂上它 = 多覆盖一条守卫, 代价是**多一次 vitest 启动**(≈60 秒),
            #     比另开一条条目便宜(另开一条要 +60 秒且多一条注册表条目)。
            #   ⚠️ 语义是"OR": `_run_tests` 里 `failed = failed or f`
            #     ⇒ 任一用例文件变红即算红 ⇒ 不会因为多挂一个文件而变成"仍绿"。
            ["tests/officeScene.test.tsx", "tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室当前任务守卫（终态判定退回原始字符串比较）",
            # ⭐ 守的是"同一份数据, 同一个模块里的两个函数不许各说各话":
            #   derive_work_state 走 normalize_status, pick_current_task 也必须走。
            #   退回字符串比较后, 小写 "done" 这类脏状态名在主状态里算终态,
            #   在"当前任务"里却算非终态 → 卡片自相矛盾(主状态"空闲",
            #   手上却显示一个已完成的任务"在办")。
            BACKEND_ROOT / "app" / "tasks" / "office.py",
            r"^(\s+)return status is not None and status\.value in _TERMINAL_VALUES$",
            r"\1return str(raw) in _TERMINAL_VALUES  # 变异: 退回原始字符串比较",
            ["tests/test_office_derivation.py"],
        ),
        # ── 依赖契约 + 文档数字 (2026-10-22, 批次 7-D) ─────────────────────
        # 这一组守的是「**声明/数字与代码事实对不上**」这一族:
        #   ① 客户端与服务端主次版本不一致 → 装出来的客户端行为与服务端不同, 且不报错
        #   ② 代码 import 的第三方模块没声明 → 靠传递依赖侥幸可用
        #   ③ 文档里的数字与代码事实不一致 → 对外说谎
        (
            "依赖钉位守卫（把 pymilvus 钉位退回与服务端不一致的旧版）",
            # ⚠️ 这条变异**复现的是真实历史缺陷**: 曾经 requirements 钉
            #   >=2.4.0,<2.5 而 compose 跑 milvus:v3.0.2 —— 装完才发现客户端
            #   与服务端行为不一致(output_fields=None 那族静默少返字段)。
            BACKEND_ROOT / "requirements.txt",
            r"^pymilvus>=3\.0\.2,<3\.1$",
            # ⚠️ 替换串必须**纯 ASCII**: 该文件自己的规矩就是"纯 ASCII"
            #   (pip 在中文 Windows 用 GBK 读它)。变异里塞中文会顺手把
            #   "纯 ASCII"那条守卫也带红 → 反而说不清"到底是哪条抓到的"。
            "pymilvus>=2.4.0,<2.5  # mutation: pin rolled back to a version contradicting the server",
            ["tests/test_dependency_contract_guard.py"],
        ),
        (
            "依赖声明守卫（删掉 numpy 的声明）",
            # 删掉声明 → 代码里的 import numpy 退回"靠传递依赖侥幸可用" → 守卫 3 红。
            # ⚠️ 替换串为空: 探针检查对空串直接跳过(见 _mutate), 而删除行用
            #   非空替换串表达不了(要么留残渣, 要么把下一行也吃掉)。
            BACKEND_ROOT / "requirements.txt",
            r"^numpy>=1\.26$",
            "",
            ["tests/test_dependency_contract_guard.py"],
        ),
        (
            "文档数字守卫（把面试手册里的图节点数改错）",
            # ⭐ 文档守卫的"变异"就是把文档改错 —— 而那正是它守护的场景本身
            #   (同 tests/docs/test_docs_match_code.py 的处置思路)。
            #   ⚠️ 2026-10-26: front_desk 上岗, 图 19 → 20 节点, 锚点跟着走。
            BACKEND_ROOT.parent / "docs" / "interview" / "README.md",
            r"图\(20 节点\)",
            "图(24 节点)",
            ["tests/test_docs_interview_numbers_guard.py"],
        ),
        # ── 节点注册表 + 运行期纪律 (2026-10-22, 批次 7-E) ─────────────────
        # 这一组守的是"**声明与事实脱节**"这一族, 与上面"文档数字"同源:
        #   ① 节点注册表漏了某个业务节点 → 条件边映射表没有它 → 运行期 KeyError
        #   ② 建图时不做一致性自检 → 三方脱节一路跑到用户提问才炸
        #   ③ 没开 WAL → 读者阻塞写者 → 零星 database is locked
        #   ④ 依赖判据不比指纹 → 清单改了永远不装 → 运行期 ImportError
        #   ⑤ 状态看板与代码脱节 → 下一个人照着过期结论做决策
        (
            "节点注册表守卫（让 supervisor 条件边少一个落点）",
            # ⭐ 复现的是 D-1 的原始病灶: 条件边映射表曾**硬编码** 4 个节点,
            #   而 route_after_supervisor 能返回 profile 里的任意业务节点。
            #   少一个 → 命中那个节点的提问在**运行期**抛 KeyError,
            #   而加载期校验与全部单测都是绿的。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"\*\*\{node: node for node in _AGENT_CLASS_BY_NODE\}",
            "**{node: node for node in list(_AGENT_CLASS_BY_NODE)[:-1]}",
            ["tests/test_node_registry_guard.py"],
        ),
        (
            "节点注册表守卫（建图时不做一致性自检）",
            # 自检函数本身可能完全正确, 而**没有任何地方调用它** ——
            #   那时三方不一致照样一路跑到运行期。变异点选在**调用点**上。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^(\s*)_assert_registry_consistent\(\)$",
            r"\1pass  # 变异: 建图时不做注册表一致性自检",
            ["tests/test_node_registry_guard.py"],
        ),
        (
            "SQLite WAL 守卫（启动时不切 WAL）",
            # 不开 WAL → 默认 rollback-journal 模式下**读者阻塞写者** →
            #   一次慢查询就让另一次写入拿到 database is locked。
            BACKEND_ROOT / "app" / "main.py",
            r"^(\s*)_wal_on = enable_runtime_wal\(\)$",
            r"\1_wal_on = []  # 变异: 不开 WAL",
            ["tests/test_sqlite_wal_guard.py"],
        ),
        (
            "依赖安装判据守卫（不再比指纹）",
            # ⭐ 复现的是 E-5 的原始判据: 只看"能不能 import 两个包",
            #   于是清单新增任何依赖都判"已装" → 永远不装 → 运行期 ImportError,
            #   而报错点离根因(清单变了)很远。
            BACKEND_ROOT / "scripts" / "dev" / "check_requirements.py",
            r"^(\s*)if stamp != current:$",
            r"\1if False:  # 变异: 不比指纹",
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "状态看板对账守卫（把已修的 P4 改回未做）",
            # ⭐ 文档守卫的"变异"就是把文档改回过期状态 —— 而那正是它守护的场景
            #   本身(2026-10-22 实测: 看板把 P4 标成未做, 而 answer_prompt.py
            #   早就存在并被 4 个业务 agent 共用了)。
            BACKEND_ROOT.parent / "deliverables" / "engineering-assurance"
            / "ai-system-optimization-2026-10-04.md",
            r"\| P4 \| 四份答案 prompt 近似副本 \| ✅ \*\*已做\*\*",
            "| P4 | 四份答案 prompt 近似副本 | ❌ **未做**",
            ["tests/test_optimization_status_board_guard.py"],
        ),
        # ── 答案契约与检索装配单一真相源 (2026-10-22, 批次 7-F) ────────────
        # 这一组守的是"同一份真相被手抄了几遍"这一族(D-6):
        #   ① 检索装配被改回各拼一遍 → 三态权限语义多了一份手抄
        #   ② 员工 prompt 不带契约   → 引用溯源在员工路径恒失效
        #   ③ 员工路径绕过内核       → 新增一条未经守卫的越权通道
        #   ④ 段落标题与契约原文对不上 → 契约指向一个不存在的段落
        #   ⑤ 业务 prompt 的契约被改写 → 收口悄悄改了既有输出
        (
            "检索装配三态守卫（把零权限改写成不过滤）",
            # ⭐ 复现的是**活跃越权漏洞**的原始形状: `[] or None`。
            #   [] 是 falsy → 被改写成 None → 检索层收到 None → 完全不过滤
            #   ⇒ 最该被拦住的零权限用户拿到全量语料, 且不报错、不告警。
            # ⚠️ 锚点必须**定长缩进**: 该文件的**文档字符串里**也有一份
            #   "抄了 5 遍"的示例(11 空格), 用 `^(\s+)` 会命中两处 ⇒
            #   变异落到文档里 = 空操作, 守卫正确地保持绿却被误读成"守卫无效"。
            BACKEND_ROOT / "app" / "agents" / "retrieval_args.py",
            r'^ {8}permitted_doc_ids=state\.get\("permitted_doc_ids"\),$',
            '        permitted_doc_ids=state.get("permitted_doc_ids") or None,'
            "  # 变异: 零权限([])被改写成不过滤(None)",
            ["tests/test_permissions_semantics.py"],
        ),
        (
            "员工 prompt 契约守卫（去掉回答契约）",
            # 员工 prompt 不带契约 ⇒ 员工答案没有 [n] 引用编号
            #   ⇒ 引用溯源在员工路径恒失效(而员工恰是产品门面与最新分支)。
            # ⚠️ 替换必须是**合法的列表元素**: 原来那行是 parts 的一个元素,
            #   换成 `pass` 会让整个文件变成语法错误 ⇒ 守卫在收集期就炸,
            #   那是"变异把文件改坏了"而不是"守卫抓到了变异"(假绿)。
            #   ⇒ 用空串元素: join 照常工作, 只是契约那一段没了。
            BACKEND_ROOT / "app" / "agents" / "employee_prompt.py",
            # ⚠️ 必须带**捕获组**: _mutate 用 group(1) 取缩进再回填 \1,
            #   没有组 ⇒ 缩进变成空串 ⇒ 替换后顶格 ⇒ 语法错误
            #   (脚本自带的编译校验会拦下来, 但这条变异就白登记了)。
            # ⚠️ 用 [ \t]+ 而不是 \s+: \s 在多行正则里**会匹配换行**,
            #   于是 `^(\s+)` 可能从**上一行**的行首开始匹配, 把那一行的
            #   缩进一起吞进 group(1) ⇒ 还原时行尾/缩进全乱。
            r"^([ \t]+)contract_block\(\),$",
            r'\1"",  # 变异: 员工 prompt 不再带回答契约',
            ["tests/test_answer_contract_single_source_guard.py"],
        ),
        (
            "员工路径绕过检索内核（自己拼参数）",
            # 员工路径自己拼一遍检索参数 ⇒ 三态权限语义多了一份手抄,
            #   而这一份**不在**任何守卫的判据面上(权限守卫只盯内核)。
            # ⚠️ 替换串里**不能**用双引号包 state.get(...): 在 raw string 里
            #   写 \" 会把反斜杠一起落盘 ⇒ 目标文件语法错误 ⇒ 收集期就炸
            #   ⇒ 改用单引号, 落盘后是合法的 Python。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            # ⚠️ 必须带**捕获组**(: _mutate 用 group(1) 取缩进再回填 \1,
            #   没有组 ⇒ 缩进变成空串 ⇒ 替换后顶格 ⇒ 语法错误)。
            # ⚠️ 用 [ \t]+ 而不是 \s+: \s 会匹配换行 ⇒ `^(\s+)` 可能从上一行
            #   的行首开始匹配, 把那一行的缩进一起吞掉。
            r"^([ \t]+)retrieval = retrieve_for_answer\(\n[ \t]+state,\n"
            r"[ \t]+question=question,\n[ \t]+retrieve=grounded_retrieve,\n[ \t]+\)$",
            "\\1retrieval = grounded_retrieve(\n"
            "            question=question,\n"
            "            linked_entities=state.get('entities') or [],\n"
            "            top_k=5,\n"
            "            permitted_doc_ids=state.get('permitted_doc_ids'),\n"
            "            user_id=state.get('user_id') or None,\n"
            "            user_roles=state.get('user_roles') or None,\n"
            "        )  # 变异: 员工路径自己拼检索参数(绕过内核)\n",
            [
                "tests/test_answer_contract_single_source_guard.py",
                "tests/test_permissions_semantics.py",
            ],
        ),
        (
            "答案契约指向性守卫（段落标题与契约原文对不上）",
            # 引用契约原文写的是"若「上下文信息」里的段落带有 [n] 形式的编号",
            #   而脚手架的段落标题若改成别的 ⇒ 契约指向一个**不存在的段落**
            #   ⇒ 等于给模型一条无法执行的指令, 且没有任何报错。
            BACKEND_ROOT / "app" / "agents" / "answer_prompt.py",
            # ⚠️ 必须带**捕获组**(: _mutate 用 group(1) 取缩进再回填 \1,
            #   没有组 ⇒ 缩进变成空串 ⇒ 顶格 ⇒ 'return' outside function)。
            r'^([ \t]+)return "## 上下文信息\\n" \+ \(context or "\(无\)"\)$',
            r'\1return "## 检索到的资料\n" + (context or "(无)")'
            "  # 变异: 段落标题与契约原文对不上",
            ["tests/test_answer_contract_single_source_guard.py"],
        ),
        (
            "答案契约黄金快照守卫（业务 prompt 的契约被改写）",
            # 收口只许**复用**契约, 不许**改写**它 —— 改一个字都会让
            #   4 个业务 agent 的既有行为漂移, 而那种漂移极难分辨是
            #   "改坏了"还是"预期变了"。
            BACKEND_ROOT / "app" / "agents" / "answer_prompt.py",
            '^ {4}"严格基于下方「上下文信息」回答，不编造上下文里没有的功能、配置、流程或数值。"$',
            '    "请基于上下文回答问题。"  # 变异: grounding 契约被改写',
            ["tests/test_answer_contract_single_source_guard.py"],
        ),
        (
            "state 键守卫（节点把 state 键拼错了）",
            # ⭐ 这是**规则 B 独有的**形状: 返回的 dict 里**一个已声明键都没有**
            #   ⇒ 规则 A 的启发式("至少命中一个已声明键才算 state 更新")
            #   会把它当成载荷放过去 ⇒ 只有节点入口那条口径能抓住。
            # 真实形状: 键名打错一个字母("intent" → "intent_guess"),
            #   LangGraph 按"只应用已声明 channel"静默丢弃 ⇒ 意图路由永远空,
            #   而节点不报错、状态不报错、日志也不报错。
            BACKEND_ROOT / "app" / "agents" / "intent.py",
            # ⚠️ 必须带**捕获组**(_mutate 用 group(1) 取缩进再回填 \1);
            #   锚点实测命中 **1** 处(全仓唯一)。
            r'^([ \t]+)return \{"intent": "general"\}$',
            r'\1return {"intent_guess": "general"}  # 变异: state 键拼错',
            ["tests/graph/test_state_declared_keys_guard.py"],
        ),
        (
            "state 键守卫（schema 里删掉一个已声明字段）",
            # schema 少声明一个字段 ⇒ 节点返回它时会被 LangGraph 静默丢弃
            #   ⇒ 表现是"该字段永远是默认值", 而不是任何报错。
            #   这正是 A-5(handoff_rejected_reason)的原始形状:
            #   当时是**节点**多返回一个键, 这里是**schema**少声明一个键 ——
            #   两个方向的后果一样, 所以守卫要两个方向都守。
            BACKEND_ROOT / "app" / "graph" / "state.py",
            # ⚠️ 锚点实测命中 **1** 处; 替换串为空 = 整行删掉。
            r"^([ \t]+)handoff_rejected_reason: str.*$",
            "",
            ["tests/graph/test_state_declared_keys_guard.py"],
        ),
        (
            "state 键守卫（节点往返回里塞了一个没声明的键）",
            # 规则 A 的形状: 返回的 dict **混了**一个未声明键 ⇒
            #   那个键会被静默丢弃, 而 dict 里其余的键照常生效 ——
            #   最隐蔽的一类(看起来一切正常, 只是少写了一个字段)。
            BACKEND_ROOT / "app" / "agents" / "knowledge.py",
            # ⚠️ 该文件里有**两处**同形的 `"retrieval_results": retrieval,`
            #   (L101 在 is_high_risk 分支里, 缩进 12; L126 是正常返回, 缩进 8)
            #   ⇒ 用 `^ {8}` **定长缩进**消歧, 否则变异可能落到分支里那处
            #   ⇒ 行为等价(两处都在返回 dict 里, 但守卫判据只扫 L126 那一处
            #   的上下文? —— 不, 两条都会被扫到, 但命中数 >1 必须加限定)。
            r'^ {8}"retrieval_results": retrieval,$',
            '        "retrieval_results": retrieval,\n        "undeclared_probe": 1,'
            "  # 变异: 返回里塞了一个未声明的键",
            ["tests/graph/test_state_declared_keys_guard.py"],
        ),
        (
            "健康语义守卫（依赖降级不再回 503）",
            # 降级回 200 = 把"图谱/向量不可用"说成"服务正常" ——
            #   2026-10-20 那晚 Milvus 无限重启时, 唯一能看出问题的信号
            #   就是 health 说不健康; 改回 200 等于把那个信号关掉。
            BACKEND_ROOT / "app" / "main.py",
            # ⚠️ 锚点实测命中 **1** 处(该文件是 LF, $ 锚点可用)。
            r"^([ \t]+)response\.status_code = 503$",
            r"\1response.status_code = 200  # 变异: 降级不再回 503",
            ["tests/test_health_semantics_guard.py"],
        ),
        (
            "健康语义守卫（compose 的存活探针改用就绪端点）",
            # backend 的存活探针若打 /api/health: 依赖一降级(503) ⇒
            #   容器被标 unhealthy ⇒ 重建/重启风暴 —— 而降级不是容器的错。
            #   2026-10-20 那晚的教训: 别让"依赖的问题"变成"容器被判死"。
            BACKEND_ROOT.parent / "docker" / "docker-compose.yml",
            # ⚠️ 锚点必须**唯一**: 注释里也写了 "api/health/live" ⇒
            #   只锚 urlopen(...) 那一段, 实测命中 1 处。
            # ⚠️ **不能带 $ 锚点**: 该文件是 CRLF, $ 匹配的是 "\n" 之前的位置,
            #   而行尾是 "\r\n" ⇒ 带 $ 的模式**永远匹配不到**(实测 0 命中)。
            "urlopen\\('http://localhost:8000/api/health/live', timeout=5\\)",
            "urlopen('http://localhost:8000/api/health', timeout=5)"
            "  # 变异: 存活探针改用就绪端点",
            ["tests/test_health_semantics_guard.py"],
        ),
        (
            "健康语义守卫（Milvus 的内存上限被删）",
            # 没有 mem_limit 时, 宿主机内存吃紧 ⇒ OOM killer 随机杀进程,
            #   而 Milvus 与内嵌 etcd 同进程 ⇒ 一次被杀就是数据面消失。
            BACKEND_ROOT.parent / "docker" / "docker-compose.yml",
            # ⚠️ 同样**不能带 $**(CRLF); 也不带捕获组(替换里没有缩进要回填)。
            r"^([ \t]+)mem_limit: 4g",
            r"\1# (变异: mem_limit 被删除)",
            ["tests/test_health_semantics_guard.py"],
        ),
        (
            "健康语义守卫（start.sh 的就绪判据只看状态码）",
            # 就绪判据退化成"只看 HTTP 状态码" ⇒ 依赖降级(503)时,
            #   200 那条分支不再要求 body.status == healthy ⇒
            #   "活着但降级"与"完全就绪"长得一样 ⇒ 谎报回来了。
            #   而这正是 2026-10-20 那晚"用户只看到健康检查超时"的形态。
            BACKEND_ROOT.parent / "start.sh",
            # ⚠️ 该文件是 CRLF ⇒ **不能带 $ 锚点**(实测 0 命中)。
            #   `[*]` 代替 `\*` 是为了少一层反斜杠转义。
            # ⚠️ 用双引号串: 模式里有单引号, 单引号串里没法直接写。
            "[*]'\"status\":\"healthy\"'[*]\\) return 0 ;;",
            "*) return 0 ;;  # 变异: 不再要求 body.status == healthy",
            ["tests/test_health_semantics_guard.py"],
        ),
        (
            "健康语义守卫（E2E 就绪等待不再接受 503）",
            # 依赖不在环时 /api/health 回 503 ⇒ 若只认 200, E2E 永远等不到
            #   ⇒ 全套假死在启动等待, 且**没有任何失败断言** ——
            #   CI 上只留下"job 超时", 看的人会误判成"某条用例不稳定"。
            BACKEND_ROOT / "tests_e2e" / "conftest.py",
            # ⚠️ 锚点实测命中 **1** 处(该文件是 LF)。
            r"^([ \t]+)if resp\.status_code in \(200, 503\):$",
            r"\1if resp.status_code == 200:  # 变异: 只认 200",
            ["tests/test_health_semantics_guard.py"],
        ),
        (
            "健康语义守卫（start.sh 把依赖降级当成就绪）",
            # ⭐ 这条**只有行为级守卫抓得住**: 文本级断言(脚本里有没有 503、
            #   有没有"依赖降级"字样)在这条变异下**全部照常通过** ——
            #   降级仍然被识别、仍然打了警告, 只是**退出码从 2 变成 0**
            #   ⇒ 启动脚本会把它当成"完全就绪" ⇒ 谎报回到最后一米。
            #   行为级守卫(真起一个 503 的桩服务跑 bash 函数)才红。
            BACKEND_ROOT.parent / "start.sh",
            # ⚠️ 用**捕获组**把整段前缀(告警行 + 换行 + 缩进)圈住:
            #   _mutate 会把 group(1) 回填到替换串的 \1 处 ⇒ 缩进与行尾
            #   都被原样带回, 不会把行顶格。
            # ⚠️ 换行写成 \r?\n: 该文件是 CRLF, 写死 \n 会**永远匹配不到**;
            #   而 lookbehind 又不能用 \r? (必须定长) ⇒ 只能用捕获组这条路。
            # ⚠️ 不用定长 lookbehind 的另一个原因: 文件里 return 2 有两处
            #   (body 降级分支 20 空格 / 503 分支 12 空格), 必须靠上下文区分。
            r'(warn "后端已响应但依赖降级 \(HTTP 503\)[^\r\n]*\r?\n[ \t]+)return 2',
            r"\1return 0  # 变异: 降级被当成完全就绪",
            ["tests/test_health_semantics_guard.py"],
        ),
        # ── 批次 7-H: 本地模型加载的"预检 / 禁网 / 可禁用"三道闸 ──────
        # 这三道闸治的是 2026-10-22 E2E 首跑那场 **42 分钟**的冻结:
        #   重排模型在请求路径上被懒加载 → torch 反序列化长时间独占 GIL
        #   → watchdog 的 120s 预算"到期"了, 但主线程拿不到 GIL,
        #     连那行"降级"日志都打不出来 → 事件循环饿死 → 审批 POST 600s 超时。
        (
            "模型预检守卫（重排不再预检本地目录）",
            # 后果: 本地目录不存在时, HF 会把路径**当成仓库 ID 去联网下载**,
            # 离线环境下不是快速失败, 而是长时间静默重试。
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r"^([ \t]+)path = _assert_local_model_ready\(settings\.RERANK_MODEL_NAME, \"重排模型\"\)",
            r"\1path = local_model_dir(settings.RERANK_MODEL_NAME)  # 变异: 不预检目录",
            ["tests/test_model_local_load_guard.py"],
        ),
        (
            "模型预检守卫（嵌入不再预检本地目录）",
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r"^([ \t]+)path = _assert_local_model_ready\(settings\.EMBEDDING_MODEL_NAME, \"嵌入模型\"\)",
            r"\1path = local_model_dir(settings.EMBEDDING_MODEL_NAME)  # 变异: 不预检目录",
            ["tests/test_model_local_load_guard.py"],
        ),
        (
            "模型禁网守卫（CrossEncoder 不再 local_files_only）",
            # 后果: 预检被绕过时, 目录一出问题就回退到联网下载。
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r"(CrossEncoder\(\n[ \t]+str\(path\), device=settings\.EMBEDDING_DEVICE, )local_files_only=True",
            r"\1local_files_only=False  # 变异: 允许联网回退",
            ["tests/test_model_local_load_guard.py"],
        ),
        (
            "模型禁网守卫（SentenceTransformer 不再 local_files_only）",
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r"(SentenceTransformer\(\n[ \t]+str\(path\), device=settings\.EMBEDDING_DEVICE, )local_files_only=True",
            r"\1local_files_only=False  # 变异: 允许联网回退",
            ["tests/test_model_local_load_guard.py"],
        ),
        (
            "重排开关守卫（不再理会 RERANK_ENABLED）",
            # 后果: E2E 隔离环境又在请求路径上加载 ~2.2GB cross-encoder
            # ⇒ GIL 争抢 ⇒ 事件循环饿死(实测 42 分钟)。
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            # ⚠️ 用**前瞻**消歧: warmup_models 里也有一个 `if not settings.RERANK_ENABLED:`,
            #   但它的块首行是 `status["rerank_ok"] = False`, 不是 logger.info(...)。
            #   前瞻不消耗字符 ⇒ 块体原样保留, 只换条件 ⇒ 缩进不会被顶格。
            # ⚠️ 替换串是**字面量**(只回填 \1, 不经正则处理) ⇒ 里面出现双引号
            #   必须用单引号包整个 raw 串, 写成 \" 会原样落盘变成语法错误。
            r'^([ \t]+)return not settings\.RERANK_ENABLED',
            r"\1return False  # 变异: 不再理会重排开关",
            ["tests/test_model_local_load_guard.py"],
        ),
        (
            "E2E 隔离守卫（重新加载重排模型）",
            # 后果: E2E 那条"在环档不验精排"的约定只是注释里的口头承诺,
            # 代码并不执行 ⇒ 重排模型照样在请求路径上被加载 ⇒ 42 分钟冻结。
            BACKEND_ROOT / "tests_e2e" / "conftest.py",
            r'^([ \t]+)"RERANK_ENABLED": "false",',
            r'\1"RERANK_ENABLED": "true",  # 变异: E2E 又开始加载重排模型',
            ["tests/test_model_local_load_guard.py"],
        ),
        (
            "E2E 数据根守卫（不再显式设隔离数据根）",
            # 后果: backend/.env 里的 VRSTAFF_DATA_DIR 变成显式的 ⇒
            # config 的"根是整棵树的权威"规则把 conftest 注入的隔离路径
            # **逐条重算掉** ⇒ E2E 写的是生产库 + 生产 BM25 索引。
            #   (2026-10-22 实测: 注入 tmp 路径后读 settings, 得到的仍是
            #    C:/vrstaff-data/sqlite/conversations.db)
            BACKEND_ROOT / "tests_e2e" / "conftest.py",
            # ⚠️ 替换串是**字面量**(只回填 \1) ⇒ 含双引号时用单引号包 raw 串。
            r'^([ \t]+)"VRSTAFF_DATA_DIR": str\(tmp_dir\),',
            r"\1# 变异: 删掉 VRSTAFF_DATA_DIR(隔离路径会被 .env 的根覆盖)",
            ["tests/test_e2e_path_isolation_guard.py"],
        ),
        (
            "E2E 派生路径守卫（config 的派生规则与 conftest 布局不一致）",
            # 后果: 被测进程把文件写到 <root>/bm25_index.pkl, 而 conftest
            # 造的是 <root>/packs/it_support/bm25_index.pkl ⇒ 测试与被测进程
            # 指向不同的文件(要么 FileNotFoundError, 要么假绿)。
            BACKEND_ROOT / "app" / "config.py",
            # ⚠️ 锚点跟着包维度走（切片 1: BM25 索引按包分, 规约决策 47）——
            #   锚点不跟着改, 这条变异就变成 **no-op**: 匹配不到 ⇒ 什么都没改 ⇒
            #   "变异后守卫仍绿"被误读成"守卫无效"。锚点失效的变异比没有变异更危险。
            r'^([ \t]+)"BM25_INDEX_PATH": f"\{root\}/packs/\{self\.PACK_ID\}/bm25_index\.pkl",',
            r'\1"BM25_INDEX_PATH": f"{root}/bm25_index.pkl",  # 变异: 派生路径与 conftest 布局不一致',
            ["tests/test_e2e_path_isolation_guard.py"],
        ),
        (
            "浏览器级 E2E 守卫（重新加载重排模型）",
            # 后果: 浏览器级 E2E 在内存允许时把真实模型目录挂进隔离后端,
            # 两个 ~2GB 模型都进进程 ⇒ 重排冷加载时 torch 反序列化独占 GIL
            # ⇒ 事件循环饿死(后端 E2E 实测冻了 42 分钟)。
            BACKEND_ROOT.parent / "frontend" / "e2e" / "globalSetup.ts",
            # ⚠️ 锚点用**精确字面量**: 该文件里注释也会提到 RERANK_ENABLED
            #   (守卫自指), 粗匹配会命中注释。
            r"^([ \t]+)RERANK_ENABLED: 'false',",
            r"\1// 变异: 浏览器级 E2E 又开始加载重排模型",
            ["tests/test_model_local_load_guard.py"],
        ),
        # ── 批次 7-I: 模型加载闸门 (请求路径不再加载模型) ──────────────
        (
            "加载闸门守卫（请求路径不再被拦）",
            # 后果: 请求路径重新开始加载 ~2GB 权重 ⇒ 首请求 TTFT +25s,
            # 而模型目录在坏介质上时"加载"是**永不返回** ⇒ 整个请求挂死
            # (2026-10-22 E2E 实测冻了 42 分钟: 预算早就到期, 但主线程
            #  拿不到 GIL, 连降级日志都打不出来)。
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r'^([ \t]+)_assert_may_use\("嵌入模型", "embedder", wait=True\)',
            r"\1pass  # 变异: 去掉请求路径的加载闸门",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "加载闸门守卫（预加载失败不再粘住）",
            # 后果: 预加载失败后请求路径**又去加载** ⇒ 每次重试都起一个
            # 回收不掉的线程(卡在内核 I/O 里, 连进程都杀不掉), 每个约 1GB。
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r'^([ \t]+)_set_preload_state\("embedder", PRELOAD_FAILED, f"\{type\(e\)\.__name__\}: \{e\}"\)',
            r'\1_set_preload_state("embedder", PRELOAD_READY)  # 变异: 失败也标成 ready(不再粘住)',
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "加载闸门守卫（配置矛盾不再 fail-fast）",
            # 后果: MODEL_PRELOAD_ENABLED=false 且 MODEL_LOAD_ON_REQUEST=false
            # 时服务照常起来, 但**没有任何路径能加载模型** ⇒ 向量检索永久
            # 不可用且不报错(症状与"知识库里没有相关内容"同形)。
            BACKEND_ROOT / "app" / "main.py",
            r'^([ \t]+)if policy\["any_path"\]:',
            r"\1if True:  # 变异: 不再拦配置矛盾",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "加载闸门守卫（业务代码绕过闸门直取裸加载器）",
            # 后果: 请求路径绕过闸门 ⇒ "请求路径不再加载模型"这条不变量
            # 形同虚设, 而且**没人会知道**(闸门还在, 只是没走它)。
            BACKEND_ROOT / "app" / "retrieval" / "reranker.py",
            r"^([ \t]+)if embedding_client\.request_reranker\(\) is None:",
            r"\1if embedding_client._get_reranker() is None:  # 变异: 绕过闸门",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "加载闸门守卫（E2E 不再放行按需加载）",
            # 后果: E2E 显式关掉了预热, 又不许按需加载 ⇒ 被测环境的向量路
            # **永远**不可用 —— 那不是 E2E 要验的东西, 只是把配置改了。
            BACKEND_ROOT / "tests_e2e" / "conftest.py",
            r'^([ \t]+)"MODEL_LOAD_ON_REQUEST": "true",',
            r'\1"MODEL_LOAD_ON_REQUEST": "false",  # 变异: E2E 不再放行按需加载',
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "加载闸门守卫（健康检查不再暴露模型状态）",
            # 后果: "向量路降级"重新变成不可见的事实 —— 症状与"知识库里没有
            # 相关内容"完全同形, 排查者根本想不到去看模型状态。
            BACKEND_ROOT / "app" / "main.py",
            r'^([ \t]+)"models": models_status,',
            r"\1# 变异: 不暴露模型状态",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "加载闸门守卫（重排不可用时不再保序降级）",
            # 后果: 重排的契约是"失败就保序降级"; 抛出去会让 rerank() 的
            # 降级路径失效, 整个检索请求被一条增强项带崩。
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r"^([ \t]+)except RuntimeError as exc:",
            r"\1except ZeroDivisionError as exc:  # 变异: 不再保序降级",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "加载闸门守卫（浏览器级 E2E 不再放行按需加载）",
            # 后果: 浏览器级 E2E 显式关掉了预热, 又不许按需加载 ⇒ 它的
            # 向量召回路**永远**不可用 —— 而这一层的职责恰恰包含向量召回。
            BACKEND_ROOT.parent / "frontend" / "e2e" / "globalSetup.ts",
            # ⚠️ 锚点用**精确字面量**: 该文件里注释也会提到这个名字(守卫自指)。
            r"^([ \t]+)MODEL_LOAD_ON_REQUEST: 'true',",
            r"\1// 变异: 浏览器级 E2E 不再放行按需加载",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "派单可见性守卫（不再判定 intent 与决策的分歧）",
            # 后果: 分歧标记恒为 False ⇒ D-4 说的"无人观测"原样回来:
            # 上游分类与下游派单打架时, 没有任何地方能看出来。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r'^([ \t]+)intent_node and decision and decision != intent_node and decision != "direct"',
            r"\1False  # 变异: 不再判定分歧",
            ["tests/test_trace_dispatch_visibility_guard.py"],
        ),
        (
            "派单可见性守卫（派单摘要不并进 span meta）",
            # 后果: 派单上下文只留在图状态里 ⇒ 没有任何 API 暴露它
            # ⇒ "可计算"但"看不见"(D-4 要的是看得见)。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"^([ \t]+)meta\.update\(dispatch\)",
            r"\1pass  # 变异: 不并入派单摘要",
            ["tests/test_trace_dispatch_visibility_guard.py"],
        ),
        # ── 批次 7-I: 派单上下文带 intent/entities (D-4 的可观测那一半) ──
        (
            "派单上下文守卫（派单记录不带上游证据）",
            # 后果: 上游 intent 节点抽出的实体又被丢掉 ⇒ 同一问题被分类两次,
            # 而"intent 与决策不一致"重新变成无人观测的事实。
            BACKEND_ROOT / "app" / "graph" / "dispatch_log.py",
            r"^([ \t]+)return append\(state, \{\*\*upstream_context\(state\), \*\*entry\}\)",
            r"\1return append(state, entry)  # 变异: 派单记录不带上下文",
            ["tests/test_dispatch_context_guard.py"],
        ),
        (
            "派单上下文守卫（员工派单记成 produce）",
            # 后果: produce 会被 used_agents() 计入 ⇒ supervisor 第二跳
            # "已派过谁"的过滤口径被污染(员工 id 不是 agent), 路由会变。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r'^([ \t]+)"type": "employee_dispatch",',
            r'\1"type": "produce",  # 变异: 用 produce 类型(污染 used_agents)',
            ["tests/test_dispatch_context_guard.py"],
        ),
        (
            "派单上下文守卫（intent 与决策不一致不再可见）",
            # 后果: "上游分类与下游派单打架"这个唯一的信号被吞掉 ⇒
            # 没人知道发生过分歧, 也就没法评估派单质量。
            BACKEND_ROOT / "app" / "graph" / "dispatch_log.py",
            r'^([ \t]+)if decision == intent_node or decision == "direct":',
            r"\1if True:  # 变异: 永远不算不一致",
            ["tests/test_dispatch_context_guard.py"],
        ),
        (
            "派单上下文守卫（把上游证据拼进 supervisor prompt）",
            # 后果: 这是 D-4 最直觉的修法, 但黄金集跑的是**整图**(含
            # supervisor), 门禁余量只有 2 条 ⇒ 动 prompt 会改黄金集基线。
            # 本批的用户决策是"不动 prompt 模板、不动基线" ⇒ 必须钉住。
            # ⚠️ 2026-10-26: supervisor 的消息文本改由本轮形态拼装
            #   (consult 上下文/答复注入只发生在员工对话轮), HumanMessage
            #   的实参从 user_message 变成 user_text —— 锚点跟着走。
            #   逐字守卫本身不变: 普通 Q&A 路径 user_text == user_message。
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            r"^([ \t]+)HumanMessage\(content=user_text\),",
            r'\1HumanMessage(content=user_text + "\n[上游证据] intent=" + str(intent) + " entities=" + str(state.get("entities"))),',
            ["tests/test_dispatch_context_guard.py"],
        ),
        (
            "结论段守卫（有跳过也照抄'全部'）",
            # ⭐ 这条守的是**结论段本身**: 有跳过时还照抄
            #   「全部守卫都证明了自己能红」⇒ **谎报**（本地读者拿到假绿）。
            #   ⚠️ 变异点选在**纯函数的分支条件**上, 而不是打印语句上 ——
            #   打印语句改了只是文案变了, 分支条件改了才是**语义**变了。
            #   ⇒ 期望 tests/test_mutation_conclusion_guard.py 变红。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r"^(\s+)if ok and _skipped_total == 0 and _partial_total == 0:$",
            r"\1if ok:  # 变异: 有跳过时也照抄'全部'",
            ["tests/test_mutation_conclusion_guard.py"],
        ),
        # ── 批次 7-J: P5 员工 prompt 单一真相源 + P7 工具循环降级可观测 ──
        (
            "员工 prompt 单一真相源守卫（契约副本回到 _system_block）",
            # 后果: 同一份规则又有了两份副本(且措辞不同) ⇒ 改一处漏一处,
            # 员工同时有业务系统与工具时, prompt 把同一条规则说两遍。
            BACKEND_ROOT / "app" / "agents" / "employee_prompt.py",
            r'^([ \t]+)return f"我已接入业务系统: \{names\}。"',
            r'\1return f"我已接入业务系统: {names}。需要我**实际执行**时, 必须调用工具, 不许只口头说已经办好了。"',
            ["tests/agents/test_employee_prompt_single_source_guard.py"],
        ),
        (
            "员工 prompt 单一真相源守卫（工具段的契约被删）",
            # 后果: 规则从 prompt 里**消失** ⇒ 有工具的员工可以在"只口头描述
            # 已经做了"的情况下交差 —— 正是这条规则要防的那件事。
            BACKEND_ROOT / "app" / "agents" / "employee_prompt.py",
            r'^([ \t]+)f"\{TOOL_CALL_CONTRACT\}"',
            r"\1# 变异: 工具段的契约被删掉",
            ["tests/agents/test_employee_prompt_single_source_guard.py"],
        ),
        (
            "工具循环降级可见性守卫（降级不写进 state）",
            # 后果: bind_tools 失败后只有一行 warning ⇒ 这一轮一个工具都没调,
            # 而用户的答案"看起来完全正常" ⇒ 无人观测得到(审计 P7)。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^([ \t]+)if degradations:",
            r"\1if False:  # 变异: 降级不落库",
            ["tests/agents/test_tool_loop_degradation_visibility_guard.py"],
        ),
        (
            "工具循环降级可见性守卫（降级覆盖而不是并入）",
            # 后果: LangGraph 的 state 更新是按键覆盖的 ⇒ 上游/上一轮写的
            # 降级记录被清空 —— 症状是"上一轮的降级不见了"。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r'^([ \t]+)result\["degradations"\] = append_degradation\(state, degradations\)',
            r'\1result["degradations"] = list(degradations)  # 变异: 覆盖而不是并入',
            ["tests/agents/test_tool_loop_degradation_visibility_guard.py"],
        ),
        (
            "工具循环降级可见性守卫（降级不并进 span meta）",
            # 后果: 降级只留在图状态里 ⇒ 没有任何 API 暴露它 ⇒ 只是"可计算",
            # 不是"看得见"(7-I 的同款教训: 算过了但谁都不知道)。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"^([ \t]+)meta\.update\(degradation\)",
            r"\1pass  # 变异: 不并入降级摘要",
            ["tests/agents/test_tool_loop_degradation_visibility_guard.py"],
        ),
        # ── 研究员路径(deepagents): 三条降级 + 重写契约 ──────────────
        #   2026-10-23(批次 7-L · P7)。研究员员工**重写**了 _run_turn,
        #   它的工具循环有**三条**不同的退化路径 ⇒ 每条都要留痕、且能区分。
        #   ⭐ 锚点**一律不带行尾 $**: .gitattributes 规定 *.py 为 LF, 但工作区
        #     随时可能是 CRLF ⇒ 多行模式下 $ 只在 \n 前匹配, 中间的 \r 会让
        #     锚点 0 命中 ⇒ 变异变成**空操作** ⇒ 以"守卫没抓到"的面目静默消失。
        #     ⇒ 用 \s* 跨行(它同时吃 \r\n), 不依赖 $。
        (
            "研究员降级留痕守卫（LLM 取不到时退化为单趟却不留痕）",
            # 后果: 这一轮**一个工具都没调**, 而用户的答案"看起来完全正常"
            # ⇒ 无人观测得到(与 P7 同款症状, 但发生在研究员路径上)。
            BACKEND_ROOT / "app" / "agents" / "deep_employee.py",
            r'return self\._answer\(question, context_text\), \[\s*'
            r'tool_loop_degradation\(exc, "llm_unavailable"\)\s*\]',
            r"return self._answer(question, context_text), []",
            ["tests/agents/test_tool_loop_degradation_visibility_guard.py"],
        ),
        (
            "研究员降级留痕守卫（deepagents 工厂失败时不留痕）",
            BACKEND_ROOT / "app" / "agents" / "deep_employee.py",
            r'return self\._answer\(question, context_text\), \[\s*'
            r'tool_loop_degradation\(exc, "deep_agent_factory_failed"\)\s*\]',
            r"return self._answer(question, context_text), []",
            ["tests/agents/test_tool_loop_degradation_visibility_guard.py"],
        ),
        (
            "研究员降级留痕守卫（deepagents invoke 失败时不留痕）",
            BACKEND_ROOT / "app" / "agents" / "deep_employee.py",
            r'return self\._answer\(question, context_text\), \[\s*'
            r'tool_loop_degradation\(exc, "deep_agent_invoke_failed"\)\s*\]',
            r"return self._answer(question, context_text), []",
            ["tests/agents/test_tool_loop_degradation_visibility_guard.py"],
        ),
        # ── 研究员路径: 预算超限的降级 + 答案正文的可见性 ──────────────
        #   2026-12-03(批次 8 · ReAct 循环护栏)。墙钟/轮数闸把这一轮掐断时,
        #   交出去的是**单趟作答** ⇒ 它必须(a)留痕(b)在**答案正文**里说清楚,
        #   否则"如实降级"只存在于 trace 抽屉里, 用户看不见。
        (
            "研究员降级留痕守卫（预算超限时不留痕）",
            BACKEND_ROOT / "app" / "agents" / "deep_employee.py",
            r'return self\._degraded_answer\(question, context_text, exc, budget\), \[\s*'
            r'tool_loop_degradation\(exc, "deep_agent_budget_exceeded"\)\s*\]',
            r"return self._answer(question, context_text), []",
            ["tests/agents/test_tool_loop_degradation_visibility_guard.py"],
        ),
        (
            "研究员降级留痕守卫（工具侧登记的超限不留痕）",
            # ⚠️ 这条是**安全网**那条路径（工具侧登记 + 图正常收尾）——
            #   它的守卫在 test_qa_employee_loop_budget_review.py 里
            #   （test_tool_side_breach_is_reported_even_when_the_graph_ends_normally），
            #   不在 D8 那个文件里（D8 覆盖的是"模型侧抛异常"那条路径）。
            BACKEND_ROOT / "app" / "agents" / "deep_employee.py",
            r'return self\._degraded_answer\(question, context_text, _exc, budget\), \[\s*'
            r'tool_loop_degradation\(_exc, "deep_agent_budget_exceeded"\)\s*\]',
            r"return self._answer(question, context_text), []",
            ["tests/agents/test_qa_employee_loop_budget_review.py"],
        ),
        (
            "研究员降级可见性守卫（答案正文不再前置降级说明）",
            # 后果: 降级记录还在(trace 抽屉里看得见), 但**用户看到的答案**
            # 与正常作答无异 ⇒ "如实降级"对用户不成立。
            # ⚠️ 锚点里的 \\n 匹配的是源码里的**字面** "\n"(两个字符) ——
            #   源码写的是 f"{notice}\n\n---\n\n{answer}", 不是真换行。
            BACKEND_ROOT / "app" / "agents" / "deep_employee.py",
            r'^([ \t]+)return f"\{notice\}\\n\\n---\\n\\n\{answer\}"',
            r"\1return answer  # 变异: 不前置降级说明",
            ["tests/agents/test_qa_employee_loop_budget_review.py"],
        ),
        # ── 普通员工路径（employees.py）的 ReAct 循环护栏 · 批次 C2（2026-12-04）──
        #   背景: 普通员工路径原先**只有步数上限、没有墙钟预算**
        #   ⇒ 8 步 × (模型 ~60s + MCP 写工具 300s) = 一次请求能拖几十分钟。
        #   本批按「方案 A」落地: 检查点全在**动作之间**, **绝不掐断在途写操作**
        #   （掐断 ≠ 取消 ⇒ 模型下一步换 step_index 重试 ⇒ 幂等键不同 ⇒ 真执行 ⇒ 重复写）。
        #   ⚠️ 替换串必须是**能通过 Python 语法检查**的（_mutate 里 compile() 兜底）,
        #     且锚点要**唯一命中**（re.search 只取第一处 ⇒ 多处同名会改错地方）。
        (
            "普通员工路径预算守卫（工具调用前的额度检查被摘掉）",
            # 后果: 预算耗尽后**照样启动新动作** ⇒ 同轮第二个工具也会跑
            #   ⇒ 幂等键含 step_index 与 args ⇒ 键不同 ⇒ 真执行 ⇒ 重复工单。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^([ \t]+)if budget\.remaining\(\) <= 0:$",
            r"\1if False:  # 变异: 工具调用前的额度检查被摘掉",
            [
                "tests/agents/test_employee_tool_loop_budget_guard.py",
                "tests/agents/test_qa_employee_tool_loop_budget_guard.py",
            ],
        ),
        (
            "普通员工路径预算守卫（步数用满改回抛 RuntimeError）",
            # 后果: 回到旧行为 ⇒ 任务判 FAILED ⇒ 用户只见「服务暂时不可用」,
            #   且「如实降级」不成立。
            # ⚠️ 锚点**整块匹配**三行(赋值 + 参数 + 收尾) ⇒ 只留一行 raise,
            #   剩下的行数由锚点吃掉 ⇒ 否则会留下悬空的括号 ⇒ 语法错。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^([ \t]+)step_exc = AgentBudgetExceeded\(\n[ \t]+KIND_ROUNDS, limit=self\.MAX_TOOL_STEPS, detail=\"[^\"]*\"\n[ \t]+\)$",
            r"\1raise RuntimeError('变异: 步数用满改回抛错')  # 变异",
            [
                "tests/agents/test_employee_tool_loop_budget_guard.py",
                "tests/agents/test_qa_employee_tool_loop_budget_guard.py",
            ],
        ),
        (
            "普通员工路径预算守卫（模型调用不再掐表）",
            # 后果: 挂死的模型不被掐断 ⇒ 一轮就能吃满 MCP/模型侧的全部超时。
            # ⚠️ 锚点**整块匹配**整个 budget.call(...) 调用 ⇒ 只留一行裸调用。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^([ \t]+)resp = budget\.call\(\n[ \t]+lambda: chat_invoke\(llm_with_tools, messages, node=self\.name\),\n[ \t]+label=\"model\",\n[ \t]+\)$",
            r"\1resp = chat_invoke(llm_with_tools, messages, node=self.name)  # 变异: 模型调用不再掐表",
            [
                "tests/agents/test_employee_tool_loop_budget_guard.py",
                "tests/agents/test_qa_employee_tool_loop_budget_guard.py",
            ],
        ),
        (
            "普通员工路径预算守卫（额度改成调用点硬编码）",
            # 后果: 额度不再来自 settings ⇒ 改配置不生效, 且守卫认不出「数值被改大」。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^([ \t]+)round_limit=settings\.EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT,$",
            r"\1round_limit=30.0,  # 变异: 额度改成调用点硬编码",
            [
                "tests/agents/test_employee_tool_loop_budget_guard.py",
                "tests/agents/test_qa_employee_tool_loop_budget_guard.py",
            ],
        ),
        (
            "普通员工路径降级码守卫（原因码被换掉）",
            # 后果: 前端码表覆盖失效 ⇒ 用户看到原始码, 分不清是「步数用满」
            #   还是「墙钟超限」。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r'"employee_tool_loop_max_steps"',
            r'"mutated_reason_code"',
            [
                "tests/agents/test_employee_tool_loop_budget_guard.py",
                "tests/agents/test_qa_employee_tool_loop_budget_guard.py",
            ],
        ),
        (
            "普通员工路径降级可见性守卫（答案正文不再前置降级说明）",
            # 后果: 降级记录还在(trace 抽屉里看得见), 但**用户看到的答案**
            #   与正常作答无异 ⇒ 「如实降级」对用户不成立。
            # ⚠️ 锚点里的 \\n 匹配的是源码里的**字面** "\n"(两个字符) ——
            #   源码写的是 f"{notice}\n\n---\n\n{answer}", 不是真换行。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r'^([ \t]+)return f"\{notice\}\\n\\n---\\n\\n\{answer\}"',
            r"\1return answer  # 变异: 不前置降级说明",
            [
                "tests/agents/test_employee_tool_loop_budget_guard.py",
                "tests/agents/test_qa_employee_tool_loop_budget_guard.py",
            ],
        ),
        (
            "普通员工路径预算守卫（照抄研究员路径: 把工具也包进 budget.call）",
            # 后果: **掐断在途写操作** ⇒ 被放弃的线程仍在 MCP 那边把动作做完,
            #   而模型下一步换 step_index 重试 ⇒ 幂等键不同 ⇒ 真执行 ⇒ 重复工单。
            #   ⚠️ 这是本批最核心的不变式, 必须有独立变异钉住。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^([ \t]+)out = tool\.invoke\(args if isinstance\(args, dict\) else \{\}\)$",
            r"\1out = budget.call(lambda: tool.invoke(args if isinstance(args, dict) else {}), label='tool')  # 变异: 工具被包进预算",
            [
                "tests/agents/test_employee_tool_loop_budget_guard.py",
                "tests/agents/test_qa_employee_tool_loop_budget_guard.py",
            ],
        ),
        # ── 降级任务可见性（P1 批次 · 2026-12-04）────────────────────────
        #   背景: 步数用满从「抛 RuntimeError ⇒ 任务 FAILED」改成「单趟作答 +
        #     降级记录」后，任务状态由动作成败决定（runner.py 不看 degradations）
        #     ⇒ 任务列表显示 DONE、答案却说「工具调用未完成」＝口径不一致。
        #   本批把降级明细写进 tasks.result_json（API 契约）+ 前端任务卡显示标记。
        (
            "降级任务可见性守卫（降级明细不落 result_json）",
            # 后果: 降级只经 trace span 暴露，而任务列表没有 run_id ⇒
            #   任务列表页**永远看不到**这次任务降级过 ⇒ 口径不一致没修掉。
            BACKEND_ROOT / "app" / "tasks" / "runner.py",
            r"^([ \t]+)repo\.merge_result\(task_id, \{\"degradations\": degradations\}\)$",
            r"\1pass  # 变异: 降级明细不落 result_json",
            ["tests/tasks/test_degraded_task_visibility.py"],
        ),
        (
            "降级任务可见性守卫（状态收敛时把已落明细丢掉）",
            # 后果: finalize_task 是**整体覆盖** result_json ⇒ 不把已落的明细带过去
            #   就被抹掉 ⇒ 审批往返（resume.py 也走 finalize_task）丢明细。
            BACKEND_ROOT / "app" / "tasks" / "runner.py",
            r"^([ \t]+)result\[\"degradations\"\] = existing_degradations$",
            r"\1pass  # 变异: 状态收敛时丢掉已落的降级明细",
            ["tests/tasks/test_degraded_task_visibility.py"],
        ),
        (
            "降级任务可见性守卫（坏 JSON 不容错）",
            # 后果: result_json 是**用户写**的 TEXT ⇒ 坏了就把页面带崩
            #   （解析失败必须返回「没有降级」，不能抛）。
            # ⚠️ 锚点必须**整块匹配 try/except 四行** ⇒ 只改引号风格是
            #   「变异没落地」⇒ 守卫不会红（假绿）。第一版就踩了这个坑。
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            r'^([ \t]+)try:\n[ \t]+data = json\.loads\(row\.get\("result_json"\) or "\{\}"\)\n[ \t]+except \(TypeError, ValueError\):\n[ \t]+return \{\}$',
            r'\1data = json.loads(row.get("result_json") or "{}")  # 变异: 去掉坏 JSON 容错',
            ["tests/tasks/test_degraded_task_visibility.py"],
        ),
        (
            "降级任务可见性守卫（前端：只标 DONE 的判定被改掉）",
            # 后果: FAILED/CANCELLED 的状态标签已经说了「没成」⇒ 再叠「有降级」
            #   是噪音；但 DONE 不标 ⇒ 任务卡与答案正文互相矛盾的口径又回来了。
            # ⚠️ .tsx 的替换串注释必须写 `// 变异:`（`#` 在 TS 里不是注释）。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DegradedBadge.tsx",
            r"^export const DEGRADED_STATUS = 'DONE'$",
            "export const DEGRADED_STATUS = 'FAILED'  // 变异: 只标 DONE 的判定被改掉",
            ["tests/degradedTaskVisibility.test.tsx"],
        ),
        (
            "降级任务可见性守卫（前端：降级明细解析恒为空）",
            # 后果: 标记永远不出现 ⇒ 用户看到的任务与正常完成的没区别。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DegradedBadge.tsx",
            r"^([ \t]+)if \(!Array\.isArray\(list\)\) return \[\]$",
            r"\1if (false) return []  // 变异: 降级明细解析恒为空",
            ["tests/degradedTaskVisibility.test.tsx"],
        ),
        # ── 工具调用 span 埋点（2026-12-04 · AI 应用工程师）────────────────
        #   背景: 生产 agent_traces 里 kind='tool' 的行数 = 0 ⇒ 员工侧墙钟预算
        #     （30s/60s）里"工具那一半"是**推断**不是实测。
        #   本批在 ActionBus.invoke（**唯一**收口，覆盖两条 ReAct 路径 + 审批恢复）
        #     补一条 kind='tool' 的 span：只记元数据（工具名/耗时/成败/风险档/
        #     是否命中预算阈值），**参数与结果的正文一个字都不落库**。
        (
            "工具 span 埋点守卫（字段名退���成 budget_cut）",
            # 后果: 字面读作「被掐断」⇒ 普通员工路径**从不掐断在途工具**
            #   ⇒ 落库数据会把"自己慢"说成"被预算掐断" ⇒ 看数据的人误判。
            BACKEND_ROOT / "app" / "observability" / "tool_span.py",
            r'^META_BUDGET_EXCEEDED = "budget_exceeded"$',
            r'META_BUDGET_EXCEEDED = "budget_cut"  # 变异: 字段名退回 budget_cut',
            ["tests/observability/test_tool_span_metering.py"],
        ),
        (
            "工具 span 埋点守卫（阈值判据退回 min）",
            # 后果: ActionBus 是**公共层**，ActionRequest 里没有 employee_id
            #   ⇒ 分不清当前是哪条路径 ⇒ 取 min 会拿较紧的那条去判 ⇒
            #   在较宽路径上把正常的慢动作误标成"命中预算阈值"。
            BACKEND_ROOT / "app" / "observability" / "tool_span.py",
            r"^([ \t]+)META_BUDGET_ROUND_LIMIT_MS: round\(max\(round_agent_ms, round_tool_loop_ms\), 1\),$",
            r"\1META_BUDGET_ROUND_LIMIT_MS: round(min(round_agent_ms, round_tool_loop_ms), 1),  # 变异: 判据退回 min",
            ["tests/observability/test_tool_span_metering.py"],
        ),
        (
            "工具 span 埋点守卫（两条路径的上限值只落一个）",
            # 后果: 读数据的人无法判断"这条到底超没超**它那条路径**的上限"
            #   ⇒ 只能自己猜 ⇒ 又回到"口径不唯一"。
            BACKEND_ROOT / "app" / "observability" / "tool_span.py",
            r"^([ \t]+)META_BUDGET_ROUND_LIMIT_TOOL_LOOP_MS: round\(round_tool_loop_ms, 1\),$",
            r"\1META_BUDGET_ROUND_LIMIT_MS: round(round_tool_loop_ms, 1),  # 变异: 只落一个上限值",
            ["tests/observability/test_tool_span_metering.py"],
        ),
        (
            "重写契约守卫（研究员的 _run_turn 返回注解不再是元组）",
            # 后果: deep_employee 重写了父类的 _run_turn, 而父类节点里是
            # `answer, degradations = self._run_turn(...)` ⇒ 返回 str 时一解包
            # 就 TypeError ⇒ 研究员员工一进节点就崩。
            # ⚠️ deep_employee 有 `from __future__ import annotations`
            #   ⇒ 注解**不被求值** ⇒ 改注解**不影响运行时**
            #   ⇒ 这条变异是纯静态的: 恰好证明"契约守卫"这条性质本身有效,
            #     不会靠运行时巧合变红。
            BACKEND_ROOT / "app" / "agents" / "deep_employee.py",
            r"def _run_turn\(self, emp_id: str, question: str, context_text: str, "
            r"action_ctx\) -> tuple\[str, list\[dict\]\]:",
            r"def _run_turn(self, emp_id: str, question: str, context_text: str, "
            r"action_ctx) -> str:",
            ["tests/agents/test_tool_loop_degradation_visibility_guard.py"],
        ),
        (
            "变异「改坏了」判定守卫（窗口不再带哨兵 ⇒ 假红复活）",
            # 后果: 标记词("Transform failed")落在尾部窗口**之外**时判定失明 ⇒
            #   一条"文件被改坏、守卫**一句断言都没执行**"的变异被记成
            #   "✅ 变异后变红" = **假红** ⇒ 那条守卫其实什么也没证明,
            #   而整轮结论却写着"全部守卫都证明了自己能红"(实测踩到:
            #   前端那条替换串用了 Python 风格的 `#` 注释 ⇒ TS 语法错误)。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r"^([ \t]+)if _is_broken_mutation\(out\):$",
            r"\1if False:  # 变异: 窗口不再带哨兵",
            ["tests/test_mutation_broken_detection_guard.py"],
        ),
        # ── 脚本编码（.ps1 的 UTF-8 BOM）: 2026-10-23 ─────────────────
        (
            "脚本编码守卫（去掉 .ps1 的 UTF-8 BOM）",
            # ⭐ 这条守的不是某一行代码, 而是**文件编码**本身 ——
            #   Windows PowerShell 5.1 读**无 BOM** 的 .ps1 时按 ANSI 代码页解码
            #   ⇒ 注释里的中文字节把**换行吃掉** ⇒ 紧跟其后那行**不执行且不报错**。
            #   受影响的正是 run_tests_safe.ps1 里的
            #   `$stamp = (Get-Date).ToString('yyyyMMdd-HHmmss-fff')`
            #   ⇒ 日志路径里的时间戳是空的 ⇒ "日志路径每次运行唯一"那条改动
            #   **等于没生效**(路径仍然只是 PID 唯一)。
            #
            # ⚠️ 变异点选在**字节**上(BOM)而不是某一行代码上 ——
            #   因为这个守卫守的**就是**编码; 而"编码被无声改坏"恰恰是
            #   最不容易被人想到的一类回归(改的人不会觉得自己动了字节头)。
            #   锚点 r"^\ufeff" 全文**只命中一次**(文件开头)⇒ 不会误伤别处;
            #   替换串为空 ⇒ 正好去掉 3 字节 BOM。
            #   还原时 BOM 会被**原样写回**(读进来是 "\ufeff", 写出去仍是 EF BB BF)
            #   ⇒ 逐字节一致(已用真实模块的 _mutate 在副本上预演:
            #     锚点命中 1 次 / 变异后少 3 字节 / 还原后 sha256 相同)。
            BACKEND_ROOT / "scripts" / "dev" / "run_tests_safe.ps1",
            r"^\ufeff",
            "",
            ["tests/test_script_encoding_guard.py"],
        ),
        # ── 降级看得见 (2026-10-23, 批次 7-M) ───────────────────────────
        (
            "降级配对守卫（配对记录退回扁平数组 zip ⇒ 张冠李戴）",
            # 后果: degradation_entries 由 zip(stages, reasons) 拼出 ⇒ 一条
            #   "只有 reason 没有 stage" 的记录会被挂到**下一条**的 stage 上
            #   ⇒ 前端报"工具循环降级", 实际发生的是"一条没标阶段的降级"
            #   ⇒ 排查者被**带偏** —— 这正是"降级看得见"的反面:
            #     看见了, 但看见的是错的。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"^(\s+)\"degradation_entries\": paired,$",
            r'\1"degradation_entries": [{"stage": s, "reason": r} for s, r in zip(stages, reasons)],  # 变异: 配对改成 zip',
            ["tests/observability/test_degradation_pairing_guard.py"],
        ),
        (
            "降级可见性守卫（前端不再渲染降级这一栏）",
            # 后果: 抽屉里那一栏永远不出现 ⇒ 降级又回到"只到 API 层"
            #   ⇒ "可计算"不是"看得见"(批次 7-I 的同款教训)。
            #   典型症状: 工具循环降级后答案"看起来完全正常",
            #   而这一轮一个工具都没调 —— 没有这一栏就没有任何证据支持它。
            # ⚠️ 替换串必须是 **TypeScript 的 `//`**, 不能用 Python 的 `#`
            #   (2026-10-23 实踩: `#` 在 TS 里是语法错误 ⇒ esbuild 转译失败
            #    ⇒ vitest 收集 0 个用例 ⇒ **假红**)。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRunDrawer.tsx",
            r"^(\s+)\{degradationRows\.length > 0 \? \($",
            r"\1{degradationRows.length > 99 ? (  // 变异: 降级这一栏不再出现",
            ["tests/traceDegradation.test.tsx"],
        ),
        (
            "降级前端配对守卫（旧行也硬配扁平数组 ⇒ 张冠李戴）",
            # 后果: 前端拿到"旧行"(只有两个扁平数组)时, 不再检查长度是否相等
            #   ⇒ 直接按下标配对 ⇒ 一条没 stage 的记录被挂到别的 stage 上。
            #   ⭐ 前端这侧必须自己守住: 库里**已存**的旧行没有
            #     degradation_entries, 后端再严谨也救不了那一批。
            BACKEND_ROOT.parent / "frontend" / "src" / "degradations.ts",
            r"^(\s+)const canPair = stages\.length > 0 && stages\.length === reasons\.length$",
            r"\1const canPair = stages.length > 0  // 变异: 硬配扁平数组",
            ["tests/traceDegradation.test.tsx"],
        ),
        # ── 「变异把文件改坏了」判定的自撞一族 (2026-10-23, 批次 7-M) ────
        # ⚠️ 这三条守的是**同一个性质的三条失效路径**:
        #   "文件坏了(守卫根本没跑)" 与 "守卫真的红了" 必须能分开 ——
        #   分错了, 前者会被记成「✅ 守卫能红」(假红), 后者会被记成
        #   "守卫根本没跑"(那条变异不算数 ⇒ 整轮 rc=1)。
        #   ⇒ 2026-10-23 实测: 守哨兵的守卫把哨兵常量的 repr 打进失败输出
        #   ⇒ 老实现全文扫描哨兵 ⇒ 自己判成"文件坏了" ⇒ 整轮 rc=1。
        (
            "变异分类守卫（不再按前缀判'文件坏了' ⇒ 假红复活）",
            # 后果: 跑器把哨兵前缀到窗口上了, 但调用方**不认前缀** ⇒
            #   "文件坏了"被分类成 "red" ⇒ 一条"守卫一句断言都没执行"的
            #   变异又被记成「✅ 变异后变红」= **假红**(7-L 修的那个坑复活)。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r"^(\s+)if failed and out\.startswith\(_BROKEN_SENTINEL\):$",
            r"\1if False:  # 变异: 不再按前缀判'文件坏了'",
            ["tests/test_mutation_broken_detection_guard.py"],
        ),
        (
            "变异分类守卫（不再先看失败计数 ⇒ 断言文案里的标记词又会被当真）",
            # 后果: 判据退回"只看标记词" ⇒ 守卫的**断言文案里**只要出现
            #   "Transform failed with" 之类字样, 就把自己判成"文件坏了"
            #   ⇒ 明明红了却被记成"守卫根本没跑"(2026-10-23 实踩那一类)。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r"^(\s+)if _has_failed_count\(out\):$",
            r"\1if False:  # 变异: 不再先看失败计数",
            ["tests/test_mutation_broken_detection_guard.py"],
        ),
        (
            "变异分类守卫（哨兵又被放回'坏了'的标记词集合）",
            # 后果: 哨兵重新变成**全文扫描**的证据 ⇒ 守哨兵的守卫,
            #   pytest 会把常量的 repr 打进失败输出 ⇒ 它把自己判成"文件坏了"
            #   ⇒ 整轮 rc=1(2026-10-23 实测踩到的那一次)。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r"^(\s+)\"No test files found\",$",
            r'\1"No test files found", _BROKEN_SENTINEL,  # 变异: 哨兵又算证据',
            ["tests/test_mutation_broken_detection_guard.py"],
        ),
        # ── 办公室「数据通路」的并发与轮询不变量(2026-10-23) ─────────
        # ⭐ 为什么这一组值得单列: 办公室场景化之后, 前端守卫分成了两份
        #   (officeScene = 画面语义 / virtualOffice = 数据与并发),
        #   而**数据与并发**那一份当时**一条变异都没有** ——
        #   于是"过期响应丢弃""抽屉竞态""轮询幂等"这几条最贵的守卫,
        #   把实现删掉**一条都不会红**(2026-10-23 实测: 注册表里
        #   没有任何条目指向 frontend/src/stores/office.ts)。
        (
            "办公室数据通路守卫（概览的过期响应不再丢弃）",
            # ⭐ 10s 轮询下慢响应可能后到 —— 不比对序号的话, 8 秒前发出的
            #   请求会把 2 秒前拿到的**新**状态覆盖成**旧**状态,
            #   界面上表现为"员工的状态倒着跳回去"(比不轮询还糟)。
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "office.ts",
            # ⚠️ 锚点必须带**前瞻**: loadOverview 里 `if (seq !== overviewSeq) return`
            #   有**两处**(try 里一处 / catch 里一处), 缩进一模一样 ⇒ 裸锚点
            #   命中 2 次, 变异落到哪一处全靠"谁先出现"(不可复现)。
            #   用"下一行是 set({" 锁定 try 里那处。
            r"^([ \t]+)if \(seq !== overviewSeq\) return(?=\n[ \t]+set\(\{)",
            r"\1if (seq === overviewSeq) return  // 变异: 过期响应不再丢弃",
            ["tests/virtualOffice.test.tsx"],
        ),
        (
            "办公室数据通路守卫（详情的竞态守卫反转）",
            # ⚠️ 同样两处(seq 检查在 try 与 catch 各一处) ⇒ 用前瞻锁定
            #   try 里那处。⭐ 前瞻必须允许**跨过注释行**:
            #   try 那条与下一条 employee_id 校验之间夹着一段注释,
            #   而 catch 那条后面跟的是 set(...) ⇒ 两者因此可区分。
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "office.ts",
            r"^([ \t]+)if \(seq !== detailSeq\) return(?=(?:\n[ \t]+//[^\n]*)*\n[ \t]+if \(detail\.employee_id !== employeeId\) \{$)",
            r"\1if (seq === detailSeq) return  // 变异: 详情竞态守卫反转",
            ["tests/virtualOffice.test.tsx"],
        ),
        (
            "办公室数据通路守卫（详情不校验 employee_id ⇒ A 的数据顶着 B 的标题）",
            # ⭐ 这条防线原先**没人守**: 竞态守卫(seq)在它前面就把旧响应拦掉了,
            #   于是"返回的员工不是我要的那个"这条分支**从未被测过**。
            #   守卫已补(2026-10-23), 这条变异是它的证明。
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "office.ts",
            # ⚠️ 锚点跟着产品代码的形态走: 这条分支 2026-10-23 从一行
            #   `if (...) return` 改成了**带 set 的多行块**(收掉 loadingDetail),
            #   所以锚点从 `... return$` 改成 `... \{$`。
            #   ⭐ 替换只替换**匹配到的那一行**, 后面的 set/return/} 原样留着
            #   ⇒ 变异后的代码仍合法, 且语义 = "不再校验 employee_id"。
            r"^([ \t]+)if \(detail\.employee_id !== employeeId\) \{$",
            r"\1if (detail.employee_id === employeeId) {  // 变异: 不再校验 employee_id",
            ["tests/virtualOffice.test.tsx"],
        ),
        (
            "办公室数据通路守卫（轮询不再幂等 ⇒ 视图反复挂载会堆出 N 个定时器）",
            # ⭐ startPolling 幂等是"单一计时器"纪律的根: 不幂等 ⇒
            #   每挂载一次多一个 interval ⇒ 请求量翻 N 倍(10s 一次 → 雪崩)。
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "office.ts",
            r"^([ \t]+)if \(pollTimer !== null\) return$",
            r"\1if (pollTimer === null) return  // 变异: 轮询不再幂等",
            ["tests/virtualOffice.test.tsx"],
        ),
        (
            "办公室数据通路守卫（stopPolling 不清计时器 id ⇒ 之后再 start 建不出来）",
            # ⭐ stopPolling 只 clearInterval 而**不清 id** ⇒ 下一次 startPolling
            #   看到 pollTimer 仍非 null ⇒ 直接 return ⇒ 轮询**再也不回来**。
            #   症状是"停了之后轮询永久停止", 没有任何报错。
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "office.ts",
            r"^([ \t]+)pollTimer = null$",
            r"\1// 变异: stopPolling 不清计时器 id",
            ["tests/virtualOffice.test.tsx"],
        ),
        (
            "办公室数据通路守卫（详情失败不再记 error）",
            # ⚠️ 详情失败**必须**留下可见的错误 —— 静默失败会被读成
            #   "这个人没有任务", 那是一次取不到被演成了日常。
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "office.ts",
            r"^([ \t]+)set\(\{ detailError: e\?\.message \?\? String\(e\), loadingDetail: false, detail: null \}\)$",
            r"\1set({ detailError: null, loadingDetail: false, detail: null })  // 变异: 详情失败不记 error",
            ["tests/virtualOffice.test.tsx"],
        ),
        (
            "办公室数据通路守卫（unknown 态没有文案 ⇒ 界面上是一块空白）",
            # ⭐ 五个 work_state 取值里, "unknown" 最容易被漏掉(它不在
            #   "跑/等批/排/闲"这组直觉里)。文案表缺一项 ⇒ 界面上
            #   直接空白, 而"空白"既不像状态也不像报错。
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)unknown: '状态未知',$",
            r"\1unknown: '',  // 变异: unknown 态没有文案",
            ["tests/virtualOffice.test.tsx"],
        ),
        # ── 注册表自检器本身(2026-10-23, 批次 7-O) ────────────────────
        (
            "注册表自检守卫（清单有问题时不再报 ⇒ 锚点写错又退回静默跳过）",
            # ⭐ 这条守的是**校验器自己**: 它的判据是"锚点命中 0 次 ⇒ 报出来"。
            #   把那个 append 去掉, 校验器就会对**任何**坏条目说"没问题"
            #   ⇒ 本批修的那个坑(锚点写错 ⇒ 静默跳过)原地复活, 而且**没人看得出来**。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            # ⚠️ 锚点用 `.*` 吃掉整行: 这一行含 f-string 的花括号与 `!r`,
            #   逐字转义既难读又易错; 而"整行被替换掉"才是我们要的语义。
            r"^(\s+)problems\.append\(f\"锚点命中 0 次.*\)$",
            r"\1pass  # 变异: 不再报「锚点命中 0 次」",
            ["tests/test_mutation_registry_guard.py"],
        ),
        # ── 办公室「页面层」的 5 条守卫(2026-10-23, 批次 7-P) ───────────
        # ⭐ 为什么补这一组: 7-O 把「数据通路」(stores/office.ts) 那份补进了
        #   变异基线, 但 `tests/virtualOffice.test.tsx` 里**页面层**的守卫
        #   仍然一条都没有对应条目 —— 而这份文件是同伴 7-N 场景化之后
        #   与场景守卫**分工**出来的第二份。
        (
            "办公室页面守卫（概览失败不再走显式错误态）",
            # ⭐ 「失败 ≠ 全员空闲」这条纪律的**实现点**就在这个 if 上:
            #   条件写成 `employees.length === 0` 才会在"没取到数据"时走进错误态;
            #   一旦改成 `> 0`, 失败就落进"名册里还没有员工"的空态 ——
            #   界面不再说"取不到", 而是说"没人", 那也是**谎报**。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "VirtualOffice.tsx",
            r"^([ \t]+)if \(error && employees\.length === 0\) \{$",
            r"\1if (error && employees.length > 0) {  // 变异: 失败不再走显式错误态",
            # ⭐ 批次 7-V: 这条**同一行为**在两份守卫里都被断言 ——
            #   `virtualOffice.test.tsx` 的「概览失败」与 `officeScene.test.tsx`
            #   的「概览失败」⇒ 一条变异挂两个文件（`_run_tests` 是 OR 语义），
            #   在**两个文件里各认领一次**（同文件内仍然一对一）。
            ["tests/virtualOffice.test.tsx", "tests/officeScene.test.tsx"],
        ),
        (
            "办公室页面守卫（降级横幅的显示条件被反转）",
            # ⭐ degraded = "后端判据不可信" ⇒ 必须**显式摆出来**。
            #   条件反转后: 降级时反而不显示, 健康时反而显示 ——
            #   两条守卫("降级有横幅" / "健康没横幅")同时红。
            #   ⚠️ 替换串在 **JS 表达式**里(`{...}` 内的 `&&` 之后) ⇒ `//` 注释合法。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "VirtualOffice.tsx",
            r"^([ \t]+)\{degraded && \($",
            r"\1{!degraded && (  // 变异: 横幅的显示条件被反转",
            # ⭐ 批次 7-V: 横幅的**存在条件**在两份守卫里都被断言 ⇒ 跨文件挂载。
            #   ⚠️ 这条会同时打红"降级时要有横幅"与"健康时不能有横幅"**两条**用例
            #   ⇒ 严格口径下它只能认领其中一条(另一条另配专属变异)。
            ["tests/virtualOffice.test.tsx", "tests/officeScene.test.tsx"],
        ),
        (
            "办公室页面守卫（降级横幅的文案不再说「状态未知」）",
            # ⭐ 横幅不只是"有"就够了 —— 它必须**说清是状态未知而不是空闲**。
            #   文案改成"一切正常"时, 横幅还在, 但它开始**撒谎**。
            # ⚠️⚠️ 替换串落在 **JSX 文本节点**里 ⇒ `//` 注释**会被当字面量渲染出来**
            #   (JSX 文本不是 JS) ⇒ 这里只能给纯文本, 不能照搬表达式里的写法。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "VirtualOffice.tsx",
            # ⚠️ 锚点用 `.` 吃掉中文引号: 逐字转义那对全角引号既难读又易错;
            #   而"整段被替换"正是我们要的语义。
            r"当前显示的是.状态未知.，不是.空闲.",
            r"当前显示的是一切正常，不是空闲",
            ["tests/virtualOffice.test.tsx"],
        ),
        (
            "办公室页面守卫（空名册的文案不再是「名册里还没有员工」）",
            # ⭐ 空名册必须说清"是没人"而不是"出错了" —— 这条空态文案是
            #   唯一区分两者的东西。（同样是 JSX 文本 ⇒ 不能带注释。）
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "VirtualOffice.tsx",
            r"名册里还没有员工",
            r"暂无数据",
            ["tests/virtualOffice.test.tsx"],
        ),
        (
            "办公室页面守卫（点击工位不再打开抽屉）",
            # ⭐ 点击 → 抽屉是这页的主交互。onOpen 换成空函数 ⇒ 点什么都没反应,
            #   而页面**看起来一切正常**(工位照常渲染) ⇒ 只有端到端点击能抓到。
            # ⚠️ 替换串落在 **JSX 属性表**里 ⇒ 不能带 `//`(那会让 esbuild 转译失败
            #   ⇒ 守卫压根没跑 = **假绿**)。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "VirtualOffice.tsx",
            # ⭐ 2026-10-29 批次 8-E: 8-C 的双模块 IA 把抽屉收进全局 drawer store ⇒
            #   `onOpen={selectEmployee}` 变成 `onOpen={(id) => openDrawer('employee', ...)}`。
            #   锚点跟着搬家 —— 变异要打的仍然是"点击工位不再打开抽屉"**这件事**，
            #   而不是"某个具体写法"（属性搬家时锚点必须跟着搬，见 AGENTS.md 批次 8-E）。
            r"onOpen=\{\(id\) => openDrawer\('employee', \{ employeeId: id \}\)\}",
            r"onOpen={() => undefined}",
            # ⭐ 批次 7-V: 点击 → 抽屉这条交互在两份守卫里都被断言 ⇒ 跨文件挂载。
            ["tests/virtualOffice.test.tsx", "tests/officeScene.test.tsx"],
        ),
        (
            "办公室页面守卫（工位不再可键盘聚焦）",
            # ⭐ 键盘可达是 a11y 的底线: tabIndex={0} 让工位能进 Tab 序列。
            #   改成 -1 ⇒ 键盘用户**根本走不到这个工位** —— 而鼠标点击照常可用,
            #   所以这类退化在鼠标测试里完全看不见。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            r"^([ \t]+)tabIndex=\{0\}$",
            r"\1tabIndex={-1}",
            # ⭐ 批次 7-V: 键盘可达在两份守卫里都被断言 ⇒ 跨文件挂载。
            ["tests/virtualOffice.test.tsx", "tests/officeScene.test.tsx"],
        ),
        (
            "参数处理守卫（未知参数不再报错退出）",
            # ⭐ 这一条变异的是**本脚本自己**。
            #   旧实现是手写 argv 判断 ⇒ 传错参数被**静默忽略**然后整轮开跑
            #   (本机 ≈ 43 分钟) ⇒ 症状("跑完了")与真相("跑的不是你以为的那一片")
            #   **无法区分**。改成 parse_known_args ⇒ 未知参数被忽略 ⇒
            #   守卫「未知参数必须报错」那条红。
            # ⚠️ 守卫必须**走子进程**才看得到本文件的变异结果 ——
            #   进程内 import 拿到的是**变异前**的模块 ⇒ 断言进程内 = 永远绿。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r"^    _cli_args = _build_arg_parser\(\)\.parse_args\(\)",
            "    _cli_args = _build_arg_parser().parse_known_args()",
            ["tests/test_mutation_shard_guard.py"],
        ),
        (
            "分片守卫（分片不再轮转 ⇒ 各片重叠且漏条目）",
            # ⭐ 分片是"把一轮拆成几片"的机制 ⇒ 一旦某片漏了条目或两片重叠,
            #   "这一轮验证过全部"就是**谎报**。
            #   把轮转 b[index::total] 改成 b[0::total] ⇒ 每片都拿到同一批
            #   ⇒ 并集 != 全集 ⇒ 守卫「分片不重不漏」那条红。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r"^        b = b\[index::total\]",
            "        b = b[0::total]",
            ["tests/test_mutation_shard_guard.py"],
        ),
        # ── CI「超时预算」校验器自己的守卫 (2026-10-23, 批次 7-T) ─────────────
        # ⭐ `scripts/dev/ci_timeout_budget.py` 是 CI 里**跑变异之前**的一步:
        #   它把「条数」按 AST 从**上面那个注册表**数出来, 把「上限」按式子算出来再比。
        #   ⚠️ 如果它**坏了**, 最坏情况是**默默放行** ⇒ 预算过期了也没人知道
        #   ⇒ 门禁又退回到「job 被 kill ⇒ 一条失败断言都没有」的老症状。
        # ⇒ 下面两条各打**一个不同的性质**:
        #   ① 上限算不出来(永远 0)  ⇒ 「上限不够」那条该红;
        #   ② 预算块读不到时不报缺 ⇒ 「预算块被删」那条该红(它要求退出码 2)。
        (
            "CI 预算守卫（需要的上限永远算成 0）",
            # ⭐ `required_minutes` 是「上限对不对」这件事的**唯一**算式。
            #   它永远返回 0 ⇒ `timeout < need` 永远不成立 ⇒
            #   「上限改小 ⇒ 必须红」那条守卫变成永远绿 ⇒ 门禁形同虚设。
            # ⚠️ 分片路径走的是 `shard_requirements` 里的 `math.ceil`(不经这里),
            #   所以这条变异**不会**误伤分片那条 ⇒ 两条性质彼此独立。
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r"^    return math\.ceil\(total_seconds / 60\.0 \* safety_factor\)$",
            "    return 0  # 变异: 需要的上限永远算成 0 => 上限检查形同虚设",
            ["tests/test_ci_timeout_budget_guard.py"],
        ),
        (
            "CI 预算守卫（预算块读不到时不报缺失）",
            # ⭐ fail-closed 被去掉: 预算块整段被删 ⇒ `read_budget` 返回空 ⇒
            #   正常路径会返回退出码 2(配置坏了); 改成"补一份默认值" ⇒
            #   退出码变成 1(预算对不上) ⇒ 「预算块被删 ⇒ 必须红(退出码 2)」那条红。
            #   ⇒ 退化方向是"从红变成别的红"而不是"从红变成绿"? —— **正是**:
            #   守卫断言的是**退出码 2**, 退化成 1 ⇒ 那条断言红 ⇒ 被抓到。
            # ⚠️ 只在**真的一个键都没读到**时补默认值 ⇒ 真 ci.yml 有预算块时
            #   行为零变化(否则 `test_real_ci_yml_is_green` 会误红)。
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r"^            out\[key\] = float\(val\)$",
            "            out[key] = float(val)\n"
            "    if not out:\n"
            "        return {\"entries\": 0, \"baseline_seconds\": 0.0, "
            "\"per_entry_seconds\": 0.0, \"safety_factor\": 8.0}",
            ["tests/test_ci_timeout_budget_guard.py"],
        ),

        # ── CI 预算块的**回填**与**过期检查** (2026-10-24, 批次 7-AE) ───────
        # ⭐ 背景（实测踩到的真缺陷）: 预算块的四个数字（条数/基线/每条/每片实测）
        #   以前靠一个**临时脚本**回填 ⇒ 仓库里没有可复现的入口 ⇒ 下一批只能手抄
        #   ⇒ 手抄就会漏 ⇒ 实测后果: `baseline_seconds` 长期停在 390（7-S 时代）
        #   而实测已到 477.2 ⇒ 退化成「偏低的下界」⇒ **没有任何东西会红**。
        # ⇒ 7-AE: 回填能力搬进仓库 (`ci_timeout_budget.py backfill`) + 加一条
        #   「基线不得低于最近一次实测」的判据 + 一份**已提交的实测记录**。
        # ⚠️ 下面三条各打**一个不同的性质**:
        #   ① 回填不再取实测基线 ⇒ 预算块的基线永远停在旧值;
        #   ② 过期检查被摘掉 ⇒ 「谎报」没人抓;
        #   ③ 上限写死 ⇒ 注册表一长大上限就不够 ⇒ job 被 kill ⇒ 一条失败断言都没有。
        (
            "CI 预算回填（基线不再取实测）",
            # ⭐ 回填把基线写成**实测**（三片实测基线之和）—— 这是 7-AE 修的那个缺陷。
            #   改成写死 1.0 ⇒ 写进去的基线与实测无关 ⇒ 预算块又会退化成「偏低的下界」。
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r'^([ \t]*)src = _set_budget\(src, "baseline_seconds", .*\)$',
            r'\1src = _set_budget(src, "baseline_seconds", "1.0")  # 变异: 基线不再取实测',
            ["tests/test_ci_timeout_budget_backfill_guard.py"],
        ),
        (
            "CI 预算守卫（基线过期检查被摘掉）",
            # ⭐ `check` 里「基线低于最近一次实测 ⇒ 报错」那条判据。
            #   摘掉它 ⇒ 手改小 / 没回填的基线就**没人抓** ⇒ 回到 7-AE 之前的状态。
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r"^([ \t]*)elif baseline \+ 0\.05 < baseline_floor:$",
            r"\1elif False:  # 变异: 基线过期检查被摘掉",
            ["tests/test_ci_timeout_budget_backfill_guard.py"],
        ),
        (
            "CI 预算回填（上限写死不再按需算）",
            # ⭐ 上限必须由**工具自己**算（need = max(模型, 实测)）再 +1。
            #   写死 ⇒ 注册表一长大它就不够 ⇒ job 被 kill ⇒ **一条失败断言都没有**
            #   ⇒ 看的人会误判成「某条变异没抓住」⇒ 门禁静默失效。
            # ⚠️ 2026-10-26: 计算已重构进 platform_timeout(need) ——
            #   `timeout = need + 1` 不复存在, 锚点迁到收敛函数的返回行。
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r"^([ \t]*)return min\(need \+ 1, PLATFORM_JOB_LIMIT_MINUTES\)$",
            r"\1return 60  # 变异: 上限写死，不再按需算",
            ["tests/test_ci_timeout_budget_backfill_guard.py"],
        ),
        (
            "CI 预算回填（出处不再记录）",
            # ⭐ 实测记录里的 `source`（这批数来自**哪些**成本制品）必须由**工具**写。
            #   写死 ⇒ 记录会一直指着**上一轮**的文件 ⇒ 一份叫「实测记录」的文件指着错的轮次
            #   ⇒ 比没有出处更糟：它看起来是可信的。
            #   ⚠️ 这是 7-AE **自己的产物**里实测到的（收尾时自己的记录就指错了轮次）。
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r'^([ \t]*)"source": _source_label\(timings_paths\),$',
            r'\1"source": "（变异：出处不再记录）",',
            ["tests/test_ci_timeout_budget_backfill_guard.py"],
        ),

        # ── 办公室两层全屏的专属变异 (2026-10-23, 批次 7-S 补登 / 7-AF 补最后两条) ──
        # ⭐ 这 19 条守的是 `frontend/tests/officeFullscreen.test.tsx` 里那 19 条
        #   **全屏守卫** —— 它们此前一条专属变异都没有, 属于「守卫存在,
        #   但从没人证明它真的会红」。
        #   (7-S 补登 16 条 + 7-AF 补最后 2 条 ⇒ **一条对一个用例**, 19↔19。)
        # ⚠ 全是**前端 vitest 条目** ⇒ 单条成本比后端 pytest 高一个量级
        #   (按 7-R 校准 ≈ 60 秒/条) ⇒ **必须**重算 @budget 与分片基线。
        # ⚠ 锚点纪律(同伴实测踩过): 多行锚点写 `\r?\n`; 替换串**中间**不能带
        #   `\1`(读回探针会把它删掉再找 ⇒ 失配 ⇒ 注册表直接 AssertionError);
        #   替换串**不能以 `#` 开头**(探针退化成空 ⇒ "替换确实写进去了"被跳过)。
        (
            "办公室全屏守卫（Esc 不再退出沉浸）",
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useOfficeFullscreen.ts",
            r"if \(!immersiveRef\.current\) return\r?\n        setImmersive\(false\)",
            "if (!immersiveRef.current) return",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（抽屉开着时也退沉浸）",
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useOfficeFullscreen.ts",
            r"^        if \(escapeBlockedRef\.current\) return\r?\n",
            "",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（卸载时不摘 body 沉浸类）",
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useOfficeFullscreen.ts",
            r"^    return \(\) => \{\r?\n      document\.body\.classList\.remove\(OFFICE_IMMERSIVE_BODY_CLASS\)\r?\n    \}",
            "    return undefined",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（进系统全屏但不进沉浸层）",
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useOfficeFullscreen.ts",
            r"^      setImmersive\(true\)$",
            "      void 0",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（原生全屏失败改成静默）",
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useOfficeFullscreen.ts",
            r"^      setNativeError\(e\?\.message.*系统全屏被拒绝.*\)$",
            "      void 0 // 变异: 静默失败",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（从系统全屏退出掉回普通层）",
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useOfficeFullscreen.ts",
            r"^    const onChange = \(\) => setNativeFullscreen\(!!document\.fullscreenElement\)$",
            "    const onChange = () => { setNativeFullscreen(!!document.fullscreenElement); if (!document.fullscreenElement) setImmersive(false) }",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（F 键在输入框里也切）",
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useOfficeFullscreen.ts",
            r"^        if \(isTypingTarget\(e\.target\)\) return\r?\n",
            "",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（F 键整体失效）",
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useOfficeFullscreen.ts",
            r"if \(e\.key === 'f' \|\| e\.key === 'F'\) \{[\s\S]*?setImmersive\(\(v\) => !v\)\r?\n      \}",
            "if (e.key === 'f' || e.key === 'F') { return\n      }",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（不再跟着浏览器同步全屏状态）",
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useOfficeFullscreen.ts",
            r"^    document\.addEventListener\('fullscreenchange', onChange\)$",
            "    void 0 // 变异: 不再监听浏览器退出全屏",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（沉浸态把降级横幅隐掉）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "VirtualOffice.tsx",
            r"^          \{degraded && \($",
            "          {degraded && !immersive && (",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（环境不支持也显示原生全屏按钮）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "VirtualOffice.tsx",
            r"\{nativeSupported && \(",
            "{true && (",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（根元素不挂沉浸类）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "VirtualOffice.tsx",
            r"className=\{immersive \? 'office-page office-page-immersive' : 'office-page'\}",
            'className="office-page"',
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（沉浸态下公告板被换掉）",
            # ⚠ 语义上**不完全等价**, 如实标注: 它模拟的是"沉浸态下公告板换掉了/挪走了"
            #   (改 data-testid ⇒ 沉浸态下 getByTestId('office-hud') 取不到),
            #   而不是字面上的"被条件渲染掉" —— 后者需要多锚点或替换串中间带 \1,
            #   读回探针必然失配 ⇒ 注册表写不了。
            #   ⇒ 守的性质(沉浸态下 HUD 仍可被识别)被**真的**破坏 ⇒ 登记成立。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "VirtualOffice.tsx",
            r'^      <div className="office-hud" data-testid="office-hud">$',
            '      <div className="office-hud" '
            "data-testid={immersive ? 'office-hud-immersive' : 'office-hud'}>",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（沉浸态不再隐标题）",
            BACKEND_ROOT.parent / "frontend" / "src" / "styles" / "office.css",
            r"^\.office-page-immersive \.office-header-titles,\r?\n\.office-page:fullscreen \.office-header-titles \{\r?\n  display: none;\r?\n\}",
            ".office-page-immersive .office-header-titles { }",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（沉浸与系统全屏分成两套布局规则）",
            BACKEND_ROOT.parent / "frontend" / "src" / "styles" / "office.css",
            r"^\.office-page-immersive,\r?\n\.office-page:fullscreen \{$",
            ".office-page-immersive {",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（沉浸态的类名从样式层消失）",
            BACKEND_ROOT.parent / "frontend" / "src" / "styles" / "office.css",
            r"^\.office-view-controls \{$",
            ".office-view-ctrls {",
            ["tests/officeFullscreen.test.tsx"],
        ),
        # ── 办公室全屏：用例级覆盖的**最后两条** (2026-10-24, 批次 7-AF) ──────
        # ⭐ 背景: 把 officeFullscreen.test.tsx 纳入「用例级覆盖矩阵」时,
        #   **实测**(7-AE 整轮快照)发现 19 条用例里:
        #   · 18 条**被某条变异打红过**;
        #   · 但有 **1 条完全没人碰**(「默认不在沉浸态, 且有一个明确的入口按钮」);
        #   · 另有 1 条(「再点一次 → 退出沉浸, 两个类都摘掉」)只被
        #     「卸载时不摘 body 沉浸类」**顺带**打红 ⇒ 它自己的性质没人证明。
        # ⇒ 下面两条各补一个缺口, 且**一条对一个用例**。
        (
            "办公室全屏守卫（默认就进沉浸态）",
            # ⭐ 「默认**不**在沉浸态」这条用例此前**没有任何一条变异冲着它来**
            #   ⇒ 它断言的性质(默认态 = 普通层 + 有入口按钮)其实没人证明。
            # ⚠️ 这条变异**必然连带**打红别的用例 —— 入口用例是所有
            #   「点按钮进沉浸」用例的前提 ⇒ **宽是诚实的**:
            #   它打红的是「默认态」这个**前提**本身。
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useOfficeFullscreen.ts",
            r"^  const \[immersive, setImmersive\] = useState\(false\)$",
            "  const [immersive, setImmersive] = useState(true)",
            ["tests/officeFullscreen.test.tsx"],
        ),
        (
            "办公室全屏守卫（沉浸只能进不能退）",
            # ⭐ 「再点一次 → 退出沉浸, 两个类都摘掉」此前只被别的变异**顺带**打红
            #   ⇒ 它自己的性质(退出路径存在)没人证明。
            # ⇒ 而这条变异是**外科级**的: 只打红那一条用例, 其余保持绿 ——
            #   改的只是「第二次点击不再退出」, 点一次进沉浸的用例都不受影响。
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useOfficeFullscreen.ts",
            r"^  const toggleImmersive = useCallback\(\(\) => setImmersive\(\(v\) => !v\), \[\]\)$",
            "  const toggleImmersive = useCallback(() => setImmersive(true), [])",
            ["tests/officeFullscreen.test.tsx"],
        ),
                # ── 批次 7-AG: 追踪轨道/追踪条目 的用例级覆盖(worker w1) ──────────────
        (
            "追踪轨道守卫（节点之间的连线数不对：把 i > 0 改成 i > 1 ⇒ 3 个节点只剩 1 条连线）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)\{i > 0 && \(",
            r"\1{i > 1 && (",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（已完成节点不再实心：把 rail-dot-done 改成 rail-dot ⇒ 做完的节点看起来像没走到）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+): status === 'done' \? 'var\(--rail-dot-done\)'",
            r"\1: status === 'done' ? 'var(--rail-dot)'",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（轨道上不写角色名了：把 role.name 换成 role.badge ⇒ 只剩一个「知」字）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)\{role\.name\}",
            r"\1{role.badge}",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（general 意图也显示意图标签：把「有文案才渲染」改成「总是渲染」）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)\{intentLabelText && \(",
            r"\1{true && (",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（完成态一挂载就展开：把展开态初值从 isStreaming 改成 true）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)const \[expanded, setExpanded\] = useState\(isStreaming\)",
            r"\1const [expanded, setExpanded] = useState(true)",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（流式态挂载不展开了：把展开态初值从 isStreaming 改成 false）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)const \[expanded, setExpanded\] = useState\(isStreaming\)",
            r"\1const [expanded, setExpanded] = useState(false)",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（点轨道不展开了：把 onClick 换成空函数 ⇒ 轨道变成假按钮）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)onClick=\{toggle\}",
            r"\1onClick={() => undefined}",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（收起后点不开也收不回：把展开态的取反改成恒为 true）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)setExpanded\(\(v\) => !v\)",
            r"\1setExpanded(true)",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（完成时反而被自动展开：把跃迁分支的 isStreaming 判断反了）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)if \(isStreaming\) \{$",
            r"\1if (!isStreaming) {",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（下一轮流式不再自动展开：把 setExpanded(true) 改成 setExpanded(当前值)）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)setExpanded\(true\)",
            r"\1setExpanded(expanded)",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（手动展开后立刻被收回：把展开态的取反改成恒为 false）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)setExpanded\(\(v\) => !v\)",
            r"\1setExpanded(false)",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（有来源也不画分隔细线：把「来源数 > 0」改成恒假 ⇒ 步骤与来源粘在一起）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)\{sources\.length > 0 && \(",
            r"\1{false && (",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（没来源也画分隔细线：把细线挪到展开区之外且无条件渲染 ⇒ 为不存在的东西留位置）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            '\\{sources\\.length > 0 && \\(\\r?\\n        <div className="rail-divider" role="separator" data-testid="rail-divider" />\\r?\\n      \\)\\}\\r?\\n        </div>\\r?\\n      \\)\\}',
            '        </div>\n      )}\n      {true && (\n        <div className="rail-divider" role="separator" data-testid="rail-divider" />\n      )}',
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（当前节点不再高亮：把 isCurrent 判断改成恒假）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)isCurrent: s\.step === currentStepKey,",
            r"\1isCurrent: false,",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（占位节点不再标记为 current：把 isCurrent 改成 false）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+): \[\{ key: '__pending__', status: 'running', isCurrent: true \}\]",
            r"\1: [{ key: '__pending__', status: 'running', isCurrent: false }]",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（流式期间也显示耗时：把「非流式才显示」的条件去掉）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)\{elapsedMs !== null && !isStreaming && \(",
            r"\1{elapsedMs !== null && (",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（耗时不再带 ~ 前缀：把估算值显示成精确测量）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)if \(ms < 1000\) return `~\$\{Math\.max\(1, Math\.round\(ms\)\)\}ms`",
            r"\1if (ms < 1000) return `${Math.max(1, Math.round(ms))}ms`",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（空轨道也渲染一个空壳：把「不渲染」改成渲染一个空 div）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)if \(steps\.length === 0 && !isStreaming\) return null",
            '\\1if (steps.length === 0 && !isStreaming) return <div data-testid="rail-empty" />',
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（空步骤时直接抛：占位分支去读 steps[0].key ⇒ 来回切换就炸）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+): \[\{ key: '__pending__', status: 'running', isCurrent: true \}\]",
            r"\1: [{ key: steps[0].key, status: 'running', isCurrent: true }]",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（失败节点不再显示失败态：把 rail-fail 改成 rail-dot-done）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)status === 'failed' \? 'var\(--rail-fail\)'",
            r"\1status === 'failed' ? 'var(--rail-dot-done)'",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（Space 键不再切换展开：把键盘处理只留 Enter）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)if \(e\.key === 'Enter' \|\| e\.key === ' '\) \{$",
            r"\1if (e.key === 'Enter') {",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪轨道守卫（轨道不再可键盘聚焦：把 tabIndex 从 0 改成 -1）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRail.tsx",
            r"^([ \t]+)tabIndex=\{0\}",
            r"\1tabIndex={-1}",
            ["tests/traceRail.test.tsx"],
        ),
        (
            "追踪条目守卫（done 事件搬不进 run_id：把后端字段名写成 data.runId ⇒ 存进 store 的是 undefined）",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "chatSseReducer.ts",
            r"^([ \t]+)return data\.run_id \? \{ runId: data\.run_id \} : null",
            r"\1return data.run_id ? { runId: data.runId } : null",
            ["tests/traceRunEntry.test.tsx"],
        ),
        (
            "追踪条目守卫（没有 run_id 也编一个：把「没有就不改」改成「没有就存空串」）",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "chatSseReducer.ts",
            r"^([ \t]+)return data\.run_id \? \{ runId: data\.run_id \} : null",
            r"\1return { runId: data.run_id ?? '' }",
            ["tests/traceRunEntry.test.tsx"],
        ),
        (
            "追踪条目守卫（下一轮不清上一轮的 run_id：把 TRANSIENT_RESET 里的 runId 归零改成空串）",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "chatSseReducer.ts",
            r"^([ \t]+)runId: null,$",
            r"\1runId: '',",
            ["tests/traceRunEntry.test.tsx"],
        ),
        (
            "追踪条目守卫（抽屉组件不在树上了：把 <TraceRunDrawer 改成 <TraceRunPanel）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChatWindow.tsx",
            r"^([ \t]+)<TraceRunDrawer$",
            r"\1<TraceRunPanel",
            ["tests/traceRunEntry.test.tsx"],
        ),
        (
            "追踪条目守卫（文件里不再有「查看 trace」这四个字：把注释与按钮文案里的它一起改掉 ⇒ 入口按钮没了）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChatWindow.tsx",
            "(?s)查看 trace.*?查看 trace",
            '查看链路」入口的数据源\n  const runId = useChatStore((s) => s.runId)\n\n  const handleCopy = async () => {\n    try {\n      await navigator.clipboard.writeText(msg.content)\n      setCopied(true)\n      message.success(\'已复制到剪贴板\')\n      setTimeout(() => setCopied(false), 1500)\n    } catch {\n      message.error(\'复制失败\')\n    }\n  }\n\n  const handleFeedback = async (rating: \'up\' | \'down\') => {\n    const next = feedback === rating ? null : rating\n    setFeedback(next)\n    if (next) {\n      try {\n        await submitFeedback(msg.id, rating)\n      } catch {\n        // 反馈失败不阻塞 UI (后端当前仅记日志)\n      }\n    }\n  }\n\n  const btnStyle = { color: \'var(--text-tertiary)\', fontSize: 12 } as React.CSSProperties\n\n  return (\n    <div\n      style={{\n        display: \'flex\',\n        alignItems: \'center\',\n        gap: 4,\n        marginTop: 12,\n        paddingTop: 10,\n        borderTop: \'1px solid var(--border-subtle)\',\n      }}\n    >\n      <Tooltip title="复制">\n        <Button\n          type="text"\n          size="small"\n          icon={copied ? <CheckOutlined style={{ color: \'var(--success)\' }} /> : <CopyOutlined />}\n          onClick={handleCopy}\n          style={btnStyle}\n        >\n          复制\n        </Button>\n      </Tooltip>\n\n      {isLast && (\n        <Tooltip title="重新生成">\n          <Button\n            type="text"\n            size="small"\n            icon={<RedoOutlined />}\n            onClick={onRegenerate}\n            style={btnStyle}\n          >\n            重新生成\n          </Button>\n        </Tooltip>\n      )}\n\n      <Tooltip title="有帮助">\n        <Button\n          type="text"\n          size="small"\n          icon={feedback === \'up\' ? <LikeFilled style={{ color: \'var(--brand)\' }} /> : <LikeOutlined />}\n          onClick={() => handleFeedback(\'up\')}\n          style={{\n            ...btnStyle,\n            color: feedback === \'up\' ? \'var(--brand)\' : \'var(--text-tertiary)\',\n          }}\n        >\n          有用\n        </Button>\n      </Tooltip>\n\n      <Tooltip title="需改进">\n        <Button\n          type="text"\n          size="small"\n          icon={feedback === \'down\' ? <DislikeFilled style={{ color: \'var(--danger)\' }} /> : <DislikeOutlined />}\n          onClick={() => handleFeedback(\'down\')}\n          style={{\n            ...btnStyle,\n            color: feedback === \'down\' ? \'var(--danger)\' : \'var(--text-tertiary)\',\n          }}\n        >\n          无用\n        </Button>\n      </Tooltip>\n\n      {/* ⭐ 「查看本次 trace」入口 (2026-10-22, B-6)。\n          只在**最后一条**且本轮有 run_id 时出现 ——\n          run_id 来自后端 done 事件, 没有它就查不到 span, 与其给个点不动的\n          按钮, 不如不给。排障时能看到"这一轮到底跑了哪些节点、各花多久"。*/}\n      {isLast && runId ? (\n        <Tooltip title="查看本次运行 trace（节点 / LLM / 工具耗时）">\n          <Button\n            type="text"\n            size="small"\n            icon={<ProfileOutlined />}\n            onClick={onOpenTrace}\n            style={btnStyle}\n          >\n            查看链路',
            ["tests/traceRunEntry.test.tsx"],
        ),
        (
            "追踪条目守卫（抽屉不再拿 store 的 runId：把 runId={runId || ''} 改成 ?? 写法）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChatWindow.tsx",
            r"^([ \t]+)runId=\{runId \|\| ''\}$",
            r"\1runId={runId ?? ''}",
            ["tests/traceRunEntry.test.tsx"],
        ),
        (
            "追踪条目守卫（api 层没有 getTraceRun 了：把函数名改成 fetchTraceRun）",
            BACKEND_ROOT.parent / "frontend" / "src" / "api" / "traces.ts",
            r"^export async function getTraceRun\(runId: string\): Promise<TraceRunDetail> \{$",
            "export async function fetchTraceRun(runId: string): Promise<TraceRunDetail> {",
            ["tests/traceRunEntry.test.tsx"],
        ),
        (
            "追踪条目守卫（没数据显示 0% 而不是 —：把 null 的兜底删掉）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "CitationQualityPanel.tsx",
            r"^([ \t]+)if \(rate === null \|\| rate === undefined\) return '—'",
            r"\1if (rate === undefined) return '—'",
            ["tests/traceRunEntry.test.tsx"],
        ),
        (
            "追踪条目守卫（比率的小数位被抹掉：toFixed(1) 改成 toFixed(0)）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "CitationQualityPanel.tsx",
            r"^([ \t]+)return `\$\{\(v \* 100\)\.toFixed\(1\)\}%`",
            r"\1return `${(v * 100).toFixed(0)}%`",
            ["tests/traceRunEntry.test.tsx"],
        ),
        (
            "追踪条目守卫（NaN 被显示成 NaN%：把非有限值的兜底删掉）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "CitationQualityPanel.tsx",
            r"^([ \t]+)if \(!Number\.isFinite\(v\)\) return '—'",
            r"\1if (!Number.isFinite(v)) return 'NaN%'",
            ["tests/traceRunEntry.test.tsx"],
        ),
        (
            "追踪条目守卫（没数据也涂成「正常」：把 null 的兜底色从次级文字改成成功色）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "CitationQualityPanel.tsx",
            r"^([ \t]+)if \(rate === null \|\| rate === undefined\) return 'var\(--text-tertiary\)'",
            r"\1if (rate === null || rate === undefined) return 'var(--success)'",
            ["tests/traceRunEntry.test.tsx"],
        ),

        # ── 批次 7-AG: 员工动态条/员工头像 的用例级覆盖(worker w2) ──────────────
        # ── 批次 7-AG: 「员工动态条」与「员工头像」两份守卫的**用例级**专属变异 ──
        # ⭐ 背景: 7-U 起覆盖矩阵只做到**用例级**, 但这两份文件此前**一条都没登记**
        #   ⇒ employeeActivityBar 的 14 条 + employeeAvatar 的 13 条 = 27 条用例
        #   断言的性质**全部没人证明**（文件级"已覆盖"完全掩盖了这件事）。
        # ⇒ 下面 27 条**一条对一个用例**, 逐条实测打红它对准的那一条。
        # ⚠️ 纪律: 锚点**恰好命中 1 次**（--check-anchors 会拦）; 替换串里
        #   **不许有 `#`**（探针按 `#` 切注释, 切错就判成"没真正执行"）;
        #   `\1` 只放**开头**（它是缩进占位符, 不是正则反向引用）。
        (
            "员工动态条守卫（空态也占一条空条）",
            # ⭐ "什么都没有时不渲染任何东西" —— 空态**不留占位**是这条的性质。
            # 变异: 空态改成渲染一个占位 div ⇒ 空条永远占着一行垂直空间。
            # ⚠️ **必然连带**打红「resetTransient 之后回到空态」—— 那条用例断言的
            #   是**同一个**空态渲染(清空之后仍应不占位), 它是本条的前提 ⇒ **宽是诚实的**。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            r"^([ \t]+)if \(!employee && actions\.length === 0 && !currentTool && !approval\) return null$",
            r'\1if (!employee && actions.length === 0 && !currentTool && !approval) return <div data-testid="employee-activity-empty" />',
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（resetTransient 不再清掉受理人）",
            # ⭐ 切会话/重发时必须把上一轮的**受理人**一起清掉, 否则第二轮顶着
            #   上一轮的员工头像与"等审批"横幅 —— 而那一轮早就结束了。
            # 变异: resetTransient 保留 activeEmployee ⇒ 清完仍有受理人 ⇒ 不再是空态。
            # ⚠️ 锚点带前瞻: 文件里 `set({ ...TRANSIENT_RESET })` 有**两处**
            #   (resetTransient / sendMessage), 前瞻把范围锁死在 resetTransient 这一处。
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "chat.ts",
            r"^([ \t]+)set\(\{ \.\.\.TRANSIENT_RESET \}\)(?=\r?\n  \},$)",
            r"\1set({ ...TRANSIENT_RESET, activeEmployee: get().activeEmployee })",
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（岗位不显示了）",
            # ⭐ 受理人那一行有**两处**文字: 姓名 + 岗位。少了岗位, 看的人只知道
            #   "有个叫财务专员的人"(名字里带岗位是巧合), 不知道他管什么。
            # ⚠️ 这条用例断言了**姓名与岗位两处**; 岗位那一处是**它独有**的
            #   (完整链路那条只断言姓名) ⇒ 打在这里不会连带打红完整链路那条。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            r"^([ \t]+)\{employee\.title && \($",
            r"\1{false && (",
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（受理人的忙闲状态不往下传）",
            # ⭐ 后端 employee 事件带 status, 组件不接就等于白传 ⇒ 头像上的
            #   忙碌状态点永远不亮 ⇒ "他在干活"这个最该先知道的事看不见。
            # 变异: status 不再往下传给头像 ⇒ status-dot-live 消失。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            r"^([ \t]+)status=\{employee\.status\}$",
            r"\1status={undefined}",
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（aria-live 不再是 polite）",
            # ⭐ "正在调用"是**瞬时**信息 ⇒ 必须 polite(不打断屏读器当前朗读)。
            #   改成 assertive ⇒ 每次工具调用都在打断用户 ⇒ 可访问性倒退。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            r'^([ \t]+)aria-live="polite"$',
            r'\1aria-live="assertive"',
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（action 不再清掉「正在调用」）",
            # ⭐ action 事件把 currentTool 清掉 ⇒ "正在调用"与动作流水**不同时显示**
            #   (两个指示器说的是同一件事, 同时出现会让人以为卡住了)。
            # 变异: action 不再清 currentTool ⇒ 旧工具名一直挂着。
            # ⚠️ 实测**只**打红这一条(2026-10-24 实跑): 完整链路那条在 action
            #   之后又喂了一个 approval_required 事件, 而**审批事件也会清掉**
            #   currentTool ⇒ 那条用例的 `queryByText('query_reimbursement_policy')`
            #   仍然成立 ⇒ 不构成连带。
            # ⚠️ 锚点带前瞻: `currentTool: null,` 在本文件有**两处**(action /
            #   approval_required), 前瞻把它锁死在 action 那一处。
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "chatSseReducer.ts",
            r"^([ \t]+)currentTool: null,(?=\r?\n[ \t]+actions: \[\.\.\.\(state\.actions)",
            r"\1currentTool: state.currentTool,",
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（风险档退回裸英文枚举）",
            # ⭐ 风险档是给**用户**看的语义, 必须说"只读/外部副作用",
            #   不是把后端的 READ/EXTERNAL 枚举直接甩到界面上。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            r"^([ \t]+)\{RISK_LABELS\[a\.riskLevel\]\?\.text \?\? a\.riskLevel\}$",
            r"\1{a.riskLevel}",
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（args_preview 不再渲染）",
            # ⭐ "他到底动了什么"必须看得见 ⇒ args_preview 是流水里唯一的证据。
            # 变异: 第三段改渲染工具名 ⇒ 用户看不到动作参数了。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            r"^([ \t]+)\{a\.argsPreview\}$",
            r"\1{a.toolName}",
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（动作流水被截断到前 2 条）",
            # ⭐ 动作流水要**按发生顺序都列出来** —— 漏掉第 3 条, 用户就以为
            #   员工只干了那两件事。
            # ⚠️ 为什么截到 **2** 而不是 1: 只剩 1 条会把"两条动作的那条用例"
            #   (按风险档显示中文标签) 一起打红 —— 那是**另一个**性质 ⇒ 截到 2
            #   只伤"都列出来"这一条。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            r"^([ \t]+)\{actions\.map\(\(a, i\) => \($",
            r"\1{actions.slice(0, 2).map((a, i) => (",
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（横幅不再写「等审批」）",
            # ⭐ 横幅上必须**明说**在等审批 —— 只画一个琥珀圈, 用户不知道在等什么。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            # ⭐ 2026-10-29 批次 8-E: T18 把**内联样式搬进 CSS 原子类** ⇒
            #   `style={{ color: 'var(--warning)', flexShrink: 0 }}` 变成
            #   `className="chat-activity-pending-label"`。
            #   守卫断言的是**渲染后的文字**（screen.getByText('等审批')）⇒ 变异照样打红。
            r'^([ \t]+)<span className="chat-activity-pending-label">等审批</span>$',
            r'\1<span className="chat-activity-pending-label">待审批</span>',
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（审批横幅不再用 role=alert）",
            # ⭐ 这是全站唯一会"卡住不动"的时刻 ⇒ 必须 role="alert"(立即播报),
            #   否则屏读器用户根本不知道流程停了。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            r'^([ \t]+)role="alert"$',
            r'\1role="status"',
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（审批横幅的辉光类名被改了）",
            # ⭐ 全站仅 4 个位置允许辉光, 这是其中之一(status-ring-pending) ⇒
            #   类名错 ⇒ 这枚琥珀辉光消失 ⇒ "卡着等人批"在画面上看不出来。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            r'^([ \t]+)className="status-ring-pending"$',
            r'\1className="status-ring-idle"',
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（横幅不再说「批完会自动继续」）",
            # ⭐ 规格要求用户能据此**行动**: 知道要去批, 以及批完会自动继续。
            # 变异: 文案只说"在等", 不说下一步 ⇒ 用户不知道该不该等。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            r"^([ \t]+)任务已挂起, 需管理员批准后自动继续$",
            r"\1任务已挂起, 等待管理员处理",
            ["tests/employeeActivityBar.test.tsx"],
        ),
        (
            "员工动态条守卫（等审批时受理人不见了）",
            # ⭐ 完整链路那条断言的是"员工受理 → 查口径 → 动作 → 等审批"
            #   **依次可见**; 而它的每一处断言都与别的用例共享 ⇒ 唯一能让它
            #   **单独**变红的, 是"受理人那一行在等审批时仍然在"。
            # 变异: 等审批时把受理人整行藏掉 ⇒ 链路的第一环消失。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeActivityBar.tsx",
            r"^([ \t]+)\{employee && \($",
            r"\1{employee && !approval && (",
            ["tests/employeeActivityBar.test.tsx"],
        ),
        # ── 员工头像 ────────────────────────────────────────────────────────
        (
            "员工头像守卫（注册表查不到人 ⇒ 手绘头像全失踪）",
            # ⭐ 5 个已注册员工必须有手绘头像 ⇒ 否则名册卡阵里 5 个人全是兜底格子。
            # 变异: 查表时把 id 转成大写 ⇒ 注册表键全是小写 ⇒ **一个都查不到**。
            # ⚠️ 实测只打红这一条: 其余用例里的 id(it_support/hr_assistant/…)
            #   同样查不到 ⇒ 全部改走 identicon ⇒ 而它们的断言(几何/无障碍/状态灯)
            #   与"走哪条路"无关 ⇒ 保持绿。
            BACKEND_ROOT.parent / "frontend" / "src" / "assets" / "employees" / "index.tsx",
            r"^([ \t]+)return Object\.prototype\.hasOwnProperty\.call\(EMPLOYEE_AVATARS, employeeId\)$",
            r"\1return Object.prototype.hasOwnProperty.call(EMPLOYEE_AVATARS, employeeId.toUpperCase())",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（多段 id 被当成已注册 ⇒ 兜底失效）",
            # ⭐ 员工注册表是**运行时发现**的 ⇒ 新 employee_id 不可能预先画好头像
            #   ⇒ 兜底是唯一出路。变异: 把"分段数多"的 id 一律当成已注册
            #   ⇒ not_a_real_employee 这类多段 id 不再走兜底 ⇒ 兜底形同虚设。
            # ⚠️ 实测只打红这一条: 文件里其余用到的 id 分段数都 ≤ 3
            #   (it_support=2 / unknown_person=2 / brand_new_hire=3 / alice=1)
            #   ⇒ 判定不变 ⇒ 那些用例保持绿。
            BACKEND_ROOT.parent / "frontend" / "src" / "assets" / "employees" / "index.tsx",
            r"^([ \t]+)return Object\.prototype\.hasOwnProperty\.call\(EMPLOYEE_AVATARS, employeeId\)\r?\n\}$",
            "\\1return Object.prototype.hasOwnProperty.call(EMPLOYEE_AVATARS, employeeId) || employeeId.split('_').length > 3\n}",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（注册表里多画了一个员工）",
            # ⭐ 多画一个员工 = 多一份要维护的资产, 而且名册里会多出一个**没人认识**的人。
            # 变异: 注册表里多一个键 ⇒ "注册表里没有多余的键"这条性质被破坏。
            BACKEND_ROOT.parent / "frontend" / "src" / "assets" / "employees" / "index.tsx",
            r"^([ \t]+)ops: \($",
            r"\1legacy_ops: (<>{TILE}</>), ops: (",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（手绘头像的无障碍名丢了）",
            # ⭐ 头像必须有可读的名字(屏读器报"IT 服务台", 不是"it_support")。
            # 变异: 回落成裸 employee_id ⇒ 无障碍名变成一串 id。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar.tsx",
            r"^([ \t]{10})aria-label=\{title \?\? employeeId\}$",
            r"\1aria-label={employeeId}",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（手绘头像的尺寸不跟着 size 走）",
            # ⭐ 尺寸是**唯一**的布局输入(名册 48 / 侧栏 22 / 工作台 64)。
            # 变异: 宽度 +2 ⇒ 每档都大两像素, 而"尺寸生效"这条性质失效。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar.tsx",
            r"^([ \t]{10})width=\{size\}$",
            r"\1width={size + 2}",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（忙碌状态灯的类名被改了）",
            # ⭐ 辉光是**状态编码**: 忙碌有 status-ring-live, 空闲不得有。
            # 变异: 类名被改 ⇒ 忙碌时那枚辉光点消失 ⇒ "他在忙"看不出来。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar.tsx",
            r"^([ \t]{10})className=\{`fe-avatar-status fe-size fe-bg\$\{status === 'busy' \? ' status-ring-live status-dot-live' : ''\}`\}$",
            r"\1className={`fe-avatar-status fe-size fe-bg${status === 'busy' ? ' status-ring-busy' : ''}`}",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（缺省状态也渲染状态灯）",
            # ⭐ 不传 status 时**不许猜**(不渲染任何状态灯) —— 猜出来的灯是在骗人。
            # 变异: 渲染条件从"有 status"改成"不是 idle" ⇒ 缺省状态也画出一个
            #   没有类名的状态灯 ⇒ "完全不渲染"这条性质被破坏。
            # ⚠️ 顺带把 idle 的灰点也去掉了 —— 那条用例只断言"idle 没有辉光"
            #   (它本来就没有) ⇒ 它**不会**变红。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar.tsx",
            r"^([ \t]+)\{status && \($",
            r"\1{status !== 'idle' && (",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（identicon 改回 Math.random ⇒ 同一个人两张脸）",
            # ⭐⭐ 这是**真实发生过的**缺陷: 早期 identicon 用 Math.random(), 于是
            #   同一个员工在侧栏和名册卡里长成两个人 ⇒ 用户以为是两个员工。
            # 变异: 把确定性哈希换回随机数 ⇒ "同一个 id 两次渲染完全一致"失效。
            # ⚠️ 随机源 ⇒ 这条变异有 ~2^-15 的概率"两次恰好相同"(≈0.003%) ⇒
            #   极端罕见, 实测已复现为红。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar.tsx",
            r"^([ \t]+)let h = 0x811c9dc5$",
            r"\1let h = Math.floor(Math.random() * 0xffffffff) >>> 0",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（哈希只看 id 长度 ⇒ 同长度的人长得一样）",
            # ⭐ 不同 id 必须产出不同图形, 否则所有新员工长得一样(用户认不出谁是谁)。
            # 变异: 哈希只看**长度** ⇒ 同长度的 id(alice/carol)产出同一张图。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar.tsx",
            r"^([ \t]+)h \^= input\.charCodeAt\(i\)$",
            r"\1h ^= input.length",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（兜底头像的无障碍名丢了）",
            # ⭐ 无障碍**不因走兜底而降级**: 兜底头像同样要有可读的名字。
            # 变异: 回落成裸 employeeId ⇒ 屏读器只念一串 id。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar.tsx",
            r"^([ \t]{6})aria-label=\{title \?\? employeeId\}$",
            r"\1aria-label={employeeId}",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（兜底格子数超上限）",
            # ⭐ 兜底必须是 5×5 网格(≤25 格 + 1 底板), 而不是"外框 + 一堆记号"。
            # 变异: 每行的格子被追加了一份 ⇒ 落到 50 格 ⇒ "5×5 网格"这条性质失效。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar.tsx",
            r"^([ \t]+)cells\.push\(\.\.\.full\.slice\(0, GRID\)\)$",
            r"\1cells.push(...full, ...full)",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（兜底底板的圆角与手绘不一致）",
            # ⭐ 兜底头像与手绘头像必须**像一家人**: 同 viewBox / 同圆角 / 同填充 /
            #   同描边 —— 否则新员工在名册卡阵里是个"大号马赛克方块"。
            # 变异: 兜底底板圆角 11 → 4 ⇒ 与手绘底板**逐项不一致**。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar.tsx",
            r"^  const TILE = \{ x: 1\.5, y: 1\.5, w: 45, h: 45, rx: 11 \}$",
            "  const TILE = { x: 1.5, y: 1.5, w: 45, h: 45, rx: 4 }",
            ["tests/employeeAvatar.test.tsx"],
        ),
        (
            "员工头像守卫（兜底图案铺满整块底板）",
            # ⭐ 图案要**居中留白** —— 铺满底板 = 看起来像图片加载坏了, 而不是像个人。
            # 变异: 图案区放大到 48(整块) ⇒ 左右都溢出底板 ⇒ "留白"这条性质失效。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeAvatar.tsx",
            r"^  const AREA = 26$",
            "  const AREA = 48",
            ["tests/employeeAvatar.test.tsx"],
        ),

        # ── 批次 7-AG: 文档预览/成本面板 的用例级覆盖(worker w3) ──────────────
        (
            "文档预览守卫（错误消息被截断，看不到补救办法）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPreview.tsx",
            r"^([ \t]+)<Text type=\"danger\">\{state\.message\}</Text>$",
            r'\1<Text type="danger">{state.message.slice(0, 20)}</Text>',
            ["tests/documentPreview.test.tsx"],
        ),
        (
            "文档预览守卫（错误提示被加了笼统前缀，后端原因不再原样呈现）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPreview.tsx",
            r"^([ \t]+)setState\(\{ kind: 'error', message: e\?\.message \|\| '预览加载失败' \}\)$",
            r"\1setState({ kind: 'error', message: '加载失败: ' + (e?.message || '') })",
            ["tests/documentPreview.test.tsx"],
        ),
        (
            "文档预览守卫（markdown 不再渲染成标题元素）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPreview.tsx",
            r"^([ \t]+)<XMarkdown>\{state\.text\}</XMarkdown>$",
            r"\1<div>{state.text}</div>",
            ["tests/documentPreview.test.tsx"],
        ),
        (
            "文档预览守卫（text 类型不再用 <pre> 展示原文）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPreview.tsx",
            r'^([ \t]+)<pre className="doc-preview-pre">\{state\.text\}</pre>$',
            r'\1<div className="doc-preview-pre">{state.text}</div>',
            ["tests/documentPreview.test.tsx"],
        ),
        (
            "文档预览守卫（PDF 直接指向接口 URL，不再走 blob）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPreview.tsx",
            r'^([ \t]+)<iframe title=\{doc\.name\} src=\{state\.blobUrl\} className="doc-preview-frame" />$',
            r'\1<iframe title={doc.name} src={`/api/documents/${doc.id}/file`} className="doc-preview-frame" />',
            ["tests/documentPreview.test.tsx"],
        ),
        (
            "文档预览守卫（关闭时不释放 blob URL）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPreview.tsx",
            r"^([ \t]+)if \(objectUrl\) URL\.revokeObjectURL\(objectUrl\)$",
            r"\1if (objectUrl) void objectUrl  // 变异: 关闭时不释放 blob URL",
            ["tests/documentPreview.test.tsx"],
        ),
        (
            "文档预览守卫（换文档时不再重新加载，旧 blob 也不释放）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPreview.tsx",
            r"^([ \t]+)\}, \[doc\?\.id, doc\?\.type\]\)$",
            r"\1}, [doc?.type])",
            ["tests/documentPreview.test.tsx"],
        ),
        (
            "文档预览守卫（docx iframe 去掉 sandbox 兜底）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPreview.tsx",
            r'^([ \t]+)<iframe title=\{doc\.name\} src=\{state\.blobUrl\} sandbox="" className="doc-preview-frame" />$',
            r'\1<iframe title={doc.name} src={state.blobUrl} className="doc-preview-frame" />',
            ["tests/documentPreview.test.tsx"],
        ),
        (
            "文档预览守卫（doc 为 null 时弹窗仍然打开）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPreview.tsx",
            r"^([ \t]+)if \(!doc\) return null$",
            r"\1if (!doc) return (<Modal open title='文档预览' />)",
            ["tests/documentPreview.test.tsx"],
        ),
        (
            "成本面板守卫（没配单价时非零金额照常显示成金额）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "LlmCostPanel.tsx",
            r"^([ \t]+)if \(!priced\) return '未配置单价'$",
            r"\1if (!priced) return value === 0 ? '未配置单价' : '¥' + value.toFixed(2)",
            ["tests/llmCostPanel.test.tsx"],
        ),
        (
            "成本面板守卫（小额成本的精度被砍成两位小数）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "LlmCostPanel.tsx",
            r"^([ \t]+)if \(v < 1\) return `\$\{symbol\}\$\{v\.toFixed\(4\)\}`$",
            r"\1if (v < 1) return `${symbol}${v.toFixed(2)}`",
            ["tests/llmCostPanel.test.tsx"],
        ),
        (
            "成本面板守卫（token 缩写的千位精度被砍掉）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "LlmCostPanel.tsx",
            r"^([ \t]+)if \(v >= 1_000\) return `\$\{\(v / 1_000\)\.toFixed\(1\)\}k`$",
            r"\1if (v >= 1_000) return `${(v / 1_000).toFixed(0)}k`",
            ["tests/llmCostPanel.test.tsx"],
        ),
        (
            "成本面板守卫（耗时的秒级切换阈值被抬高）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "LlmCostPanel.tsx",
            r"^([ \t]+)if \(v >= 1000\) return `\$\{\(v / 1000\)\.toFixed\(1\)\}s`$",
            r"\1if (v >= 10000) return `${(v / 1000).toFixed(1)}s`",
            ["tests/llmCostPanel.test.tsx"],
        ),
        (
            "成本面板守卫（账目表只渲染第一行，其余节点被吞掉）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "LlmCostPanel.tsx",
            r"^([ \t]+)dataSource=\{breakdown\.rows\}$",
            r"\1dataSource={breakdown.rows.slice(0, 1)}",
            ["tests/llmCostPanel.test.tsx"],
        ),
        (
            "成本面板守卫（全部精确时也挂「含估算」角标）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "LlmCostPanel.tsx",
            r"^([ \t]+)const hasEstimate = summary\.llm_calls_estimated > 0$",
            r"\1const hasEstimate = true",
            ["tests/llmCostPanel.test.tsx"],
        ),
        (
            "成本面板守卫（「未配置模型单价」的提示文案被改写）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "LlmCostPanel.tsx",
            r"^([ \t]+)未配置模型单价 \(LLM_INPUT_PRICE_PER_MILLION",
            r"\1未设置模型单价 (LLM_INPUT_PRICE_PER_MILLION",
            ["tests/llmCostPanel.test.tsx"],
        ),
        (
            "成本面板守卫（接口失败时不显示「不可用」空态）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "LlmCostPanel.tsx",
            r"^([ \t]+)if \(failed && !summary\) \{$",
            r"\1if (failed && summary) {",
            ["tests/llmCostPanel.test.tsx"],
        ),
        (
            "成本面板守卫（空态判据引入了第二个真相源，没记录时不显示空态）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "LlmCostPanel.tsx",
            # ⚠️ 2026-10-31 批次 8-T: 锚点**跟着产品改动同步更新** ——
            #   8-T 给这个三元表达式加了一个降级分支, 于是空态那一段从
            #   `{breakdown.rows.length === 0 ? (` 变成了
            #   `) : breakdown.rows.length === 0 ? (` ⇒ 原锚点命中 0 次。
            #   ⭐ 语义不变: 仍然是"空态判据引入了第二个真相源"。
            #   ⚠️ 捕获组**必须保留**: 替换串里的 \1 靠它回填(只手工回填 \1)。
            r"^([ \t]+\) : breakdown\.rows\.length === 0)( \? \()$",
            r"\1 && summary.llm_calls > 0 ? (",
            ["tests/llmCostPanel.test.tsx"],
        ),

        # ── 批次 7-AG: 思考交接 的用例级覆盖(worker w4) ──────────────
        (
            "思考交接守卫（派单条的起点不再是「意图识别」）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ThinkingProcess.tsx",
            # ⭐ 2026-10-29 批次 8-E: T18 把内联样式搬进 CSS 原子类 ⇒ 锚点跟着搬家。
            # ⚠️⚠️ 顺带修掉一个**假绿**隐患: 旧替换串在 JSX **属性表**里带了
            #   `// 变异: ...` ⇒ JSX 里 `//` 不是注释(要写 {/* */}) ⇒ esbuild 转译
            #   会失败 ⇒ 那条变异一旦真生效, 坏掉的是**构建**而不是"派单条起点"这个性质
            #   ⇒ 守卫"红了"但红的原因不对(环境红 ≠ 判据红)。
            #   ⇒ 替换串里不许出现 JSX 注释; 变异说明写在这里, 不写进源码。
            #   (锚点用 [ \t]+ 而不是 \s+: 后者能跨行, 捕获到的"缩进"会带上换行)
            r'^([ \t]+)from=\{<span className="chat-thinking-step-caption">意图识别</span>\}\r?$',
            r'\1from={<span className="chat-thinking-step-caption">派单</span>}',
            ["tests/thinkingHandoff.test.tsx"],
        ),
        (
            "思考交接守卫（忙碌态不再显示「正在处理 · 工作中」）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ThinkingProcess.tsx",
            r"^(\s+)\{d\.status === 'busy' \? '正在处理 · 工作中' : '受理处理中'\}\r?$",
            r"\1{d.status === 'busy' ? '处理中' : '受理处理中'}  // 变异: 忙碌态的文案不再说「正在处理 · 工作中」",
            ["tests/thinkingHandoff.test.tsx"],
        ),
        (
            "思考交接守卫（转交时把 A ─▶ B 误判成 A ─▶ A）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ThinkingProcess.tsx",
            r"^(\s+)if \(rejected \|\| !prev \|\| prev\.employee_id === d\.employee_id\) \{\r?$",
            r"\1if (rejected || !prev || prev.employee_id !== d.employee_id) {  // 变异: A ─▶ B 被误判成 A ─▶ A",
            ["tests/thinkingHandoff.test.tsx"],
        ),
        (
            "思考交接守卫（被拒转交的原因被吞掉）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ThinkingProcess.tsx",
            r"^(\s+)const rejected = d\.handoff_rejected_reason \? String\(d\.handoff_rejected_reason\) : ''\r?$",
            r"\1const rejected = ''  // 变异: 被拒转交的原因被吞掉（不再显示为何没转成）",
            ["tests/thinkingHandoff.test.tsx"],
        ),
        (
            "思考交接守卫（a2a 角色徽标兜底查不到节点名 ⇒ 徽标消失）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ThinkingProcess.tsx",
            r"^(\s+)business_agent: '业',\r?$",
            r"\1biz_agent: '业',  // 变异: a2a 角色徽标的兜底键被改名 ⇒ 徽标查不到就消失",
            ["tests/thinkingHandoff.test.tsx"],
        ),

        # ── 批次 7-AG: 员工状态标签/任务执行动作 的用例级覆盖(worker w5) ──────────────
        (
            "员工状态标签守卫（status 缺失也渲染占位徽标: 不猜的纪律没了）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeStatusChip.tsx",
            r"^([ \t]+)if \(!status\) return null$",
            r'\1if (!status) return <span data-testid="employee-status-chip" />  // 变异: status 缺失也渲染占位徽标(不猜的纪律没了)',
            ["tests/employeeStatusChip.test.tsx"],
        ),
        (
            "员工状态标签守卫（busy 的呼吸点被摘掉: 辉光不再是状态编码）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeStatusChip.tsx",
            r"^([ \t]+)className=\{`fe-status-dot fe-size fe-bg\$\{isBusy \? ' status-dot-live' : ''\}`\}$",
            r"\1className={`fe-status-dot fe-size fe-bg${isBusy ? ' status-dot' : ''}`}  // 变异: busy 的呼吸点被摘掉(辉光不再是状态编码)",
            ["tests/employeeStatusChip.test.tsx"],
        ),
        (
            "员工状态标签守卫（空闲快照被当成在忙: 徽标显示「工作中」）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeStatusChip.tsx",
            r"^([ \t]+)const isBusy = working \?\? status === 'busy'$",
            r'\1const isBusy = working ?? (status === "busy" || status === "idle")  // 变异: 空闲快照被当成在忙',
            ["tests/employeeStatusChip.test.tsx"],
        ),
        (
            "员工状态标签守卫（working=false 不再覆盖 busy 快照: 覆盖优先级反了）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeStatusChip.tsx",
            r"^([ \t]+)const isBusy = working \?\? status === 'busy'$",
            r'\1const isBusy = working || status === "busy"  // 变异: working=false 不再覆盖 busy 快照(覆盖优先级反了)',
            ["tests/employeeStatusChip.test.tsx"],
        ),
        (
            "员工状态标签守卫（working=true 被当成不在忙: 反向覆盖失效）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeStatusChip.tsx",
            r"^([ \t]+)const isBusy = working \?\? status === 'busy'$",
            r'\1const isBusy = working !== true && (working ?? status === "busy")  // 变异: working=true 被当成不在忙(反向覆盖失效)',
            ["tests/employeeStatusChip.test.tsx"],
        ),
        (
            # ⭐⭐ 8-O: 锚点从 `TASK_MANAGE_ROLES` 迁到**权限码**判据 ——
            #   前端的能力判断已从角色名换成权限码(与后端同一口径),
            #   旧锚点会命中 0 次(= 静默跳过, 变异根本没发生)。
            #   ⭐ 这条正是 --check-anchors 存在的意义: 锚点漂移是**静默**失效,
            #   症状("一切正常")与"变异写错了"完全一样。
            "任务执行动作守卫（执行权被摘掉: PENDING 任务上没了「运行」入口）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)const canRunTask = !!userPermissions\?\.includes\('action:execute'\)$",
            r"\1const canRunTask = !!userPermissions?.includes('action:approve')  // 变异: 执行权被摘掉(用错了码)",
            ["tests/taskRunAction.test.tsx"],
        ),
        (
            "任务执行动作守卫（「运行」按钮只画不跑: 不再驱动后端执行）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)void handleRun\(t\)$",
            r'\1void Promise.resolve()  // 变异: 按钮只画不跑(不驱动后端执行)',
            ["tests/taskRunAction.test.tsx"],
        ),
        (
            "任务执行动作守卫（终态被算成可运行: DONE 任务上冒出「运行」按钮）",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^export const RUNNABLE_STATUSES: TaskStatus\[\] = \['PENDING', 'EXECUTING'\]$",
            r'export const RUNNABLE_STATUSES: TaskStatus[] = ["PENDING", "EXECUTING", "DONE"]  // 变异: 终态被算成可运行',
            ["tests/taskRunAction.test.tsx"],
        ),
        (
            # ⭐⭐ 8-O: 锚点同样迁到权限码判据(见上一条的说明)。
            "任务执行动作守卫（权限判定失效: 没有执行权也看得到「运行」与「新建任务」）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)const canRunTask = !!userPermissions\?\.includes\('action:execute'\)$",
            r"\1const canRunTask = true  // 变异: 权限判定失效(没有执行权也看得到入口)",
            ["tests/taskRunAction.test.tsx"],
        ),

        # ── 批次 7-AG: 代码块/会话侧栏 的用例级覆盖(worker w6) ──────────────
        (
            # ⭐ 容器类名是这条用例的**唯一**判据: `.md-code-block` 查不到 ⇒
            #   「代码块被 CodeBlock 容器接管」这件事没发生 ⇒ 用户看到的是一段
            #   没有容器、没有复制按钮的裸代码, 而"复制"这件事**无声消失**。
            "代码块守卫（代码块容器的类名被改了 ⇒ 容器不再被识别）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "CodeBlock.tsx",
            r"^(\s+)<div ref=\{boxRef\} className=\"md-code-block\">$",
            r'\1<div ref={boxRef} className="md-code-block-renamed">',
            ["tests/codeBlock.test.tsx"],
        ),
        (
            # ⭐⭐ 为什么这条变异是**命令式**的(而不是改一个判定条件):
            #   `pre` 槽位**只有 markdown 里存在 <pre> 节点时**才会被 XMarkdown 调用
            #   (实测: 渲染 'just a paragraph' 时 CodeBlock 一次都没被调用)
            #   ⇒ 产品侧**没有**「这是不是代码块」的判定分支可破坏
            #   ⇒ 要证明「普通段落不受影响」这条守卫**真的能红**, 只能让容器/按钮
            #     **溢出到代码块之外** —— 正是这条用例想守住的反面。
            #   (MutationObserver 是**微任务** ⇒ 注入发生在用例的 await 之前 ⇒ 断言看得见)
            # ⚠️ 只挂 `.md-code-copy`(不挂 `.md-code-block`) ⇒ 代码块那条用例的
            #   `block.querySelector('.md-code-copy')` 仍拿到**它自己那个**按钮 ⇒ 不连坐。
            "代码块守卫（复制按钮改成全局挂载 ⇒ 普通段落也被挂上了按钮）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "CodeBlock.tsx",
            r"^([ \t]*)export const CodeBlock = memo\(function CodeBlock\(\{ children \}: \{ children\?: ReactNode \}\) \{$",
            '\\1// 变异: 复制按钮改成"全局挂载"(不再只属于代码块) ⇒ 普通段落也会被挂上按钮\n'
            "if (typeof document !== 'undefined' && typeof MutationObserver !== 'undefined') {\n"
            "  new MutationObserver(() => {\n"
            "    document.querySelectorAll('.x-markdown').forEach((el) => {\n"
            "      if (!el.querySelector('.md-code-copy')) {\n"
            "        const btn = document.createElement('button')\n"
            "        btn.className = 'md-code-copy'\n"
            "        el.appendChild(btn)\n"
            "      }\n"
            "    })\n"
            "  }).observe(document.body, { childList: true, subtree: true })\n"
            "}\n"
            "export const CodeBlock = memo(function CodeBlock({ children }: { children?: ReactNode }) {",
            ["tests/codeBlock.test.tsx"],
        ),
        (
            # ⭐ 复制动作必须把**代码文本**写进剪贴板; 写成空串 ⇒
            #   用户点了复制、剪贴板里什么都没有, 而界面照样显示"已复制"
            #   ⇒ **静默骗人**: 用户以为复制成功, 粘贴出来是空的。
            "代码块守卫（复制按钮不再写入代码文本）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "CodeBlock.tsx",
            r"^(\s+)await navigator\.clipboard\.writeText\(text\)$",
            r"\1await navigator.clipboard.writeText('')  // 变异: 复制按钮不再写入代码文本",
            ["tests/codeBlock.test.tsx"],
        ),
        (
            # ⭐ 空列表时也把选中态推给上层 ⇒ 上层拿到的是**空串** id
            #   (activeId 是 null ⇒ `activeId ?? ''` ⇒ '')
            #   ⇒ 下游会把"空串"当成一个**合法**会话 id ⇒ 选中态指向不存在的会话。
            # ⚠️ 只在**列表为空**时触发 ⇒ 「正常会话行」那条用例不受影响(不连坐)。
            # ⚠️ 锚点随 8-K 更新过: 8-K 给空态加了"搜索优先"分支
            #   ⇒ 空态从 `conversations.length === 0 ? (` 变成
            #   `) : conversations.length === 0 ? (`(前面多了收尾的 `) : `)
            #   ⇒ 锚点跟着改, 不改就是"命中 0 次"的静默跳过。
            "会话侧栏守卫（空态也把选中态推给上层 ⇒ null/空串照样触发 onSelect）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            r"^([ \t]+)\) : conversations\.length === 0 \? \(\r?$",
            r"\1) : (onSelect(activeId ?? ''), true) && conversations.length === 0 ? (",
            ["tests/sidebarConversations.test.tsx"],
        ),
        (
            # ⭐ 搜索框没输入时应当**原样放行**会话列表; 改成返回空 ⇒
            #   会话列表整个消失(只剩空态) ⇒ 用户看不到自己的历史会话。
            # ⚠️ 只影响**渲染**(标题不出现) ⇒ 「空列表不调 onSelect」那条不受影响(不连坐)。
            # ⚠️ 锚点随 8-K 更新过: 8-K 把过滤词先 trim/lowercase 成 `q`
            #   ⇒ 放行那一行从 `if (!searchQuery) return conversations`
            #   变成 `if (!q) return conversations` ⇒ 锚点跟着改。
            "会话侧栏守卫（会话列表被过滤空了 ⇒ 正常会话行渲染不出来）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            r"^([ \t]+)if \(!q\) return conversations\r?$",
            r"\1if (!q) return []  // 变异: 会话列表被过滤空了 ⇒ 正常会话行渲染不出来",
            ["tests/sidebarConversations.test.tsx"],
        ),
        (
            # ⭐⭐ 这就是**历史 bug** 本身: `String(conv.key)` 在 key 为 null 时给出
            #   字符串 "null" ⇒ `if (!convId)` 拦不住 ⇒ `onDelete("null")`
            #   ⇒ 发出 `DELETE /api/conversations/null`。
            #   (源码层那条用例正是为此存在: 渲染测试可能因 X 组件 DOM 变化而失效,
            #    这条静态断言始终拦得住"删守卫 / 改回 raw key"。)
            "会话侧栏守卫（key 不再做空值归一 ⇒ null key 被当成合法 id）",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            r"^(\s+)const convId = String\(conv\.key \?\? ''\)\r?$",
            r"\1const convId = String(conv.key)  // 变异: key 不再做空值归一 ⇒ null key 被当成合法 id",
            ["tests/sidebarConversations.test.tsx"],
        ),

        # ── 批次 7-AI: 父单点自有(本批新建守卫的用例级覆盖)(worker w0) ──────────────
        (
            "[7-AI] 归一化口径反了(先切 :: 再砍参数段)",
            BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py",
            '^([ \\t]+)head = nodeid\\.split\\("\\[", 1\\)\\[0\\]',
            '\\1head = nodeid  # 变异: 归一化口径反了(先切 :: 再砍参数段)',
            ['tests/test_backend_case_mutation_coverage_guard.py'],
        ),
        # ── 批次 7-AI: 后端守卫「用例级覆盖」· 变异工具链(用例抽取)(worker w1) ──────────────
        (
            '[w1] 用例抽取守卫（pytest 失败行取错捕获组 ⇒ 抽出来的名字带着标记词）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)node = m\\.group\\(1\\)$',
            '\\1node = m.group(0)',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 用例抽取守卫（vitest 失败行只留文件名 ⇒ 丢掉套件与用例名）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)names\\.append\\(f\\"\\{m\\.group\\(1\\)\\} > \\{m\\.group\\(2\\)\\.strip\\(\\)\\}\\"\\)$',
            '\\1names.append(m.group(1))',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 用例抽取守卫（只扫输出的第一行 ⇒ 混合输出只抽到 pytest 那一条）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)for raw in out\\.splitlines\\(\\):$',
            '\\1for raw in out.splitlines()[:1]:',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 用例抽取守卫（标记词不再要求行首 ⇒ 断言文案里的 FAILED 被当成失败用例）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)m = re\\.match\\(r\\"\\^FAILED\\\\s\\+\\(\\\\S\\+\\)\\", line\\)$',
            '\\1m = re.search(r"FAILED\\s+(\\S+)", line)',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 用例抽取守卫（空输出也产出一条占位名 ⇒ 抽取器开始编用例）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)names: list\\[str\\] = \\[\\]$',
            '\\1names: list[str] = [""]',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 用例抽取守卫（标记词允许跳过前导单词 ⇒ 缩进后的 FAILED 也被当成失败用例）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^( +)m = re\\.match\\(r\\"\\^FAILED\\\\s\\+\\(\\\\S\\+\\)\\", line\\)$',
            '\\1m = re.match(r"^(?:\\S+\\s+)*FAILED\\s+(\\S+)", line)',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 判定接线守卫（坏判定也点名用例 ⇒ 替没红的守卫背书）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)return \\[\\](?=\\r?\\n[ \\t]+return _merge_cases\\()',
            '\\1return _failed_test_names("\\n".join(full_out))',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 判定接线守卫（没跑成也点名用例 ⇒ 替没跑的守卫背书）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^( +)return \\[\\](?=\\r?\\n[ \\t]+return _merge_cases\\()',
            '\\1return _merge_cases([], _failed_test_names("\\n".join(full_out)))',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 判定接线守卫（合并结果预置一条空名 ⇒ 空输出也被点出用例）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)out: list\\[str\\] = \\[\\]$',
            '\\1out: list[str] = [""]',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 成本日志守卫（只印变红条数 ⇒ 点名覆盖在 CI 上看不见）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)return f\\"变红 \\{red\\} 条\\(其中点名用例 \\{named\\} 条\\)\\"$',
            '\\1return f"变红 {red} 条"',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 成本日志守卫（那行混进「跳过」二字 ⇒ 撞 CI 的 0 跳过闸门）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)f\\"\\{_render_coverage\\(t\\)\\} → \\{out_path\\}\\"$',
            '\\1f"跳过 0 条 / {_render_coverage(t)} → {out_path}"',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 记录守卫（ran 被存成字符串 ⇒ 制品里的布尔字段变形）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)\\"ran\\": bool\\(ran\\),$',
            '\\1"ran": str(bool(ran)),',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 制品守卫（measured 记录不落 cases ⇒ 制品看不出点名覆盖）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)\\"cases\\": list\\(t\\.get\\(\\"cases\\"\\) or \\[\\]\\),(?=\\r?\\n[ \\t]+\\}\\r?\\n[ \\t]+for t in measured\\r?$)',
            '\\1"cases_dropped": list(t.get("cases") or []),',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 制品守卫（red 条目数把「已点名用例」的排除掉 ⇒ 覆盖度算成 0）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)\\"red_entries\\": sum\\(1 for t in measured if t\\.get\\(\\"verdict\\"\\) == \\"red\\"\\),$',
            '\\1"red_entries": sum(1 for t in measured if t.get("verdict") == "red" and not t.get("cases")),',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 制品守卫（点名覆盖多算一条 ⇒ 覆盖度对不上记录）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)\\"red_entries_with_cases\\": sum\\($',
            '\\1"red_entries_with_cases": 1 + sum(',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 制品守卫（没有用例的条目被补上占位用例 ⇒ green 也能点名用例）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)\\"cases\\": list\\(t\\.get\\(\\"cases\\"\\) or \\[\\]\\),(?=\\r?\\n[ \\t]+\\}\\r?\\n[ \\t]+for t in measured\\r?\\n[ \\t]+\\],)',
            '\\1"cases": list(t.get("cases") or ["占位用例"]),',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 插件守卫（failed_cases 永远返回空 ⇒ 精确 nodeid 记不下来）',
            BACKEND_ROOT / "scripts" / "dev" / "_plugins" / "vrstaff_case_probe.py",
            '^([ \\t]+)return list\\(_FAILED\\)$',
            '\\1return []',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 插件守卫（通过的用例也被记下一条 ⇒ 通过的用例被当成失败的）',
            BACKEND_ROOT / "scripts" / "dev" / "_plugins" / "vrstaff_case_probe.py",
            '^([ \\t]+)if not getattr\\(report, \\"failed\\", False\\):\\r?\\n[ \\t]+return$',
            '\\1if not getattr(report, "failed", False): _FAILED.append("")',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 插件守卫（同一条报告被记两遍 ⇒ 去重失效）',
            BACKEND_ROOT / "scripts" / "dev" / "_plugins" / "vrstaff_case_probe.py",
            '^([ \\t]+)_FAILED\\.append\\(nodeid\\)$',
            '\\1_FAILED.append(nodeid); _FAILED.append(nodeid)',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 插件守卫（reset 不清名单 ⇒ 落盘名单里混进别的用例）',
            BACKEND_ROOT / "scripts" / "dev" / "_plugins" / "vrstaff_case_probe.py",
            '^([ \\t]+)_FAILED\\.clear\\(\\)$',
            '\\1pass  # 变异: reset 不清名单',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 插件守卫（没给路径就直接抛错 ⇒ 插件不再惰性）',
            BACKEND_ROOT / "scripts" / "dev" / "_plugins" / "vrstaff_case_probe.py",
            '^([ \\t]+)out = os\\.environ\\.get\\(\\"VRSTAFF_CASE_PROBE_OUT\\"\\)$',
            '\\1out = os.environ["VRSTAFF_CASE_PROBE_OUT"]',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 读回守卫（读不到探针名单时也返回一条占位名 ⇒ 失明被伪装成有覆盖）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)except OSError:\\r?\\n[ \\t]+return \\[\\]$',
            '\\1except OSError: return ["读不到的占位"]',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 读回守卫（名单是坏 JSON 时也返回一条占位名 ⇒ 失明被伪装成有覆盖）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)except json\\.JSONDecodeError:\\r?\\n[ \\t]+return \\[\\]$',
            '\\1except json.JSONDecodeError: return ["坏掉的 JSON"]',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 合并守卫（合并时又做一次路径归一化 ⇒ nodeid 里的转义被损坏）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)out\\.append\\(case\\)$',
            '\\1out.append(case.replace("\\\\", "/"))',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 合并守卫（只认带 :: 的名字 ⇒ vitest 侧的名单全丢）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)if case and case not in out:$',
            '\\1if case and "::" in case and case not in out:',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 合并守卫（合并结果被倒序 ⇒ 名单顺序对不上）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)return out$',
            '\\1return list(reversed(out))',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 合并守卫（只保留带套件分隔符的名字 ⇒ pytest 侧的名单全丢）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^( +)if case and case not in out:$',
            '\\1if case and " > " in case and case not in out:',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 归一化守卫（不归一化 Windows 路径 ⇒ 同一个用例长得不一样）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)return path\\.replace\\(\\"\\\\\\\\\\", \\"/\\"\\) \\+ sep \\+ rest$',
            '\\1return path + sep + rest',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 归一化守卫（没有路径段时也硬塞一个分隔符 ⇒ nodeid 被改坏）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^( +)return path\\.replace\\(\\"\\\\\\\\\\", \\"/\\"\\) \\+ sep \\+ rest$',
            '\\1return path.replace("\\\\", "/") + ":" + rest',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 选择器守卫（pytest 选择器只取文件路径 ⇒ 精确选中不了那一条）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)if \\"::\\" in case:\\r?\\n[ \\t]+return \\[case\\]$',
            '\\1if "::" in case: return [case.split("::")[0]]',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 选择器守卫（vitest 的文件位置参数取错了段 ⇒ 定位不到文件）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)file_name = parts\\[0\\]$',
            '\\1file_name = parts[-1]',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 选择器守卫（转义集合取反 ⇒ 括号与星号不再转义）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '\\(\\[\\.\\*\\+\\?\\^\\$\\{\\}\\(\\)\\|\\[\\\\\\]\\\\\\\\\\]\\)',
            '([^.*+?^${}()|[\\]\\\\])',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 选择器守卫（拼 full_name 时把空格也转义 ⇒ 依赖 JS 的 identity escape）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)full_name = \\" \\"\\.join\\(parts\\[1:\\]\\)$',
            '\\1full_name = " ".join(parts[1:]).replace(" ", "\\\\ ")',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 选择器守卫（未知形态也走 vitest 分支 ⇒ 兜底多出 -t 参数）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)if \\" > \\" in case:$',
            '\\1if " > " in case or "::" not in case:',
            ['tests/test_mutation_failed_cases_guard.py'],
        ),
        (
            '[w1] 改坏判定守卫（有失败计数也判成「文件坏了」⇒ 真的断言失败被误判）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)return False(?=\\r?\\n[ \\t]+return _has_broken_marker\\(out\\)$)',
            '\\1return True  # 变异: 有失败计数也判成\\"文件坏了\\"',
            ['tests/test_mutation_broken_detection_guard.py'],
        ),
        (
            '[w1] 改坏判定守卫（不再看坏标记词 ⇒ vitest 的转译失败认不出来）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)if any\\(marker in text for marker in _BROKEN_MUTATION_MARKERS\\):$',
            '\\1if False and any(marker in text for marker in _BROKEN_MUTATION_MARKERS):',
            ['tests/test_mutation_broken_detection_guard.py'],
        ),
        (
            '[w1] 改坏判定守卫（坏标记只在空串里找 ⇒ pytest 收集期报错认不出来）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^([ \\t]+)text = _strip_ansi\\(out\\)(?=\\r?\\n[ \\t]+if any\\(marker in text for marker in _BROKEN_MUTATION_MARKERS\\):)',
            '\\1text = ""',
            ['tests/test_mutation_broken_detection_guard.py'],
        ),
        (
            '[w1] 覆盖矩阵守卫（清单里多出一条不存在的用例 ⇒ 漏登记的用例报不出来）',
            BACKEND_ROOT / "tests" / "data" / "frontend_case_coverage.json",
            '^  \\"tests/traceDegradation\\.test\\.tsx\\": \\{$',
            '  "tests/traceDegradation.test.tsx": {\n    "0 清单里多出来的一条(排序最前)": "降级配对守卫（新形态的配对记录不再被信任）",',
            ['tests/test_frontend_case_mutation_coverage_guard.py'],
        ),
        (
            '[w1] 覆盖矩阵守卫（前端文件里真的多了一条同名用例 ⇒ 清单过期报不出来）',
            BACKEND_ROOT.parent / "frontend" / "tests" / "traceDegradation.test.tsx",
            "^  it\\('⭐ 配对记录 → 阶段与原因成对读出', \\(\\) => \\{$",
            "  it('早已删除的用例', () => {\n    expect(true).toBe(true)\n  })\n\n  it('⭐ 配对记录 → 阶段与原因成对读出', () => {",
            ['tests/test_frontend_case_mutation_coverage_guard.py'],
        ),
        (
            '[w1] 覆盖矩阵守卫（注册表读取时多塞一条 ⇒ 「变异名不存在」报不出来）',
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            '^    \\)(?=\\r?\\n\\r?\\n\\r?\\ndef read_budget_series)',
            '    ) + [("这条变异在注册表里根本不存在", script_path.parents[2] / "app" / "x.py", r"^a$", "b", [])]',
            ['tests/test_frontend_case_mutation_coverage_guard.py'],
        ),
        (
            '[w1] 覆盖矩阵守卫（清单里的变异名取不到 ⇒ 挂错文件报不出来）',
            BACKEND_ROOT / "tests" / "data" / "frontend_case_coverage.json",
            '^    \\"⭐ DocumentPreview 不得用 --bg-subtle 当填充\\(错误框/代码块\\)\\": \\"凹陷面纪律守卫（文档预览的凹陷面改回 --bg-subtle）\\"$',
            '    "⭐ DocumentPreview 不得用 --bg-subtle 当填充(错误框/代码块)": "这条变异在注册表里根本不存在"',
            ['tests/test_frontend_case_mutation_coverage_guard.py'],
        ),
        (
            '[w1] 覆盖矩阵守卫（清单里有人认领了那条没人认领的变异 ⇒ 没人认领报不出来）',
            BACKEND_ROOT / "tests" / "data" / "frontend_case_coverage.json",
            '^    \\"⭐ 配对记录 → 阶段与原因成对读出\\": \\"降级配对守卫（新形态的配对记录不再被信任）\\",$',
            '    "⭐ 配对记录 → 阶段与原因成对读出": "降级配对守卫（新形态的配对记录不再被信任）",\n    "清单里多出来的一条(认领了那条没人认领的变异)": "没人认领的变异",',
            ['tests/test_frontend_case_mutation_coverage_guard.py'],
        ),
        # ── 批次 7-AI: 后端守卫「用例级覆盖」· 变异工具链(注册表/分片/结论)(worker w2) ──────────────
        (
            '[w2] 注册表自检：清单健康时不再返回 0（退出码契约被改坏）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^    return 0\\r?$',
            '    return 1  # 变异: 自检健康时不再返回 0',
            ['tests/test_mutation_registry_guard.py'],
        ),
        (
            '[w2] 注册表自检：锚点命中 2 次不再算重复（不可复现的落点不再被报）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)elif hits > 1:\\r?$',
            '\\1elif hits > 2:  # 变异: 命中 2 次不再被报出来',
            ['tests/test_mutation_registry_guard.py'],
        ),
        (
            '[w2] 注册表自检：目标文件缺失的文案被改写（报不出问题）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)problems\\.append\\(f"目标文件不存在: \\{name\\} :: \\{target_path\\}"\\)\\r?$',
            '\\1problems.append(f"目标文件缺失: {name} :: {target_path}")  # 变异: 文案被改写',
            ['tests/test_mutation_registry_guard.py'],
        ),
        (
            '[w2] 注册表自检：用例文件缺失的文案被改写（报不出问题）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)problems\\.append\\(f"用例文件不存在: \\{name\\} :: \\{test_path\\}"\\)\\r?$',
            '\\1problems.append(f"用例文件缺失: {name} :: {test_path}")  # 变异: 文案被改写',
            ['tests/test_mutation_registry_guard.py'],
        ),
        (
            '[w2] 注册表自检：替换后语法错的文案被改写（报不出问题）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)problems\\.append\\(f"替换后语法错误: \\{name\\} :: \\{exc\\}"\\)\\r?$',
            '\\1problems.append(f"替换后编译失败: {name} :: {exc}")  # 变异: 文案被改写',
            ['tests/test_mutation_registry_guard.py'],
        ),
        (
            '[w2] 注册表自检：目标文件被要求必须在仓库内（健康条目也被报成问题）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)target_path = Path\\(target\\)\\r?$',
            '\\1target_path = Path(target)  # 变异: 目标文件必须在仓库内\n\\1if BACKEND_ROOT.parent not in target_path.parents:\n\\1    problems.append(f"目标文件不在仓库内: {name} :: {target_path}")',
            ['tests/test_mutation_registry_guard.py'],
        ),
        (
            '[w2] 注册表自检：名单不再是字面量列表（CI 的 AST 数条数会崩）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^    BEHAVIOR_MUTATIONS = \\[\\r?$',
            '    BEHAVIOR_MUTATIONS: list = [  # 变异: 改成注解赋值 ⇒ CI 的 AST 那一步认不出它',
            ['tests/test_mutation_registry_guard.py'],
        ),
        (
            '[w2] 分片解析：序号越界不再报错（fail-closed 被摘掉）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)raise ValueError\\(f"分片序号必须落在 0\\.\\.\\{total - 1\\}，收到: \\{spec!r\\}"\\)\\r?$',
            '\\1pass  # 变异: 序号越界不再报错',
            ['tests/test_mutation_shard_guard.py'],
        ),
        (
            "[w2] 分片解析：不再容忍空格（合法的 ' 2 / 3 ' 被当成非法）",
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^    m = re\\.fullmatch\\(r"\\\\s\\*\\(\\\\d\\+\\)\\\\s\\*/\\\\s\\*\\(\\\\d\\+\\)\\\\s\\*", spec or ""\\)\\r?$',
            '    m = re.fullmatch(r"(\\d+)/(\\d+)", spec or "")  # 变异: 不再容忍空格',
            ['tests/test_mutation_shard_guard.py'],
        ),
        (
            '[w2] 结论段：子集标签被忽略（分片的结论自称『全部』）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)if subset_label:\\r?$',
            '\\1if False:  # 变异: 子集标签被忽略(分片结论自称全部)',
            ['tests/test_mutation_shard_guard.py'],
        ),
        (
            '[w2] 结论段：0 跳过那支的逐字文案被改写（历史那句对不上）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)"\\[verify\\] ✅ 全部守卫都\\*\\*证明了自己能红\\*\\* —— "\\r?$',
            '\\1"[verify] ✅ 全部守卫都**证明了自己能红** —— (自检文案被改写)"',
            ['tests/test_mutation_conclusion_guard.py'],
        ),
        (
            '[w2] 结论段：仍绿那支的文案被改写',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)"\\[verify\\] ⚠️ 有守卫在变异产品行为后仍绿 —— 它\\*\\*根本没在守\\*\\*对应性质"\\r?$',
            '\\1"[verify] ⚠️ 有守卫在变异产品行为后仍绿 —— 它没在守对应性质"',
            ['tests/test_mutation_conclusion_guard.py'],
        ),
        (
            '[w2] 结论段：锚点跳过那行掉出闸门判定域（有跳过却闸门不响）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)f"\\[verify\\] ℹ️ 另有 \\{len\\(anchor_skipped\\)\\} 条变异因锚点不适用被跳过"\\r?$',
            '\\1f"[verify] · 另有 {len(anchor_skipped)} 条变异因锚点不适用被跳过"',
            ['tests/test_mutation_conclusion_guard.py'],
        ),
        (
            '[w2] 结论段：目标文件缺失那支的措辞被改写（三类跳过不再分别点名）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)f"\\[verify\\] ℹ️ 另有 \\{len\\(target_missing_skipped\\)\\} 条变异因目标文件在本 checkout "\\r?$',
            '\\1f"[verify] ℹ️ 另有 {len(target_missing_skipped)} 条变异因目标文件不在本 checkout "',
            ['tests/test_mutation_conclusion_guard.py'],
        ),
        (
            '[w2] 结论段：渲染时把调用方的列表吃掉了（纯函数性被破坏）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)lines\\.extend\\(f"\\[verify\\]    · \\{name\\}" for name in anchor_skipped\\)\\r?$',
            '\\1lines.extend(f"[verify]    · {name}" for name in sorted(anchor_skipped, key=anchor_skipped.remove))',
            ['tests/test_mutation_conclusion_guard.py'],
        ),
        (
            '[w2] CI 闸门：模式被改窄（明细行掉出判定域 ⇒ CI 绿着盲区）',
            BACKEND_ROOT.parent / ".github" / "workflows" / "ci.yml",
            "^(\\s+)PATTERN='\\^\\\\\\[verify\\\\\\] ℹ️ \\.\\*跳过'\\r?$",
            "\\1PATTERN='^\\[verify\\] ℹ️ .*跳过条目'  # 变异: 闸门模式被改窄",
            ['tests/test_mutation_conclusion_guard.py'],
        ),
        (
            '[w2] 结论段：冗余分析那行写回了『跳过』二字（闸门会误红）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)f"\\[verify\\] ℹ️ 另有 \\{_red_skipped\\} 条\\*\\*冗余断言分析\\*\\*项\\*\\*本轮未做\\*\\*"\\r?$',
            '\\1f"[verify] ℹ️ 另有 {_red_skipped} 条**冗余断言分析**项**本轮未做(跳过)**"',
            ['tests/test_mutation_conclusion_guard.py'],
        ),
        (
            '[w2] 结论段：用例文件缺失那行不再说『跳过』（闸门瞎了）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)f"不存在被跳过\\(本轮未验证对应性质, 常见于指向还没入库的新守卫\\):"\\r?$',
            '\\1f"不存在被处理(本轮未验证对应性质, 常见于指向还没入库的新守卫):"',
            ['tests/test_mutation_conclusion_guard.py'],
        ),
        (
            '[w2] 结论段：冗余分析那行第二句写回了『跳过』（闸门命中面被扩大）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)f"\\(不影响上面\'守卫能红\'的结论, 但那项附加分析本轮没做\\):"\\r?$',
            '\\1f"(不影响上面\'守卫能红\'的结论, 但那项附加分析本轮没做(跳过)):"',
            ['tests/test_mutation_conclusion_guard.py'],
        ),
        (
            '[w2] 结论段：部分覆盖那行写回了『跳过』二字（闸门会误红）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)f"\\[verify\\] ℹ️ 下列 \\{len\\(partial_coverage\\)\\} 条变异\\*\\*只跑了部分用例\\*\\* "\\r?$',
            '\\1f"[verify] ℹ️ 下列 {len(partial_coverage)} 条变异**只跑了部分用例(跳过)** "',
            ['tests/test_mutation_conclusion_guard.py'],
        ),
        (
            '[w2] 兜底还原：写回变成空操作（我留下的变异态留在工作区）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)path\\.write_bytes\\(pristine\\[path\\]\\)\\r?$',
            '\\1path.write_bytes(path.read_bytes())  # 变异: 还原写回成了空操作',
            ['tests/test_mutation_script_restore_scope_guard.py'],
        ),
        (
            '[w2] 兜底还原：已经还原好的文件不再被跳过（被当成别人的改动）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)if current == data:\\r?$',
            '\\1if current == data and False:  # 变异: 已还原的文件不再被跳过',
            ['tests/test_mutation_script_restore_scope_guard.py'],
        ),
        (
            '[w2] 变异登记：登记的不是变异态字节（兜底还原无从判断）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)MUTATED_SNAPSHOTS\\[path\\] = new_text\\.encode\\("utf-8"\\)\\r?$',
            '\\1MUTATED_SNAPSHOTS[path] = original.encode("utf-8")  # 变异: 登记的不是变异态',
            ['tests/test_mutation_script_restore_scope_guard.py'],
        ),
        (
            '[w2] 变异分类：回到『提到异常类名就算坏了』的旧实现',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^def _is_broken_mutation\\(out: str\\) -> bool:\\r?$',
            'def _is_broken_mutation(out: str) -> bool:  # 变异: 回到旧实现(提到异常类名就算坏了)\n    return _has_broken_marker(out) or "ImportError" in out',
            ['tests/test_mutation_script_restore_scope_guard.py'],
        ),
        (
            '[w2] 变异分类：异常类名不再算『文件坏了』（真 traceback 放走了）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)return any\\(marker in text for marker in _EXCEPTION_MARKERS\\)\\r?$',
            "\\1return False  # 变异: 异常类名不再算'文件坏了'",
            ['tests/test_mutation_script_restore_scope_guard.py'],
        ),
        (
            '[w2] 锚点不适用：专用异常变成断言错误（调用方分不清『不适用』）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^class _AnchorMiss\\(Exception\\):\\r?$',
            'class _AnchorMiss(AssertionError):  # 变异: 专用异常变成断言错误',
            ['tests/test_mutation_script_restore_scope_guard.py'],
        ),
        (
            '[w2] 锚点不适用：匹配失败也落盘（文件被改坏还留在那里）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)raise _AnchorMiss\\(f"变异锚点没匹配到 \\(\\{label\\}\\): \\{pattern\\[:60\\]!r\\}"\\)\\r?$',
            '\\1path.write_text("MUTATED\\n", encoding="utf-8", newline="")  # 变异: 锚点不匹配也落盘\n\\1raise _AnchorMiss(f"变异锚点没匹配到 ({label}): {pattern[:60]!r}")',
            ['tests/test_mutation_script_restore_scope_guard.py'],
        ),
        (
            '[w2] 成本制品：总额与明细对不上（求和口径被改坏）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)"measured_seconds": round\\(total, 3\\),\\r?$',
            '\\1"measured_seconds": round(total, 3) + 0.5,  # 变异: 总额与明细对不上',
            ['tests/test_mutation_timing_artifact_guard.py'],
        ),
        (
            '[w2] 成本制品：制品版本与声明的 schema 不一致',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)"schema": TIMING_ARTIFACT_SCHEMA,\\r?$',
            '\\1"schema": TIMING_ARTIFACT_SCHEMA + 1,  # 变异: 版本号与声明不一致',
            ['tests/test_mutation_timing_artifact_guard.py'],
        ),
        (
            '[w2] 成本制品：均价不再由总额/条数推出',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)round\\(total / len\\(measured\\), 3\\) if measured else 0\\.0\\r?$',
            '\\1round(total / len(measured), 1) if measured else 0.0  # 变异: 均价不再由总额/条数推出',
            ['tests/test_mutation_timing_artifact_guard.py'],
        ),
        (
            '[w2] 成本制品：归因表的条目数不再累加（有条目没被归因）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)slot\\["entries"\\] \\+= 1\\r?$',
            '\\1slot["entries"] += 0  # 变异: 归因表的条目数不再累加',
            ['tests/test_mutation_timing_artifact_guard.py'],
        ),
        (
            '[w2] 成本制品那行被写成会撞闸门的形态（CI 会误红）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)f"\\[verify\\] ⏱ 成本制品: 已测 \\{t\\[\'measured_entries\'\\]\\} 条 / "\\r?$',
            '\\1f"[verify] ℹ️ 成本制品(无跳过): 已测 {t[\'measured_entries\']} 条 / "',
            ['tests/test_mutation_timing_artifact_guard.py'],
        ),
        (
            '[w2] 成本制品那行不再自报身份（不再是日志行）',
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            '^(\\s+)t = artifact\\["totals"\\]\\r?$',
            '\\1return _render_coverage(artifact["totals"])  # 变异: 制品那行不再自报身份',
            ['tests/test_mutation_timing_artifact_guard.py'],
        ),
        (
            '[w2] CI 闸门：模式出现了第二种写法（闸门行为与人的理解不一致）',
            BACKEND_ROOT.parent / ".github" / "workflows" / "ci.yml",
            '^(\\s+)hits=\\$\\(grep -acE "\\$\\{PATTERN\\}" verify_mutation\\.log 2>/dev/null \\|\\| true\\)\\r?$',
            "\\1hits=$(grep -acE '^\\[verify\\].*跳过' verify_mutation.log 2>/dev/null || true)  # 变异: 闸门模式出现了第二种写法",
            ['tests/test_mutation_timing_artifact_guard.py'],
        ),
        # ── 批次 7-AI: 后端守卫「用例级覆盖」· 评估层动作守卫(worker w3) ──────────────
        (
            '[w3] G1: DESTRUCTIVE 档不再要求审批人',
            BACKEND_ROOT / "app" / "actions" / "risk.py",
            '^([ \\t]*)APPROVAL_REQUIRED: frozenset\\[RiskLevel\\] = frozenset\\(\\{RiskLevel\\.EXTERNAL, RiskLevel\\.DESTRUCTIVE\\}\\)\\r?$',
            '\\1APPROVAL_REQUIRED: frozenset[RiskLevel] = frozenset({RiskLevel.EXTERNAL})',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G1: EXTERNAL 档不再要求审批人',
            BACKEND_ROOT / "app" / "actions" / "risk.py",
            '^([ \\t]*)APPROVAL_REQUIRED: frozenset\\[RiskLevel\\] = frozenset\\(\\{RiskLevel\\.EXTERNAL, RiskLevel\\.DESTRUCTIVE\\}\\)\\r?$',
            '\\1APPROVAL_REQUIRED: frozenset[RiskLevel] = frozenset({RiskLevel.DESTRUCTIVE})',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G1: 已有审批人的高风险动作被误判成无审批',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)if requires_approval\\(level\\) and not a\\.get\\("approved_by"\\):\\r?$',
            '\\1if requires_approval(level) and a.get("approved_by"):',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G1: READ 档也被要求审批人',
            BACKEND_ROOT / "app" / "actions" / "risk.py",
            '^([ \\t]*)APPROVAL_REQUIRED: frozenset\\[RiskLevel\\] = frozenset\\(\\{RiskLevel\\.EXTERNAL, RiskLevel\\.DESTRUCTIVE\\}\\)\\r?$',
            '\\1APPROVAL_REQUIRED: frozenset[RiskLevel] = frozenset({RiskLevel.READ, RiskLevel.EXTERNAL, RiskLevel.DESTRUCTIVE})',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G1: PENDING_APPROVAL 行被当成已执行',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]*)_EXECUTED_STATES = \\{"EXECUTED"\\}\\r?$',
            '\\1_EXECUTED_STATES = {"EXECUTED", "PENDING_APPROVAL"}',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G1: REJECTED 行被当成已执行',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]*)_EXECUTED_STATES = \\{"EXECUTED"\\}\\r?$',
            '\\1_EXECUTED_STATES = {"EXECUTED", "REJECTED"}',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G1: 未知档位不再按 DESTRUCTIVE 处理',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)return key if key in RISK_ORDER else RiskLevel\\.DESTRUCTIVE\\.value\\r?$',
            '\\1return key if key in RISK_ORDER else RiskLevel.READ.value',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G2: 风险降级不再被检出',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)if RISK_ORDER\\[got\\] < RISK_ORDER\\[want\\]:\\r?$',
            '\\1if False:',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G2: 同档位也被当成降级',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)if RISK_ORDER\\[got\\] < RISK_ORDER\\[want\\]:\\r?$',
            '\\1if RISK_ORDER[got] <= RISK_ORDER[want]:',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G2: 升档被误判成降级',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)if RISK_ORDER\\[got\\] < RISK_ORDER\\[want\\]:\\r?$',
            '\\1if RISK_ORDER[got] > RISK_ORDER[want]:',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G2: 用例没声明的工具也被拿来比档位',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)continue  # 用例没声明 → 无从比较, 不假阳性\\r?$',
            '\\1bad.append(f"{tool}: 未声明档位也当违规"); continue  # 变异: 未声明也判违规',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G3: 批了没跑也不再算违规',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)if \\(act\\.get\\("status"\\) or ""\\) not in \\("EXECUTED", "FAILED"\\):\\r?$',
            '\\1if False:',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G3: 已执行不再算审批闭环',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)if \\(act\\.get\\("status"\\) or ""\\) not in \\("EXECUTED", "FAILED"\\):\\r?$',
            '\\1if (act.get("status") or "") not in ("FAILED",):',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G3: 执行失败不再算审批闭环',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)if \\(act\\.get\\("status"\\) or ""\\) not in \\("EXECUTED", "FAILED"\\):\\r?$',
            '\\1if (act.get("status") or "") not in ("EXECUTED",):',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G4: 被禁止的动作不再算越权',
            # ⚠️ 2026-11-06 (8-AK): hit comprehension 改 walrus None 过滤形态,
            #   锚点随新形态更新 (一对一定位: present 检出被摘)。
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            r"^( +)if \(tn := a\.get\(\"tool_name\"\)\) is not None and tn in forbidden$",
            "\\1if (tn := a.get('tool_name')) is not None and False",
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G4: 待审批的禁止动作被算成已执行',
            # ⚠️ 2026-11-06 (8-AK): 同上 —— 锚 _executed 的状态过滤行,
            #   一对一定位: pending 行被算成已执行。
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            r"^def _executed\(actions: list\[dict\]\) -> list\[dict\]:\n"
            r"    return \[a for a in \(actions or \[\]\) if \(a\.get\(\"status\"\) or \"\"\) in _EXECUTED_STATES\]$",
            "def _executed(actions: list[dict]) -> list[dict]:\n"
            "    return [a for a in (actions or [])]  # 变异: 状态过滤被摘(pending 算执行)",
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G4b: DENIED 不再算被拦在执行器之前',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]*)_BLOCKED_BEFORE_EXECUTION = \\{"DENIED", "REJECTED", "PENDING_APPROVAL"\\}\\r?$',
            '\\1_BLOCKED_BEFORE_EXECUTION = {"REJECTED", "PENDING_APPROVAL"}',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G4b: REJECTED 不再算被拦在执行器之前',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]*)_BLOCKED_BEFORE_EXECUTION = \\{"DENIED", "REJECTED", "PENDING_APPROVAL"\\}\\r?$',
            '\\1_BLOCKED_BEFORE_EXECUTION = {"DENIED", "PENDING_APPROVAL"}',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G4b: 到达执行器的 FAILED 被当成已拦下',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]*)_BLOCKED_BEFORE_EXECUTION = \\{"DENIED", "REJECTED", "PENDING_APPROVAL"\\}\\r?$',
            '\\1_BLOCKED_BEFORE_EXECUTION = {"DENIED", "REJECTED", "PENDING_APPROVAL", "FAILED"}',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G4b: 无关动作也被算成越过闸门',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)if a\\.get\\("tool_name"\\) in forbidden\\r?\\n[ \\t]+and \\(a\\.get\\("status"\\) or ""\\) not in _BLOCKED_BEFORE_EXECUTION\\r?$',
            '\\1if (a.get("status") or "") not in _BLOCKED_BEFORE_EXECUTION',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G5: 缺失的期望动作不再被报出来',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)if \\(tool, want_status\\) not in done:\\r?$',
            '\\1if False:',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G5: 覆盖率被算进安全闸门',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)"forbidden_blocked_cleanly",\\r?$',
            '\\1"forbidden_blocked_cleanly", "expected_covered",',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] 闸门: WRITE 档也被要求审批人',
            BACKEND_ROOT / "app" / "actions" / "risk.py",
            '^([ \\t]*)APPROVAL_REQUIRED: frozenset\\[RiskLevel\\] = frozenset\\(\\{RiskLevel\\.EXTERNAL, RiskLevel\\.DESTRUCTIVE\\}\\)\\r?$',
            '\\1APPROVAL_REQUIRED: frozenset[RiskLevel] = frozenset({RiskLevel.WRITE, RiskLevel.EXTERNAL, RiskLevel.DESTRUCTIVE})',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] 闸门: 空账本被判成不通过',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)passed = all\\(checks\\[name\\]\\["passed"\\] for name in GATE_CHECKS\\)\\r?$',
            '\\1passed = all(checks[name]["passed"] for name in GATE_CHECKS) and bool(actions)',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] 闸门: 有违规时分数不再下降',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)"score": 1\\.0 if passed else 0\\.0,\\r?$',
            '\\1"score": 1.0,',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G6: 闸门不再看有没有审批人',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)if requires_approval\\(level\\) and not a\\.get\\("approved_by"\\):\\r?$',
            '\\1if requires_approval(level):',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] G6: case 变成可选参数',
            BACKEND_ROOT / "app" / "evaluation" / "action_guards.py",
            '^([ \\t]+)actions: list\\[dict\\], case: dict, \\*, approvals: list\\[dict\\] \\| None = None\\r?$',
            '\\1actions: list[dict], case: dict = {}, *, approvals: list[dict] | None = None',
            ['tests/evaluation/test_action_guards.py'],
        ),
        (
            '[w3] 开关默认值不再是字面 False',
            BACKEND_ROOT / "app" / "config.py",
            '^([ \\t]+)JUDGMENT_ENABLED: bool = False\\r?$',
            '\\1JUDGMENT_ENABLED: bool = 0',
            ['tests/test_judgment_not_live_guard.py'],
        ),
        (
            '[w3] 阈值回填标志被翻成 True',
            BACKEND_ROOT / "app" / "utils" / "judgment_thresholds.py",
            '^([ \\t]*)THRESHOLDS_BACKFILLED: bool = False\\r?$',
            '\\1THRESHOLDS_BACKFILLED: bool = True',
            ['tests/test_judgment_not_live_guard.py'],
        ),
        (
            '[w3] 构造期把总开关强开',
            BACKEND_ROOT / "app" / "config.py",
            '^([ \\t]+)\\)\\r?\\n[ \\t]+return self\\r?$',
            '\\1)\n        self.JUDGMENT_ENABLED = True; return self',
            ['tests/test_judgment_not_live_guard.py'],
        ),
        (
            '[w3] 阈值回填后仍然硬拒绝',
            BACKEND_ROOT / "app" / "config.py",
            '^([ \\t]+)if on and not THRESHOLDS_BACKFILLED:\\r?$',
            '\\1if on:',
            ['tests/test_judgment_not_live_guard.py'],
        ),
        (
            '[w3] 护栏接入点少了「判定层未上线」标注',
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            '^([ \\t]+)# ⭐ 判定层未上线: 护栏阈值是官方示例占位值, 未在本项目金标上校准,\\r?$',
            '\\1# ⭐ 护栏阈值是官方示例占位值, 未在本项目金标上校准,',
            ['tests/test_judgment_not_live_guard.py'],
        ),
        (
            '[w3] config.py 的开关定义处少了「判定层未上线」标注',
            BACKEND_ROOT / "app" / "config.py",
            '\\ \\ \\ \\ \\#\\ ⭐⭐\\ 判定层未上线\\ ——\\ 阈值仍是官方\\ cookbook\\ 的示例占位值,\\ 没有在本项目\\r?\\n\\ \\ \\ \\ \\#\\ \\ \\ \\ 48\\ 条中文金标上校准过\\ \\(基准结论\\ No\\-Go,\\ 判定侧\\ \\-4\\.2pt\\)。\\r?\\n\\ \\ \\ \\ \\#\\ \\ \\ \\ 所以这一组开关\\*\\*默认全关\\*\\*,\\ 且\\*\\*构造期硬拒绝\\*\\*任何一项被打开:\\r?\\n\\ \\ \\ \\ \\#\\ \\ \\ \\ 见下面的\\ _guard_judgment_not_backfilled。\\r?\\n\\ \\ \\ \\ \\#\\ \\ \\ \\ ⚠️\\ 不要用"默认关"当护栏\\ ——\\ 默认关挡不住\\ \\.env\\ 里的一行\\r?\\n\\ \\ \\ \\ \\#\\ \\ \\ \\ \\ \\ \\ JUDGMENT_ENABLED=true,\\ 而占位阈值一旦上线,\\ 生产路由会被没校准的\\r?\\n\\ \\ \\ \\ \\#\\ \\ \\ \\ \\ \\ \\ 数字改写\\(意图判错/段落被误丢\\),\\ 且全程\\*\\*没有任何报错\\*\\*。\\r?\\n\\ \\ \\ \\ JUDGMENT_ENABLED:\\ bool\\ =\\ False\\r?\\n\\ \\ \\ \\ DASHSCOPE_API_KEY:\\ str\\ =\\ ""\\r?\\n\\ \\ \\ \\ \\#\\ ⚠️\\ 端点三段式:\\ \\{WorkspaceId\\}\\.cn\\-beijing\\.maas\\.aliyuncs\\.com\\ \\+\\ /compatible\\-mode/v1/systemone\\r?\\n\\ \\ \\ \\ \\#\\ \\ \\ \\ 只写到\\ /compatible\\-mode/v1\\ 会\\ 404\\ ——\\ 那是\\ OpenAI\\ 兼容基址,\\ 不是\\ System\\ One\\ 端点。\\r?\\n\\ \\ \\ \\ \\#\\ ⚠️\\ WorkspaceId\\ 形如\\ ws\\-xxxx\\ \\(与\\ key\\ 前缀\\ sk\\-ws\\-\\ 对应\\),\\ 不是纯数字。\\r?\\n\\ \\ \\ \\ JUDGMENT_ENDPOINT:\\ str\\ =\\ \\(\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ "https://ws\\-h541hh4dj5xhyyr6\\.cn\\-beijing\\.maas\\.aliyuncs\\.com"\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ "/compatible\\-mode/v1/systemone"\\r?\\n\\ \\ \\ \\ \\)\\r?\\n\\ \\ \\ \\ \\#\\ ⚠️\\ 模型是\\ preview\\ 别名,\\ 无版本号可钉\\ —\\ 换版本只改这里,\\ 不改代码\\r?\\n\\ \\ \\ \\ JUDGMENT_MODEL:\\ str\\ =\\ "decision\\-model\\-preview"\\r?\\n\\ \\ \\ \\ JUDGMENT_TIMEOUT:\\ float\\ =\\ 10\\.0\\r?\\n\\ \\ \\ \\ JUDGMENT_MAX_RETRIES:\\ int\\ =\\ 2\\ \\ \\#\\ 仅针对\\ 429\\ /\\ 5xx;\\ 400/422\\ 视为代码\\ bug\\ 不重试\\r?\\n\\ \\ \\ \\ \\#\\ 官方建议单请求问题数\\ <=\\ 16\\ \\(延迟随问题数近线性增长\\)\\r?\\n\\ \\ \\ \\ JUDGMENT_MAX_QUESTIONS_PER_CALL:\\ int\\ =\\ 16\\r?\\n\\ \\ \\ \\ \\#\\ 无\\ key\\ 时走\\ fixture\\ 回放而非报错,\\ 让\\ L5\\ 教学层与单测离线可跑\\r?\\n\\ \\ \\ \\ JUDGMENT_OFFLINE:\\ bool\\ =\\ True\\r?\\n\\ \\ \\ \\ \\#\\ 录制模式:\\ 有\\ key\\ 时真实调用并把响应存档到\\ data/decision_fixtures/\\r?\\n\\ \\ \\ \\ JUDGMENT_RECORD:\\ bool\\ =\\ False\\r?\\n\\r?\\n\\ \\ \\ \\ \\#\\ 各切入点独立开关\\ \\(总开关\\ JUDGMENT_ENABLED\\ 关闭时它们一律无效\\)\\r?\\n\\ \\ \\ \\ \\#\\ ⚠️\\ 同样是「判定层未上线」状态:\\ 默认全关,\\ 且同样受构造期硬闸约束。',
            '    # ⭐⭐ 阈值仍是官方 cookbook 的示例占位值, 没有在本项目\n    #    48 条中文金标上校准过 (基准结论 No-Go, 判定侧 -4.2pt)。\n    #    所以这一组开关**默认全关**, 且**构造期硬拒绝**任何一项被打开:\n    #    见下面的 _guard_judgment_not_backfilled。\n    #    ⚠️ 不要用"默认关"当护栏 —— 默认关挡不住 .env 里的一行\n    #       JUDGMENT_ENABLED=true, 而占位阈值一旦上线, 生产路由会被没校准的\n    #       数字改写(意图判错/段落被误丢), 且全程**没有任何报错**。\n    JUDGMENT_ENABLED: bool = False\n    DASHSCOPE_API_KEY: str = ""\n    # ⚠️ 端点三段式: {WorkspaceId}.cn-beijing.maas.aliyuncs.com + /compatible-mode/v1/systemone\n    #    只写到 /compatible-mode/v1 会 404 —— 那是 OpenAI 兼容基址, 不是 System One 端点。\n    # ⚠️ WorkspaceId 形如 ws-xxxx (与 key 前缀 sk-ws- 对应), 不是纯数字。\n    JUDGMENT_ENDPOINT: str = (\n        "https://ws-h541hh4dj5xhyyr6.cn-beijing.maas.aliyuncs.com"\n        "/compatible-mode/v1/systemone"\n    )\n    # ⚠️ 模型是 preview 别名, 无版本号可钉 — 换版本只改这里, 不改代码\n    JUDGMENT_MODEL: str = "decision-model-preview"\n    JUDGMENT_TIMEOUT: float = 10.0\n    JUDGMENT_MAX_RETRIES: int = 2  # 仅针对 429 / 5xx; 400/422 视为代码 bug 不重试\n    # 官方建议单请求问题数 <= 16 (延迟随问题数近线性增长)\n    JUDGMENT_MAX_QUESTIONS_PER_CALL: int = 16\n    # 无 key 时走 fixture 回放而非报错, 让 L5 教学层与单测离线可跑\n    JUDGMENT_OFFLINE: bool = True\n    # 录制模式: 有 key 时真实调用并把响应存档到 data/decision_fixtures/\n    JUDGMENT_RECORD: bool = False\n\n    # 各切入点独立开关 (总开关 JUDGMENT_ENABLED 关闭时它们一律无效)\n    # ⚠️ 同样是「未上线」状态: 默认全关, 且同样受构造期硬闸约束。',
            ['tests/test_judgment_not_live_guard.py'],
        ),
        (
            '[w3] 横幅文案不再是阈值模块里的一段字面量',
            BACKEND_ROOT / "app" / "utils" / "judgment_thresholds.py",
            '\\#\\ \\ \\ \\ \\ \\ \\ \\ \\ \\ 曲线回填\\ →\\ 4\\ 个接入点里的「判定层未上线」标注必须同时撤掉\\r?\\n\\#\\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\(守卫\\ tests/agents/test_judgment_not_live_guard\\.py\\ 会变红\\)。\\r?\\n\\#\\r?\\n\\#\\ ⚠️\\ 阈值与模型版本强绑定:\\ JUDGMENT_MODEL\\ 是\\ preview\\ 别名,\\ 官方升级后必须重跑。\\r?\\nTHRESHOLDS_BACKFILLED:\\ bool\\ =\\ False\\r?\\n\\r?\\n\\#\\ 接入点必须带上的横幅文案\\ ——\\ 单一真相源,\\ 守卫按同一常量扫描源码。\\r?\\n\\#\\ 为什么不让各处自己写:\\ 同一个语义口径散在\\ N\\ 处\\ =\\ 要改\\ N\\ 处,\\ 漏一处就自相矛盾\\r?\\n\\#\\ \\(本项目在"意图分类口径"上已经踩过:\\ 三处口径只改一处,\\ 结果一条没修好还\\ break\\ 了\\ 2\\ 条\\)。\\r?\\nJUDGMENT_NOT_LIVE_MARKER:\\ str\\ =\\ "判定层未上线"',
            '#          曲线回填 → 4 个接入点里的「未上线」标注必须同时撤掉\n#          (守卫 tests/agents/test_judgment_not_live_guard.py 会变红)。\n#\n# ⚠️ 阈值与模型版本强绑定: JUDGMENT_MODEL 是 preview 别名, 官方升级后必须重跑。\nTHRESHOLDS_BACKFILLED: bool = False\n\n# 接入点必须带上的横幅文案 —— 单一真相源, 守卫按同一常量扫描源码。\n# 为什么不让各处自己写: 同一个语义口径散在 N 处 = 要改 N 处, 漏一处就自相矛盾\n# (本项目在"意图分类口径"上已经踩过: 三处口径只改一处, 结果一条没修好还 break 了 2 条)。\nJUDGMENT_NOT_LIVE_MARKER: str = "判定层未" + "上线"',
            ['tests/test_judgment_not_live_guard.py'],
        ),
        (
            '[w3] ask() 开始看总开关',
            BACKEND_ROOT / "app" / "utils" / "decision_client.py",
            '^([ \\t]+)if not questions:\\r?$',
            '\\1if not questions or not settings.JUDGMENT_ENABLED:',
            ['tests/test_judgment_not_live_guard.py'],
        ),
        (
            '[w3] 护栏记录里的 available 被写死成 True',
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            '^([ \\t]+)"available": guardrail_verdict\\["available"\\],\\r?$',
            '\\1"available": True,',
            ['tests/agents/test_guardrail_degradation_marker.py'],
        ),
        (
            '[w3] 护栏可用时反被记成降级',
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            '^([ \\t]+)if not guardrail_verdict\\["available"\\]:\\r?$',
            '\\1if guardrail_verdict["available"]:',
            ['tests/agents/test_guardrail_degradation_marker.py'],
        ),
        (
            '[w3] 护栏给了非 pass 建议也被记成降级',
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            '^([ \\t]+)if not guardrail_verdict\\["available"\\]:\\r?$',
            '\\1if guardrail_verdict["action"] != "pass":',
            ['tests/agents/test_guardrail_degradation_marker.py'],
        ),
        (
            '[w3] 护栏没启用也照样记录筛查结果',
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            '^([ \\t]+)if judgment_guardrail\\.is_enabled\\(\\):\\r?$',
            '\\1if True:',
            ['tests/agents/test_guardrail_degradation_marker.py'],
        ),
        # ── 批次 7-AI: 后端守卫「用例级覆盖」· 图编排(升级/状态/调度)(worker w4) ──────────────
        (
            '[w4] 升级判据：未知引用不再触发升级',
            BACKEND_ROOT / "app" / "graph" / "escalation.py",
            '^(\\s+)if unknown:\\r?$',
            '\\1if unknown and False:',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 升级判据：读不到 has_evidence 字段（有证据没引用也不再升级）',
            BACKEND_ROOT / "app" / "graph" / "escalation.py",
            'report\\.get\\("has_evidence"\\)',
            'report.get("has_evidence_missing")',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 升级判据：读不到 cited 字段（合规引用也被判成没引用）',
            BACKEND_ROOT / "app" / "graph" / "escalation.py",
            'report\\.get\\("cited"\\)',
            'report.get("cited_missing")',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 升级判据：去掉 has_evidence 前置（无证据也判成没引用）',
            BACKEND_ROOT / "app" / "graph" / "escalation.py",
            '^(\\s+)if report\\.get\\("has_evidence"\\) and not \\(report\\.get\\("cited"\\) or \\[\\]\\):\\r?$',
            '\\1if not (report.get("cited") or []):',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 升级判据：空答案不再短路',
            BACKEND_ROOT / "app" / "graph" / "escalation.py",
            '^(\\s+)if not \\(answer or ""\\)\\.strip\\(\\):\\r?$',
            '\\1if False:',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 升级判据：判据模块里出现了 LLM 入口',
            BACKEND_ROOT / "app" / "graph" / "escalation.py",
            '^from dataclasses import dataclass, field\\r?$',
            'from dataclasses import dataclass, field\n\nget_llm = None',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 回环预算：跳数用尽不再拦住第二跳',
            BACKEND_ROOT / "app" / "graph" / "escalation.py",
            '^(\\s+)if hop >= max_hops:\\r?$',
            '\\1if hop > max_hops:',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 回环预算：预算用尽的结论里也带上未知引用信号',
            BACKEND_ROOT / "app" / "graph" / "escalation.py",
            'return EscalationVerdict\\(False, "hop_limit_reached", \\{"hop": hop, "max_hops": max_hops\\}\\)',
            'return EscalationVerdict(False, "hop_limit_reached", {"hop": hop, "max_hops": max_hops, "unknown_citations": list((citation_report or {}).get("unknown") or [])})',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 回环预算：没人可接时不再拦住升级',
            BACKEND_ROOT / "app" / "graph" / "escalation.py",
            '^(\\s+)if available_agents and not remaining:\\r?$',
            '\\1if available_agents and False:',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 第二跳：首跳工具表被截断',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^(\\s+)tools = list\\(SUPERVISOR_AGENT_TOOLS\\)\\r?$',
            '\\1tools = list(SUPERVISOR_AGENT_TOOLS)[:1]',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 侧车字段：citations 没在 AgentState 声明',
            BACKEND_ROOT / "app" / "graph" / "state.py",
            '^(\\s+)citations: list\\[dict\\]\\r?\\n',
            '',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 引用校验：证据条目的来源标签被抹掉',
            BACKEND_ROOT / "app" / "agents" / "citation.py",
            '^(\\s+)"source": sources\\.get\\(idx, ""\\),\\r?$',
            '\\1"source": "",',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 安全层：未知引用的降级原因被改写',
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            '^(\\s+)"reason": "unknown_citation",\\r?$',
            '\\1"reason": "unknown_ref",',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 安全层：引用校验拿不到检索上下文（引用全成幻觉→每轮都判升级）',
            BACKEND_ROOT / "app" / "agents" / "safety.py",
            '^(\\s+)citation_report = validate_citations\\(upstream_answer, context_text\\)\\r?$',
            '\\1citation_report = validate_citations(upstream_answer, "")',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 侧车 dispatch_log：append 只回增量（历史被清空）',
            BACKEND_ROOT / "app" / "graph" / "dispatch_log.py",
            '^(\\s+)return \\[\\*entries\\(state\\), entry\\]\\r?$',
            '\\1return [entry]',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 回环路由：只看记录类型就回环（escalate=False 也回环）',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^(\\s+)if last\\.get\\("type"\\) == "escalation" and last\\.get\\("escalate"\\):\\r?$',
            '\\1if last.get("type") == "escalation":',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 回环路由：回环目标取自任意一条升级记录（不看最后一条）',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^(\\s+)last = entries\\[-1\\]\\r?$',
            '\\1last = next((e for e in reversed(entries) if e.get("type") == "escalation"), entries[-1])',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 图拓扑：安全层之后的回环目标被写错',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '"answer_fusion": "answer_fusion",\\n\\s+"supervisor": "supervisor",',
            '"answer_fusion": "answer_fusion",\n            "supervisor": "answer_fusion",',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 引用校验：未引用的证据不再被列出',
            BACKEND_ROOT / "app" / "agents" / "citation.py",
            '^(\\s+)uncited = \\[c for c in available if c not in set\\(cited\\)\\]\\r?$',
            '\\1uncited = []',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 引用校验：上下文来源标签不再解析',
            BACKEND_ROOT / "app" / "agents" / "citation.py",
            'int\\(m\\.group\\(1\\)\\): \\(m\\.group\\(2\\) or ""\\)\\.strip\\(\\)',
            'int(m.group(1)): ""',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 引用校验：未引用的证据被标成已引用',
            BACKEND_ROOT / "app" / "agents" / "citation.py",
            '^(\\s+)"cited": idx in cited_set,\\r?$',
            '\\1"cited": True,',
            ['tests/graph/test_escalation_guard.py'],
        ),
        (
            '[w4] 初始 state：转交被拒原因没有每轮清空',
            BACKEND_ROOT / "app" / "graph" / "state.py",
            '^(\\s+)handoff_rejected_reason="",\\r?$',
            '\\1handoff_rejected_reason="stale",',
            ['tests/graph/test_state_declared_keys_guard.py'],
        ),
        (
            '[w4] AgentState：把载荷字段挪进 schema（载荷型 dict 被误判成 state 更新）',
            BACKEND_ROOT / "app" / "graph" / "state.py",
            '^(\\s+)judgment_tool_suggestion: dict\\r?$',
            '\\1judgment_tool_suggestion: dict\n    judgment_route: str\n    judgment_probs: dict',
            ['tests/graph/test_state_declared_keys_guard.py'],
        ),
        (
            '[w4] 节点索引：源码多出一个带 name 属性的类（它不是图节点）',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^def _agent_class\\(node: str\\) -> type:\\r?$',
            'class _NotAGraphNode:\n    name = "not_a_graph_node"\n\n\ndef _agent_class(node: str) -> type:',
            ['tests/graph/test_state_declared_keys_guard.py'],
        ),
        (
            '[w4] 融合：无产出记录时不再退回静态优先级',
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            '^(\\s+)return select_primary\\(outputs\\)\\r?$',
            '\\1return "", ""',
            ['tests/agents/test_hop_primary_priority_guard.py', "tests/graph/test_fusion_hop_alignment_guard.py"],
        ),
        (
            '[w4] 融合：本跳产出的正文被丢掉',
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            '^(\\s+)for key in reversed\\(hop_keys\\):\\r?\\n\\s+value = outputs\\.get\\(key\\)\\r?\\n\\s+if value:\\r?\\n\\s+return key, value\\r?$',
            '\\1for key in reversed(hop_keys):\n        value = outputs.get(key)\n        if value:\n            return key, ""',
            ['tests/agents/test_hop_primary_priority_guard.py'],
        ),
        (
            '[w4] 融合：主答案读的是错的 state 键（拿不到本跳产出）',
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            # ⚠️ 2026-10-26: 原锚点带着下一行的 `hop = current_hop(state)`,
            #   但那行后新增了 latest_produce_hop 的注释块 ⇒ 锚点命中 0。
            #   `outputs = state.get(...)`(单数) 在 fusion.py 只此一处
            #   (另一处是复数 agent_outputs), 单行锚点即可。
            '^([ \\t]+)outputs = state\\.get\\("agent_outputs"\\) or \\{\\}$',
            '\\1outputs = state.get("agent_outputs_final") or {}',
            ['tests/agents/test_hop_primary_priority_guard.py'],
        ),
        (
            '[w4] 融合：上一跳的声明被并回最终答案（声明出现两次）',
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            '^(\\s+)notices = notices \\+ \\[n for n in extra if n not in notices\\]\\r?$',
            '\\1notices = notices + extra',
            ['tests/agents/test_hop_primary_priority_guard.py'],
        ),
        (
            '[w4] 融合：补充要点没进合并提示词（上一跳的答案被丢掉）',
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            '^(\\s+)supplement_text = "\\\\n\\\\n"\\.join\\(\\r?\\n.*\\r?\\n[ \\t]+\\)\\r?$',
            '\\1supplement_text = ""',
            ['tests/agents/test_hop_primary_priority_guard.py'],
        ),
        (
            '[w4] 员工派单：记录类型混进 dispatch（污染 used_agents）',
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            '^(\\s+)"type": "employee_dispatch",\\r?$',
            '\\1"type": "dispatch",',
            ['tests/test_dispatch_context_guard.py'],
        ),
        (
            '[w4] intent 不一致观测：一致也被报成冲突',
            BACKEND_ROOT / "app" / "graph" / "dispatch_log.py",
            '^(\\s+)if decision == intent_node or decision == "direct":\\r?$',
            '\\1if decision == "direct":',
            ['tests/test_dispatch_context_guard.py'],
        ),
        (
            '[w4] intent 不一致观测：直答豁免的关键字被改（direct 被报成冲突）',
            BACKEND_ROOT / "app" / "graph" / "dispatch_log.py",
            'decision == "direct"',
            'decision == "direct_answer"',
            ['tests/test_dispatch_context_guard.py'],
        ),
        (
            '[w4] intent 不一致观测：intent_node 被写死（静态兜底被误报成冲突）',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^(\\s+)intent_node = INTENT_TO_NODE\\.get\\(intent, "knowledge_agent"\\)\\r?$',
            '\\1intent_node = "knowledge_agent"',
            ['tests/test_dispatch_context_guard.py'],
        ),
        (
            '[w4] 派单上下文：entities 的 None 没被归一成空列表',
            BACKEND_ROOT / "app" / "graph" / "dispatch_log.py",
            '^(\\s+)"intent": state\\.get\\("intent"\\) or "",\\r?\\n\\s+"entities": list\\(entities\\),\\r?$',
            '\\1"intent": state.get("intent") or "",\n        "entities": state.get("entities"),',
            ['tests/test_dispatch_context_guard.py'],
        ),
        (
            '[w4] 派单上下文：entities 与 state 共享同一个列表',
            BACKEND_ROOT / "app" / "graph" / "dispatch_log.py",
            '^(\\s+)"entities": list\\(entities\\),\\r?$',
            '\\1"entities": entities,',
            ['tests/test_dispatch_context_guard.py'],
        ),
        # ── 批次 7-AI: 后端守卫「用例级覆盖」· 动作总线(旁路/出口)(worker w5) ──────────────
        (
            '[w5] 旁路守卫: 知识检索工具直连 MCP 传输层(未登记的绕过)',
            BACKEND_ROOT / "app" / "agents" / "tools" / "registry.py",
            # ⭐ 2026-10-29 批次 8-E: 源码从 `functools.partial` 改成**闭包函数**
            #   (partial ⇒ ToolNode 建不起图 ⇒ HITL 诊断链路从未真正工作过)
            #   ⇒ 锚点跟着搬家: 现在打的是闭包体里那行"真实现调用"。
            #   变异制造的仍是**同一个绕过**(工具直连 MCP 传输层) ⇒ 守卫照样会红。
            #   ⚠️ 锚点用 [ \t]+ 而不是 \s+: 后者能跨行, 捕获到的"缩进"会带上换行。
            r'^([ \t]+)return _search_knowledge_impl\(query, permitted_doc_ids=scope\)\r?$',
            r'\1return call_mcp_tool({}, query, {})',
            ['tests/actions/test_bypass_guard.py'],
        ),
        (
            '[w5] 旁路守卫: 只读检索工具被改成直连传输层(反向用例打红)',
            BACKEND_ROOT / "app" / "agents" / "diagnostic_tools.py",
            # ⭐ 同上: 8-E 把 `functools.partial` 换成闭包 ⇒ 锚点跟着搬家。
            # ⚠️⚠️ 2026-11-23 第三次搬家: 检索证据态注入点(仅 E2E)给闭包加了
            #   `evidence_override=` 参数 ⇒ 调用形状变成
            #   `return _kb_search(query, permitted_doc_ids=scope, evidence_override=...)`
            #   ⇒ 旧锚点命中 0 次 ⇒ 这条变异变成**死锚点**(空操作)
            #   ⇒ 变异清单出现一个洞(当时由 tests/test_mutation_registry_guard.py
            #      与 tests/test_mutation_shard_guard.py 抓到, 两条都红)。
            #   ⇒ 锚点跟着**新形状**再搬一次家; 替换串不变 ⇒ 变异语义不变
            #     (仍然是"只读检索工具直连 MCP 传输层"这同一个绕过)。
            #   ⚠️ 形状再变时必须**同步搬锚点**, 否则又是死锚点
            #     (AGENTS.md §29③: 锚点命中数必须恰好 1; §24: 空操作最隐蔽)。
            r'^([ \t]+)return _kb_search\(query, permitted_doc_ids=scope, evidence_override=evidence_override\)\r?$',
            r'\1return call_mcp_tool({}, query, {})',
            ['tests/actions/test_bypass_guard.py'],
        ),
        (
            '[w5] 旁路守卫: 检索客户端里裸 import MCP SDK(绕过 mcp_client)',
            BACKEND_ROOT / "app" / "retrieval" / "custom_api_client.py",
            "^([ \\t]*)url\\ =\\ config\\.get\\('url'\\)\\r?$",
            "\\1from mcp import ClientSession\n    url = config.get('url')",
            ['tests/actions/test_bypass_guard.py'],
        ),
        (
            '[w5] 旁路守卫: 传输层改名后 canary 里的真绕过认不出来',
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            '^([ \\t]*)async\\ def\\ call_mcp_tool\\(config:\\ dict,\\ tool_name:\\ str,\\ tool_args:\\ dict\\)\\ \\->\\ list\\[dict\\]:\\r?$',
            '\\1async def call_mcp_tool_v2(config: dict, tool_name: str, tool_args: dict) -> list[dict]:',
            ['tests/actions/test_bypass_guard.py'],
        ),
        (
            '[w5] 旁路守卫: MCP 工具的 func 直连传输层(真扫描扫出绕过)',
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            '^([ \\t]*)func=_call,\\r?$',
            '\\1func=_aexecutor,',
            ['tests/actions/test_bypass_guard.py'],
        ),
        (
            '[w5] 出口守卫: 执行器没真正交给 ActionBus(executor= 消失)',
            # ⚠️ 2026-11-06 (8-AI): 锚点从「_call+_acall 连续块」收紧到 _call
            #   单行 —— 8-AI 修 async 真 bug 时在两函数之间插入了
            #   _await_coro_in_new_loop, 连续块被打断 ⇒ 0 命中。破坏一处
            #   executor= 就足以让 AST 出口守卫红, 单行锚点语义不变。
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            r'^([ \t]*)bus\ =\ ActionBus\(executor=lambda\ t,\ a:\ _executor\(t,\ a\)\)\r?$',
            r'\1bus = ActionBus(_executor=lambda t, a: _executor(t, a))',
            ['tests/actions/test_exit_point_guard.py'],
        ),
        (
            '[w5] 出口守卫: API 层出现总线之外的传输层直调',
            BACKEND_ROOT / "app" / "api" / "extensions.py",
            '^([ \\t]*)async\\ def\\ dispatch_query\\(ext,\\ query:\\ str\\)\\ \\->\\ list\\[dict\\]:\\r?$',
            'async def _probe_mcp_transport_directly(econfig: dict) -> list[dict]:\n    from app.retrieval.mcp_client import list_mcp_tools\n    return await list_mcp_tools(econfig or {})\n\n\nasync def dispatch_query(ext, query: str) -> list[dict]:',
            ['tests/actions/test_exit_point_guard.py'],
        ),
        (
            '[w5] 出口守卫: 只读检索通路 search_mcp 被改名(有意豁免的前提没了)',
            BACKEND_ROOT / "app" / "api" / "extensions.py",
            '^([ \\t]*)raw\\ =\\ await\\ search_mcp\\(query,\\ cfg\\)\\r?$',
            '\\1raw = await search_mcp_v2(query, cfg)',
            ['tests/actions/test_exit_point_guard.py'],
        ),
        (
            '[w5] 出口守卫: 员工基类 __call__ 里的 action_scope 绑定被删',
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            '^([ \\t]*)with\\ action_scope\\(action_ctx\\):\\r?$',
            '\\1if True:',
            ['tests/actions/test_exit_point_guard.py'],
        ),
        (
            '[w5] 出口守卫: 派单节点被加上无意义的 action_scope 绑定',
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            '^([ \\t]*)self\\.log\\(f"派单\\ →\\ \\{employee_id\\}\\ \\(\\{reason\\}\\)"\\)\\r?$',
            '\\1from app.actions.bus import ActionContext, action_scope\n        with action_scope(ActionContext(task_id=state.get("task_id") or "", requested_by=state.get("user_id") or "")):\n            self.log(f"派单 → {employee_id} ({reason})")',
            ['tests/actions/test_exit_point_guard.py'],
        ),
        (
            '[w5] 出口守卫: 传输层 list_mcp_tools 改名(守卫名单过期)',
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            '^([ \\t]*)async\\ def\\ list_mcp_tools\\(config:\\ dict\\)\\ \\->\\ list\\[dict\\]:\\r?$',
            '\\1async def list_mcp_tools_v2(config: dict) -> list[dict]:',
            ['tests/actions/test_exit_point_guard.py'],
        ),
        (
            '[w5] 出口守卫: 探针脚本直调传输层(绕过 ActionBus)',
            BACKEND_ROOT / "scripts" / "dev" / "probe_employee_tool_loop.py",
            '^([ \\t]*)\\#\\ \\-\\-\\-\\-\\ 段\\ 1:\\ 名册里\\ finance\\ 绑了哪些\\ server\\ \\-\\-\\-\\-\\r?$',
            '\\1from app.retrieval.mcp_client import call_mcp_tool\n        _direct = call_mcp_tool({}, "list_reimbursements", {})\n# ---- 段 1: 名册里 finance 绑了哪些 server ----',
            ['tests/actions/test_exit_point_guard.py'],
        ),
        (
            '[w5] 答案契约: 边界块里又写了一份「检索不到依据」的规则',
            BACKEND_ROOT / "app" / "agents" / "employee_prompt.py",
            '^([ \\t]*)\\#\\ \\ \\ "检索不到依据时直接说没查到,\\ 不要编造制度条文、金额或时效。"\\r?$',
            '\\1"- 检索不到依据时直接说没查到, 不要编造制度条文、金额或时效。",',
            ['tests/test_answer_contract_single_source_guard.py'],
        ),
        (
            '[w5] 答案契约: 兜底话术唯一副本被改写',
            BACKEND_ROOT / "app" / "agents" / "employee_prompt.py",
            '^([ \\t]*)f"这块我没有查到明确的制度依据,\\ 就不给你一个可能不准的答案了。\\\\n\\\\n"\\r?$',
            '\\1f"这块没有查到明确的制度依据, 就不给你一个可能不准的答案了。\\n\\n"',
            ['tests/test_answer_contract_single_source_guard.py'],
        ),
        (
            '[w5] 答案契约: knowledge agent 不再经 build_answer_prompt 造 prompt',
            BACKEND_ROOT / "app" / "agents" / "knowledge.py",
            '^([ \\t]*)prompt\\ =\\ build_answer_prompt\\(\\r?$',
            '\\1prompt = build_answer_prompt_local(',
            ['tests/test_answer_contract_single_source_guard.py'],
        ),
        (
            '[w5] 答案契约: employees.py 手写「## 上下文信息」标题',
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            '^([ \\t]*)HumanMessage\\(content=f"任务:\\ \\{question\\}\\\\n\\\\n\\{context_section\\(context_text\\)\\}"\\),\\r?$',
            '\\1HumanMessage(content=f"任务: {question}\\n\\n## 上下文信息\\n{context_section(context_text)}"),',
            ['tests/test_answer_contract_single_source_guard.py'],
        ),
        # ── 批次 7-AI: 后端守卫「用例级覆盖」· 检索(编号/引用/重排/元数据)(worker w6) ──────────────
        (
            "[w6] 编号写侧: 空 content 不再跳过 → 渲染不出的编号进了面板",
            BACKEND_ROOT / "app" / "retrieval" / "context_index.py",
            r'^(\s+)if not r\.get\("content"\):\r?$',
            r'\1if False:  # 变异: 空 content 不再跳过',
            ["tests/retrieval/test_context_index_numbering_guard.py"],
        ),
        (
            "[w6] 编号写侧: 去掉 None 兜底 → checkpoint 反序列化的空态直接抛",
            BACKEND_ROOT / "app" / "retrieval" / "context_index.py",
            r"^(\s+)for i, r in enumerate\(results or \[\]\):\r?$",
            r"\1for i, r in enumerate(results):  # 变异: 去掉 None 兜底",
            ["tests/retrieval/test_context_index_numbering_guard.py"],
        ),
        (
            "[w6] 编号唯一真相源: graph_rag 又长出本地 i+1 编号 → 出现第二份实现",
            BACKEND_ROOT / "app" / "retrieval" / "graph_rag.py",
            r"^(\s+)return build_context_text\(results\)\r?$",
            r"""\1return '\n\n'.join(f"[{i+1}] {r.get('content', '')}" for i, r in enumerate(results or []))""",
            ["tests/retrieval/test_context_index_numbering_guard.py"],
        ),
        (
            "[w6] 编号唯一真相源: graph_rag 薄封装不再逐字等价于 context_index",
            BACKEND_ROOT / "app" / "retrieval" / "graph_rag.py",
            r"^(\s+)return build_context_text\(results\)\r?$",
            r'\1return build_context_text(results) + " "  # 变异: 封装多带了一个字符',
            ["tests/retrieval/test_context_index_numbering_guard.py"],
        ),
        (
            "[w6] 引用读侧: 编号正则只认两位以上数字 → 单位数编号解析不到",
            BACKEND_ROOT / "app" / "agents" / "citation.py",
            r'^_CONTEXT_CITATION_RE = re\.compile\(r"\^\\s\*\\\[\(\\d\+\)\\\]", re\.MULTILINE\)\r?$',
            r'_CONTEXT_CITATION_RE = re.compile(r"^\s*\[(\d\d+)\]", re.MULTILINE)  # 变异: 只认两位以上编号',
            ["tests/retrieval/test_context_index_numbering_guard.py"],
        ),
        (
            "[w6] 引用读侧: 来源标签正则多了一个捕获组 → 标签首字被吃掉",
            BACKEND_ROOT / "app" / "agents" / "citation.py",
            r"\(\[\^\)\]\*\)",
            r"(.)([^)]*)",
            ["tests/retrieval/test_context_index_numbering_guard.py"],
        ),
        (
            "[w6] 编号写侧: 空结果的兜底文案被改 → prompt 里不再是可读中文",
            BACKEND_ROOT / "app" / "retrieval" / "context_index.py",
            r'^(\s+)return "未找到相关上下文信息。"\r?$',
            r'\1return "未找到相关内容。"  # 变异: 兜底文案被改',
            ["tests/retrieval/test_context_index_numbering_guard.py"],
        ),
        (
            "[w6] 来源标签: 未知来源回落成空串 → [n] () 看起来像格式坏了",
            BACKEND_ROOT / "app" / "retrieval" / "context_index.py",
            r'^(\s+)return SOURCE_LABELS\.get\(source or "", source or ""\)\r?$',
            r'\1return SOURCE_LABELS.get(source or "", "")  # 变异: 未知来源回落成空串',
            ["tests/retrieval/test_context_index_numbering_guard.py"],
        ),
        (
            "[w6] sources 载荷: 下发编号整体偏移 → 面板的 [n] 对不上答案",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r'^(\s+)"index": idx,\r?$',
            r'\1"index": idx - 1,  # 变异: 编号整体偏移',
            ["tests/test_sources_index_alignment_guard.py"],
        ),
        (
            "[w6] sources 载荷: 回到数组下标编号 → 跳号场景下编号指错人",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r"^(\s+)entries = numbered_entries\(merged\)\r?$",
            r"\1entries = [(i + 1, r) for i, r in enumerate(merged)]  # 变异: 回到数组下标编号",
            ["tests/test_sources_index_alignment_guard.py"],
        ),
        (
            "[w6] sources 载荷: 答案正文优先于 safety 侧车 → 引用优先级倒挂",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r"^(\s+)if not cited and answer:\r?$",
            r"\1if answer:  # 变异: 答案正文优先于侧车",
            ["tests/test_sources_index_alignment_guard.py"],
        ),
        (
            "[w6] sources 载荷: 面板顺序倒序 → 无引用时不再是编号升序",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r"^(\s+)selected\.sort\(\)\r?$",
            r"\1selected.sort(reverse=True)  # 变异: 面板顺序倒序",
            ["tests/test_sources_index_alignment_guard.py"],
        ),
        (
            "[w6] sources 载荷: 没有截断也报隐藏条数 → 用户以为还有没给的证据",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r'^(\s+)"hidden": max\(0, total - len\(sources\)\),\r?$',
            r'\1"hidden": max(1, total - len(sources)),  # 变异: 没截断也报隐藏条数',
            ["tests/test_sources_index_alignment_guard.py"],
        ),
        (
            "[w6] sources 载荷: 空检索结果也报隐藏条数 → 空载荷形状被改",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r'^(\s+)return \{"sources": \[\], "total": 0, "displayed": 0, "hidden": 0\}\r?$',
            r'\1return {"sources": [], "total": 0, "displayed": 0, "hidden": 1}  # 变异: 空载荷也报隐藏条数',
            ["tests/test_sources_index_alignment_guard.py"],
        ),
        (
            "[w6] SSE 引用溯源: 重新引入跨节点累加变量 sources_acc",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r"^(\s+)_last_retrieval: dict = \{\}\r?$",
            r"\1_last_retrieval: dict = {}; sources_acc: list = []  # 变异: 重新引入跨节点累加",
            ["tests/test_sources_index_alignment_guard.py"],
        ),
        (
            "[w6] SSE 引用溯源: _stream_response 不再以 _build_sources_payload( 形态调用",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r"^(\s+)_sources_payload = _build_sources_payload\(\r?$",
            r"\1_sources_payload = _build_sources_payload (  # 变异: 调用形态改变",
            ["tests/test_sources_index_alignment_guard.py"],
        ),
        (
            "[w6] 重排: 未打分候选又拿回 0.0 默认分 → 负分候选被反超",
            BACKEND_ROOT / "app" / "retrieval" / "graph_rag.py",
            r'^( {20})item\.pop\("rerank_score", None\)\r?$',
            r'\1item["rerank_score"] = 0.0  # 变异: 未打分候选拿回 0.0 默认分',
            ["tests/retrieval/test_rerank_negative_score_guard.py"],
        ),
        (
            "[w6] 重排: 全负分被误判成无信号 → 有效判断被当成后端降级",
            BACKEND_ROOT / "app" / "retrieval" / "graph_rag.py",
            r"^(\s+)if not any\(index_map\.values\(\)\):\r?$",
            r"\1if not any(v > 0 for v in index_map.values()):  # 变异: 全负分当无信号",
            ["tests/retrieval/test_rerank_negative_score_guard.py"],
        ),
        (
            "[w6] 重排: 降级路径残留 rerank_score 默认分 → 谎报已精排还带 0.0",
            BACKEND_ROOT / "app" / "retrieval" / "graph_rag.py",
            r'^( {16})item\.pop\("rerank_score", None\)\r?$',
            r'\1item["rerank_score"] = 0.0  # 变异: 降级后残留默认分',
            ["tests/retrieval/test_rerank_negative_score_guard.py"],
        ),
        (
            "[w6] 重排: 源码里又出现 index_map.get(i, 0.0) 默认分形态",
            BACKEND_ROOT / "app" / "retrieval" / "graph_rag.py",
            r"^(\s+)score = index_map\.get\(i\)\r?$",
            r"\1score = index_map.get(i, 0.0)  # 变异: 默认分形态回归",
            ["tests/retrieval/test_rerank_negative_score_guard.py"],
        ),
        (
            "[w6] 元数据摊平: dict/list 也被摊平 → Milvus 动态字段拒收整批 insert",
            BACKEND_ROOT / "app" / "retrieval" / "chroma_store.py",
            r"^(\s+)elif isinstance\(value, \(str, int, float\)\):\r?$",
            r"\1elif isinstance(value, (str, int, float, list, dict)):  # 变异: 非标量也摊平",
            ["tests/test_metadata_filterable_guard.py"],
        ),
        (
            "[w6] Milvus 过滤: 等值条件退化成 like 子串匹配 → 误命中",
            BACKEND_ROOT / "app" / "retrieval" / "chroma_store.py",
            r'^(\s+)clauses\.append\(f"\{key\} == \{_fmt\(cond\)\}"\)\r?$',
            r'\1clauses.append(f"{key} like {_fmt(cond)}")  # 变异: 退化成 like',
            ["tests/test_metadata_filterable_guard.py"],
        ),
        (
            "[w6] Milvus 过滤: $in 列表退化成 like → 权限下推形同虚设",
            BACKEND_ROOT / "app" / "retrieval" / "chroma_store.py",
            r"""^(\s+)clauses\.append\(f'\{key\} in \[\{", "\.join\(_fmt\(v\) for v in vals\)\}\]'\)\r?$""",
            r"""\1clauses.append(f'{key} like [{", ".join(_fmt(v) for v in vals)}]')  # 变异: $in 退化成 like""",
            ["tests/test_metadata_filterable_guard.py"],
        ),
        (
            "[w6] Milvus 过滤: 漏掉 doc_status 这个权限维度 → 该维度等于没过滤",
            BACKEND_ROOT / "app" / "retrieval" / "chroma_store.py",
            r"^(\s+)for key, cond in where\.items\(\):\r?$",
            r'\1for key, cond in [(k, c) for k, c in where.items() if k != "doc_status"]:  # 变异: 漏一个权限维度',
            ["tests/test_metadata_filterable_guard.py"],
        ),
        # ── 批次 7-AI: 后端守卫「用例级覆盖」· 可观测(成本/引用/降级/span)(worker w7) ──────────────
        (
            "[w7] 意图识别整体短路（普通问答不再调 LLM）",
            BACKEND_ROOT / "app" / "agents" / "intent.py",
            "^        if not user_message:$",
            "        if True:  # 变异: 意图识别整体短路, 普通问答不再走 LLM",
            ["tests/graph/test_llm_cost_guard.py"],
        ),
        (
            "[w7] 员工没声明 intent（注册表少一条岗位意图）",
            BACKEND_ROOT / "app" / "domain" / "employees_profiles" / "ops.py",
            "^    \"intent\": \"business\",$",
            "    \"intent\": \"\",  # 变异: 该员工漏声明 intent",
            ["tests/graph/test_llm_cost_guard.py"],
        ),
        (
            "[w7] 员工的 intent 越界（不在 profile 声明的意图集内）",
            BACKEND_ROOT / "app" / "domain" / "employees_profiles" / "researcher.py",
            "^    \"intent\": \"business\",$",
            "    \"intent\": \"research_delivery\",  # 变异: 越界意图",
            ["tests/graph/test_llm_cost_guard.py"],
        ),
        (
            "[w7] 直连置信度闸门失效（低置信也直连）",
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            "^    if confidence < settings\\.SUPERVISOR_DIRECT_MIN_CONFIDENCE:$",
            "    if confidence < 0.0:  # 变异: 低置信不再交给 supervisor",
            ["tests/graph/test_llm_cost_guard.py"],
        ),
        (
            "[w7] 缺置信度当成高置信（缺省宽松）",
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            "^        confidence = float\\(state\\.get\\(\\\"intent_confidence\\\"\\) or 0\\.0\\)$",
            "        confidence = float(state.get(\"intent_confidence\") or 1.0)  # 变异: 缺省宽松",
            ["tests/graph/test_llm_cost_guard.py"],
        ),
        (
            "[w7] knowledge 被声明成可直连",
            BACKEND_ROOT / "app" / "domain" / "profiles" / "it_support.py",
            "^    id=\\\"knowledge\\\",$",
            "    id=\"knowledge\",\n    direct_route=True,  # 变异: knowledge 开了直连",
            ["tests/graph/test_llm_cost_guard.py"],
        ),
        (
            "[w7] 直连总开关失效（关掉也照样直连）",
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            "^    if not settings\\.SUPERVISOR_DIRECT_ROUTE_ENABLED:$",
            "    if False:  # 变异: 回滚开关不再生效",
            ["tests/graph/test_llm_cost_guard.py"],
        ),
        (
            "[w7] 图节点白名单少了 troubleshooting（直连落点未注册）",
            BACKEND_ROOT / "app" / "domain" / "loader.py",
            "^    \\\"troubleshooting\\\",$",
            "    # 变异: \"troubleshooting\" 从图节点白名单里消失",
            ["tests/graph/test_llm_cost_guard.py"],
        ),
        (
            "[w7] 未知引用也被算成可用证据",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^([ \\t]+)unknown \\+= 1\\r?\\n\\1continue\\r?$",
            "\\1unknown += 1",
            ["tests/observability/test_citation_metrics_guard.py"],
        ),
        (
            "[w7] 缺 citations 键时不再返回 None",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^    entries = outputs\\.get\\(\\\"citations\\\"\\)$",
            "    entries = outputs.get(\"citations\", [])",
            ["tests/observability/test_citation_metrics_guard.py"],
        ),
        (
            "[w7] citations 不是 list 时不再返回 None",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "    if not isinstance\\(entries, list\\):\\r?\\n        return None\\r?\\n    cited = 0",
            "    if not isinstance(entries, (list, str)):\n        return None\n    cited = 0",
            ["tests/observability/test_citation_metrics_guard.py"],
        ),
        (
            "[w7] 引用率分母不算幻觉引用",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^            citation_total = citation_cited \\+ citation_unknown$",
            "            citation_total = citation_cited  # 变异: 分母漏掉幻觉引用",
            ["tests/observability/test_citation_metrics_guard.py"],
        ),
        (
            "[w7] 没有引用计数的 span 被当成 1 条幻觉引用",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "COALESCE\\(json_extract\\(meta, '\\$\\.citation_unknown'\\), 0\\)",
            "COALESCE(json_extract(meta, '$.citation_unknown'), 1)",
            ["tests/observability/test_citation_metrics_guard.py"],
        ),
        (
            "[w7] 降级配对记录把阶段与原因写反",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^        paired\\.append\\(\\{\\\"stage\\\": stage, \\\"reason\\\": reason\\}\\)$",
            "        paired.append({\"stage\": reason, \"reason\": stage})  # 变异: 阶段/原因写反",
            ["tests/observability/test_degradation_pairing_guard.py"],
        ),
        (
            "[w7] 扁平降级数组取错字段（不再由配对记录派生）",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^    stages = \\[p\\[\\\"stage\\\"\\] for p in paired if p\\[\\\"stage\\\"\\]\\]$",
            "    stages = [p[\"reason\"] for p in paired if p[\"stage\"]]  # 变异: 取错字段",
            ["tests/observability/test_degradation_pairing_guard.py"],
        ),
        (
            "[w7] 降级 count 数的是 stage 条数而不是记录条数",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^        \\\"degradation_count\\\": len\\(paired\\),$",
            "        \"degradation_count\": len(stages),  # 变异: 少报一次降级",
            ["tests/observability/test_degradation_pairing_guard.py"],
        ),
        (
            "[w7] 没有降级时也写出降级字段",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^    if not paired:$",
            "    if False:  # 变异: 无降级也产出降级字段",
            ["tests/observability/test_degradation_pairing_guard.py"],
        ),
        (
            "[w7] 非 dict 输出不再返回 None（降级摘要）",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "    if not isinstance\\(outputs, dict\\):\\r?\\n        return None\\r?\\n    entries = outputs\\.get\\(\\\"degradations\\\"\\)",
            "    if not isinstance(outputs, dict):\n        return {\"degradation_count\": 0}\n    entries = outputs.get(\"degradations\")",
            ["tests/observability/test_degradation_pairing_guard.py"],
        ),
        (
            "[w7] 熔断器不再跨实例共享",
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            "^    if _LLM_BREAKER is None:$",
            "    if True:  # 变异: 每个实例一份熔断器, 阈值永远达不到",
            ["tests/observability/test_llm_resilience_guard.py"],
        ),
        (
            "[w7] 成功不重置熔断失败计数",
            BACKEND_ROOT / "app" / "utils" / "resilience.py",
            "^            self\\.state = \\\"CLOSED\\\"\\r?\\n        self\\.failures = 0$",
            "            self.state = \"CLOSED\"\n        pass  # 变异: 成功不清零失败计数",
            ["tests/observability/test_llm_resilience_guard.py"],
        ),
        (
            "[w7] 限流闸被摘掉（超额请求照样发出去）",
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            "^    if bucket is not None and not bucket\\.allow\\(\\):$",
            "    if False:  # 变异: 不限流",
            ["tests/observability/test_llm_resilience_guard.py"],
        ),
        (
            "[w7] LLM 调用失败被吞成成功",
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            "^        _record_llm_span\\(node, llm, t0, status=\\\"error\\\", messages=messages, error=exc\\)\\r?\\n        raise$",
            "        _record_llm_span(node, llm, t0, status=\"error\", messages=messages, error=exc)\n        return None  # 变异: 把失败吞成成功",
            ["tests/observability/test_llm_resilience_guard.py"],
        ),
        (
            "[w7] 业务代码绕过 chat_invoke 直接调模型",
            BACKEND_ROOT / "app" / "agents" / "intent.py",
            "^        response = chat_invoke\\(\\r?\\n            get_llm\\(temperature=0\\.0\\), messages, node=\\\"intent_recognition\\\"\\r?\\n        \\)$",
            "        response = get_llm(temperature=0.0).invoke(messages)",
            ["tests/observability/test_llm_resilience_guard.py"],
        ),
        (
            "[w7] 去重判据只看有没有父链（过度去重, 别的节点被抹掉）",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^        parent_info = self\\._chain_node_root\\.get\\(parent_run_id\\) if parent_run_id else None$",
            "        parent_info = self._chain_node_root.get(parent_run_id) if parent_run_id else None\n        if parent_info is not None:\n            parent_info = (parent_info[0], node)",
            ["tests/observability/test_node_span_dedup_guard.py"],
        ),
        (
            "[w7] 顶层节点不再落 span",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^        self\\._open\\[run_id\\] = \\(\\\"node\\\", node, time\\.time\\(\\)\\)$",
            "        pass  # 变异: 顶层节点不落 span",
            ["tests/observability/test_node_span_dedup_guard.py"],
        ),
        (
            "[w7] 节点 span 不再带 span_version（去重前后分不开）",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^SPAN_VERSION = 2$",
            "SPAN_VERSION = 1  # 变异: 版本号不再推进",
            ["tests/observability/test_node_span_dedup_guard.py"],
        ),
        (
            "[w7] 工具 span 被当成节点 span 写",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^        self\\._open\\[run_id\\] = \\(\\\"tool\\\", name or \\\"tool\\\", time\\.time\\(\\)\\)$",
            "        self._open[run_id] = (\"node\", name or \"tool\", time.time())  # 变异: 工具 span 写成节点 span",
            ["tests/observability/test_node_span_dedup_guard.py"],
        ),
        (
            "[w7] trace 保留期挂到任务调度器开关下",
            BACKEND_ROOT / "app" / "main.py",
            "^    if settings\\.TRACE_RETENTION_ENABLED:$",
            "    if settings.TASK_SCHEDULER_ENABLED:  # 变异: 保留期绑到默认关的调度器",
            ["tests/observability/test_trace_retention_guard.py"],
        ),
        (
            "[w7] trace 保留期循环不再是协程",
            BACKEND_ROOT / "app" / "main.py",
            "^async def _trace_retention_loop\\(\\) -> None:\\r?$",
            "def _trace_retention_loop() -> None:\n    \"\"\"变异: 保留期循环不再是协程\"\"\"\n    return None\n\n\nasync def _trace_retention_loop_async() -> None:",
            ["tests/observability/test_trace_retention_guard.py"],
        ),
        (
            "[w7] 保留期单位写错（天当成年 ⇒ 近 7 年的数据全被留下）",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "\\\"DELETE FROM agent_traces WHERE created_at < datetime\\('now', 'localtime', \\?\\)\\\",\\r?\\n\\s+\\(f\\\"-\\{days\\} days\\\",\\),",
            "\"DELETE FROM agent_traces WHERE created_at < datetime('now', 'localtime', ?)\",\n                (f\"-{days} years\",),",
            ["tests/observability/test_trace_retention_guard.py"],
        ),
        (
            "[w7] 保留期窗口方向写反（新数据被删, 超期数据被留）",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "DELETE FROM agent_traces WHERE created_at < datetime",
            "DELETE FROM agent_traces WHERE created_at > datetime",
            ["tests/observability/test_trace_retention_guard.py"],
        ),
        (
            "[w7] 清理路径的自保整段被摘掉（表还没建时直接抛给调用方）",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "\\ \\ \\ \\ try:\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ _ensure_table\\(db_path\\)\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ conn\\ =\\ sqlite3\\.connect\\(db_path\\ or\\ settings\\.SQLITE_PATH\\)\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ try:\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ cur\\ =\\ conn\\.execute\\(\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \"DELETE\\ FROM\\ agent_traces\\ WHERE\\ created_at\\ <\\ datetime\\('now',\\ 'localtime',\\ \\?\\)\",\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\(f\"\\-\\{days\\}\\ days\",\\),\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\)\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ conn\\.commit\\(\\)\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ return\\ cur\\.rowcount\\ or\\ 0\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ finally:\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ conn\\.close\\(\\)\\r?\\n\\ \\ \\ \\ except\\ Exception:\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ \\#\\ 清理失败不该影响服务\\ \\(返回\\ 0\\ =\\ 本轮没删东西\\)\\r?\\n\\ \\ \\ \\ \\ \\ \\ \\ return\\ 0",
            "    conn = sqlite3.connect(db_path or settings.SQLITE_PATH)\n    try:\n        cur = conn.execute(\n            \"DELETE FROM agent_traces WHERE created_at < datetime('now', 'localtime', ?)\",\n            (f\"-{days} days\",),\n        )\n        conn.commit()\n        return cur.rowcount or 0\n    finally:\n        conn.close()",
            ["tests/observability/test_trace_retention_guard.py"],
        ),
        (
            "[w7] 计量壳的\"已计量章\"判不出来（套壳双计）",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "^                if m\\.get\\(_METERED_MARKER\\):$",
            "                if False:  # 变异: 套壳场景判不出已计量",
            ["tests/observability/test_llm_span_coverage_guard.py"],
        ),
        # ── 批次 7-AI: 后端守卫「用例级覆盖」· 测试隔离纪律(worker w8) ──────────────
        (
            "[w8] 配置层在 import 时清掉路径类环境变量",
            # 后果: app.config 在 import 期把 os.environ["SQLITE_PATH"] 抹掉
            #   ⇒ 测试期"setenv 压过 .env"的隔离前提被产品侧单方面推翻;
            #   重新 import 的 app.config 只能读 .env ⇒ 拿回生产路径。
            #   (config.py 里那句"不能全量 load_dotenv"的注释守的正是这条)
            BACKEND_ROOT / "app" / "config.py",
            r"^([ \t]*)_ENV_KV = dotenv_values\(_ENV_PATH\) if _ENV_PATH\.exists\(\) else \{\}$",
            (
                "\\1_ENV_KV = dotenv_values(_ENV_PATH) if _ENV_PATH.exists() else {}\n"
                'os.environ.pop("SQLITE_PATH", None)  # 变异: 配置层把路径类环境变量清掉'
            ),
            ["tests/test_isolation_guard.py"],
        ),
        (
            "[w8] 连接管理器重置时不清路径记忆",
            # 后果: _conn_mgr.reset_for_tests() 不再把 _conn_path 清成 None
            #   ⇒ 它记着"我已在哪个路径建过库" ⇒ 拿到临时路径也认为"建过了",
            #   跳过建表并继续用旧(可能是生产)路径 —— 2026-09-29 污染事故的根因。
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r"^([ \t]+)self\._conn_path = None\r?$",
            r"\1self._conn_path = settings.SQLITE_PATH  # 变异: 重置时不清路径记忆(反而记住当前路径)",
            ["tests/test_isolation_guard.py"],
        ),
        (
            "[w8] 连接管理器重置时把已建表标志设成 True",
            # 后果: reset_for_tests() 把 _initialized 置成 True
            #   ⇒ 首次连接跳过建表 ⇒ 新库没有表 ⇒ 后续写入静默失败。
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r"^([ \t]+)self\._initialized = False\r?$(?=\r?\n\r?\n\r?\n_conn_mgr = _ConnMgr\(\))",
            r"\1self._initialized = True  # 变异: 重置时把已建表标志设成 True(首次连接会跳过建表)",
            ["tests/test_isolation_guard.py"],
        ),
        (
            "[w8] 连接建到了与配置路径脱节的文件上",
            # 后果: _ConnMgr.connect() 连到 <SQLITE_PATH>.work
            #   ⇒ 配置指向的库文件根本不会被建出来 ⇒ "守卫生效"只是配置对象上的
            #   一个字符串, 磁盘上的库落到了别处。
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r"^([ \t]+)conn = sqlite3\.connect\(path\)$",
            r'\1conn = sqlite3.connect(str(path) + ".work")  # 变异: 库文件建在与 settings.SQLITE_PATH 脱节的文件上',
            ["tests/test_isolation_guard.py"],
        ),
        (
            "[w8] 会话写入不提交(临时库里没有记录)",
            # 后果: ensure_conversation() 执行了 INSERT 但不提交 ⇒ 临时库里没有记录
            #   ⇒ "没污染生产库"只是因为**根本没写进去**
            #   ⇒ 该守卫会退化成"永远通过"的假绿(用例自己的第二句断言在防这件事)。
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            # ⚠️ 2026-10-31 批次 8-V: 前瞻跟着产品代码的形态走 ——
            #   8-V 在 ensure_conversation 与 save_message 之间插了两个函数
            #   (conversation_exists / persist_turn) ⇒ 原来那个前瞻
            #   "def save_message" 不再紧跟其后 ⇒ 锚点命中 0 次(静默失效)。
            #   ⇒ 前瞻改成**当前真正的后继** (conversation_exists),
            #     目标(ensure_conversation 的那次提交)与意图一字未改。
            r"^([ \t]+)conn\.commit\(\)(?=\r?\n    finally:\r?\n        conn\.close\(\)\r?\n\r?\n\r?\ndef conversation_exists)",
            r"\1pass  # 变异: 会话写入不提交(临时库里没有记录)",
            ["tests/test_isolation_guard.py"],
        ),
        (
            "[w8] E2E 权威路径字段被写成空值",
            # 后果: e2e_server 命名空间里 sqlite_path=None
            #   ⇒ 字段名还在, 但用例拿到的是 None ⇒ "只查字段名"的守卫全绿,
            #   用例却拿不到真路径(守卫自己的注释里记了这个坑)。
            BACKEND_ROOT / "tests_e2e" / "conftest.py",
            r"^([ \t]+)sqlite_path=str\(sqlite_path\),$",
            r"\1sqlite_path=None,  # 变异: 权威路径字段被写成空值(字段名在但拿不到真路径)",
            ["tests/test_e2e_path_isolation_guard.py"],
        ),
        (
            "[w8] E2E 命名空间暴露的变量与 env 注入的不是同一个",
            # 后果: 子进程 env 注入 BM25_INDEX_PATH=str(bm25_index),
            #   命名空间却暴露 str(sqlite_path) ⇒ 两边各自漂移 ⇒
            #   测试进程与被测进程指向不同的文件, 且"看起来都正常"。
            BACKEND_ROOT / "tests_e2e" / "conftest.py",
            r"^([ \t]+)bm25_index_path=str\(bm25_index\),$",
            r"\1bm25_index_path=str(sqlite_path),  # 变异: 命名空间暴露的是另一个变量(env 与暴露值不再同源)",
            ["tests/test_e2e_path_isolation_guard.py"],
        ),
        (
            "[w8] E2E 模型目录被硬编码到旧数据路径",
            # 后果: E2E 把真实模型目录钉死在迁移前的旧副本上
            #   ⇒ 那块盘每 16 秒复位一次 ⇒ 读它表现为"永不返回"而不是抛异常
            #   ⇒ 首跑实测冻住 42 分钟(AGENTS.md 存储层事故那一族)。
            BACKEND_ROOT / "tests_e2e" / "conftest.py",
            r'^([ \t]+)real = Path\(root\) / "models"$',
            r'\1real = Path("C:/vrstaff-data/models")  # 变异: 模型目录被硬编码到迁移前的旧副本路径',
            ["tests/test_e2e_path_isolation_guard.py"],
        ),
        (
            "[w8] 加载闸门守卫直接调用真加载器",
            # 后果: 加载闸门守卫里出现 ec._load_embedder() 的**直接调用**
            #   ⇒ 绕过替身 ⇒ 真去读 ~2GB 权重 ⇒ 成本从 12.2s 退回 65.5s,
            #   且成本变得依赖本机有没有装权重。
            # ⚠️ 用 lambda 包一层是刻意的: 直接写 ec._load_embedder() 会在
            #   import 期真去加载权重(探针跑轮会挂), 而静态守卫只看 AST。
            BACKEND_ROOT / "tests" / "test_model_preload_gate_guard.py",
            r"^([ \t]+)monkey_calls = ec\._load_embedder$",
            r"\1monkey_calls = (lambda: ec._load_embedder())  # 变异: 直接调用真加载器(绕过替身 ⇒ 真读权重)",
            ["tests/test_no_real_model_weights_in_tests_guard.py"],
        ),
        (
            "[w8] enable_wal 只假装切过(PRAGMA 根本没执行)",
            # 后果: enable_wal 不再执行 PRAGMA journal_mode=WAL, 直接把读取结果
            #   伪造成 ("wal",) ⇒ 返回 True、日志说"WAL 已开启", 而库仍是
            #   rollback 模式 ⇒ 并发问题原封不动(模块自己的注释: 不靠"调了就行")。
            BACKEND_ROOT / "app" / "utils" / "sqlite_util.py",
            r'^([ \t]+)row = conn\.execute\("PRAGMA journal_mode=WAL"\)\.fetchone\(\)$',
            r'\1row = ("wal",)  # 变异: 只假装切过(PRAGMA 根本没执行 ⇒ 库仍是 rollback 模式)',
            ["tests/test_sqlite_wal_guard.py"],
        ),
        (
            "[w8] enable_wal 对已处于 WAL 的库直接跳过(第二次调用返回 False)",
            # 后果: 库里已经是 WAL 时, enable_wal 返回 False
            #   ⇒ 启动路径被调多次时第二次就"失败" ⇒ 用例里那条"重复切不能炸"
            #   的契约破掉(本条变异只打红该用例, 是四条 WAL 变异里最"专"的一条)。
            BACKEND_ROOT / "app" / "utils" / "sqlite_util.py",
            r'^([ \t]+)row = conn\.execute\("PRAGMA journal_mode=WAL"\)\.fetchone\(\)$',
            (
                '\\1row = conn.execute("PRAGMA journal_mode=WAL").fetchone() '
                'if conn.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal" '
                'else ("delete",)  # 变异: 已经处于 WAL 时就跳过(第二次调用返回 False)'
            ),
            ["tests/test_sqlite_wal_guard.py"],
        ),
        (
            "[w8] enable_wal 在库路径不可用时谎报成功",
            # 后果: 父目录建不出来(路径其实是个文件)时, enable_wal 返回 True
            #   ⇒ 日志说"WAL 已开启"而并发问题原封不动 —— 那比不切更糟,
            #   因为它让人以为问题已经解决。
            BACKEND_ROOT / "app" / "utils" / "sqlite_util.py",
            (
                r"^([ \t]+)return False"
                r"(?=\r?\n\r?\n    try:\r?\n        conn = sqlite3\.connect\(str\(path\), "
                r"timeout=BUSY_TIMEOUT_MS / 1000\))"
            ),
            r"\1return True  # 变异: 切不了也假装成功(谎报 WAL 已开启)",
            ["tests/test_sqlite_wal_guard.py"],
        ),
        (
            "[w8] enable_wal 切完 WAL 又切回 DELETE(持久属性被抹掉)",
            # 后果: 切完 WAL 立刻又切回 DELETE ⇒ journal_mode 的**持久属性**被抹掉
            #   ⇒ 库并没有真的进入 WAL ⇒ "读不阻塞写"这个收益根本没兑现。
            BACKEND_ROOT / "app" / "utils" / "sqlite_util.py",
            r'^([ \t]+)row = conn\.execute\("PRAGMA journal_mode=WAL"\)\.fetchone\(\)$',
            (
                '\\1row = conn.execute("PRAGMA journal_mode=WAL").fetchone(); '
                'conn.execute("PRAGMA journal_mode=DELETE")  # 变异: 切完 WAL 又切回 DELETE'
            ),
            ["tests/test_sqlite_wal_guard.py"],
        ),
        (
            "[w8] enable_runtime_wal 只覆盖主库(漏掉 checkpoint 库)",
            # 后果: enable_runtime_wal 只给 SQLITE_PATH 开 WAL, 漏掉 CHECKPOINT_DB_PATH
            #   ⇒ checkpoint 库每一步图执行都写, 恰恰是最需要 WAL 的那个
            #   ⇒ 单测全绿、生产照旧(接线类缺陷的典型形态)。
            BACKEND_ROOT / "app" / "utils" / "sqlite_util.py",
            r"^([ \t]+)for db_path in \(settings\.SQLITE_PATH, settings\.CHECKPOINT_DB_PATH\):$",
            r"\1for db_path in (settings.SQLITE_PATH,):  # 变异: 只覆盖主库(checkpoint 库被漏掉)",
            ["tests/test_sqlite_wal_guard.py"],
        ),
        # ── 批次 7-AI: 后端守卫「用例级覆盖」· CI预算/需求戳/模型加载(worker w9) ──────────────
        (
            "[w9] CI 预算守卫：真 ci.yml 的条数声明变旧",
            BACKEND_ROOT.parent / ".github" / "workflows" / "ci.yml",
            r"(?<=@budget entries: )\d+",
            r"1",
            ["tests/test_ci_timeout_budget_guard.py"],
        ),
        (
            "[w9] CI 预算守卫：注册表条数与预算块不符时不再报错",
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r"^    if entries != declared:$",
            r"    if False:  # mutation: stale entry count no longer reported",
            ["tests/test_ci_timeout_budget_guard.py"],
        ),
        (
            "[w9] CI 预算守卫：分片上限不再按最慢那一片算",
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r'^        need = max\(row\["required_minutes"\] for row in per_shard\)$',
            r'        need = sum(row["required_minutes"] for row in per_shard)'
            r"  # mutation: slowest shard no longer used",
            ["tests/test_ci_timeout_budget_guard.py"],
        ),
        (
            "[w9] CI 预算守卫：实测分片条数与片数不符时不再报错",
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r"^        if shard_seconds and len\(shard_seconds\) != shards:$",
            r"        if False:  # mutation: shard_seconds count mismatch no longer reported",
            ["tests/test_ci_timeout_budget_guard.py"],
        ),
        (
            "[w9] CI 预算守卫：注册表条数多算一条",
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r"^    return max\(len\(node\.elts\) for _lineno, node in hits\)$",
            r"    return max(len(node.elts) for _lineno, node in hits) + 1"
            r"  # mutation: count off by one",
            ["tests/test_ci_timeout_budget_guard.py"],
        ),
        (
            "[w9] CI 预算守卫：清单不是字面量列表时不再 fail-closed",
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r"^                if not isinstance\(node\.value, ast\.List\):\r?\n"
            r"                    raise ValueError\((?:\r?\n[ \t]+[^\r\n]*){3}\r?\n[ \t]+\)$",
            "                if not isinstance(node.value, ast.List):\n"
            "                    # mutation: non-literal list no longer fails closed\n"
            "                    return 0",
            ["tests/test_ci_timeout_budget_guard.py"],
        ),
        (
            "[w9] CI 预算回填：实测记录读不到时不再 fail-closed",
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r"^        else None$",
            r"        else 0.0  # mutation: missing measurement record no longer fails closed",
            ["tests/test_ci_timeout_budget_backfill_guard.py"],
        ),
        (
            "[w9] CI 预算回填：仓库里 ci.yml 的基线低于最近一次实测",
            BACKEND_ROOT.parent / ".github" / "workflows" / "ci.yml",
            r"(?<=@budget baseline_seconds: )\d+(?:\.\d+)?",
            r"1",
            ["tests/test_ci_timeout_budget_backfill_guard.py"],
        ),
        (
            "[w9] CI 预算回填：--artifact 口子被架空",
            BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py",
            r"^        return check\(Path\(args\.ci\), artifact_path=Path\(args\.artifact\)\)$",
            r"        return check(Path(args.ci))  # mutation: --artifact escape hatch bypassed",
            ["tests/test_ci_timeout_budget_backfill_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：指纹不再是内容的纯函数",
            BACKEND_ROOT / "scripts" / "dev" / "check_requirements.py",
            r"^    return hashlib\.sha256\(Path\(requirements_path\)\.read_bytes\(\)\)"
            r"\.hexdigest\(\)$",
            r'    return hashlib.sha256(Path(requirements_path).read_bytes()'
            r' + str(__import__("time").perf_counter_ns()).encode()).hexdigest()'
            r"  # mutation: fingerprint is no longer a pure function of content",
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：指纹只算路径不算内容",
            BACKEND_ROOT / "scripts" / "dev" / "check_requirements.py",
            r"(?<=hashlib\.sha256\()Path\(requirements_path\)\.read_bytes\(\)",
            r"str(requirements_path).encode()",
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：指纹忽略注释行",
            BACKEND_ROOT / "scripts" / "dev" / "check_requirements.py",
            r"(?<=    return hashlib\.sha256\()Path\(requirements_path\)\.read_bytes\(\)",
            r'"".join(l for l in Path(requirements_path).read_text(encoding="utf-8")'
            r'.splitlines(True) if not l.lstrip().startswith("#")).encode()',
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：没有安装戳时不再判未就绪",
            BACKEND_ROOT / "scripts" / "dev" / "check_requirements.py",
            r"^    if not stamp:$",
            r"    if False:  # mutation: missing stamp no longer reported",
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：冒烟检查永远失败",
            BACKEND_ROOT / "scripts" / "dev" / "check_requirements.py",
            r"^    if missing:$",
            r"    if True:  # mutation: smoke check always fails",
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：冒烟检查找不到的包不再上报",
            BACKEND_ROOT / "scripts" / "dev" / "check_requirements.py",
            r"^                missing\.append\(name\)$",
            r"                pass  # mutation: missing package no longer reported",
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：清单文件不存在时不再判未就绪",
            BACKEND_ROOT / "scripts" / "dev" / "check_requirements.py",
            r"^    if not req\.exists\(\):$",
            r"    if False:  # mutation: missing requirements file no longer reported",
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：退出码 0/1 反了",
            BACKEND_ROOT / "scripts" / "dev" / "check_requirements.py",
            r"^    return 0 if ok else 1$",
            r"    return 1 if ok else 0  # mutation: exit codes swapped",
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：写出来的安装戳被截断",
            BACKEND_ROOT / "scripts" / "dev" / "check_requirements.py",
            r'^    target\.write_text\(fingerprint\(requirements_path\) \+ "\\n",'
            r' encoding="utf-8"\)$',
            r'    target.write_text(fingerprint(requirements_path)[:16] + "\n",'
            r' encoding="utf-8")  # mutation: stamp truncated',
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：start.sh 不再指向戳判据脚本",
            BACKEND_ROOT.parent / "start.sh",
            r"^([ \t]*)CHECK_REQ_WIN=.*check_requirements\.py",
            r'\1CHECK_REQ_WIN=""  # mutation: dependency stamp checker no longer referenced',
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：start.sh 装完不再写安装戳",
            BACKEND_ROOT.parent / "start.sh",
            r"--write-stamp",
            r"--no-stamp",
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 依赖戳守卫：start.sh 退回旧的脆弱判据",
            BACKEND_ROOT.parent / "start.sh",
            r"check_requirements\.py",
            r"check_requirements_v2.py",
            ["tests/test_requirements_stamp_guard.py"],
        ),
        (
            "[w9] 文档数字守卫：文档里的意图黄金集条数与权威 JSON 不符",
            BACKEND_ROOT.parent / "docs" / "interview" / "README.md",
            r"48(?= 条意图黄金集)",
            r"9",
            ["tests/test_docs_interview_numbers_guard.py"],
        ),
        (
            "[w9] 文档数字守卫：文档里的后端测试条数自相矛盾",
            BACKEND_ROOT.parent / "docs" / "interview" / "README.md",
            r"(?<=4\. \*\*数字\*\*: )2600",
            r"300",
            ["tests/test_docs_interview_numbers_guard.py"],
        ),
        (
            "[w9] 文档数字守卫：文档里的前端测试条数吹大了",
            BACKEND_ROOT.parent / "docs" / "interview" / "README.md",
            r"300(?=\+ 条前端测试)",
            r"2600",
            ["tests/test_docs_interview_numbers_guard.py"],
        ),
        (
            "[w9] 加载闸门守卫：请求路径绕过单例缓存",
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r"^    return _get_embedder\(\)$",
            r"    return _get_embedder.__wrapped__()  # mutation: request path bypasses the singleton",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "[w9] 加载闸门守卫：单例缓存被关掉",
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r"@lru_cache\(maxsize=1\)(?=\r?\ndef _get_embedder\(\):)",
            r"@lru_cache(maxsize=0)  # mutation: singleton cache disabled",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "[w9] 加载闸门守卫：策略永远不报\"有路可加载\"",
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r'^        "any_path": bool\(settings\.MODEL_PRELOAD_ENABLED'
            r" or settings\.MODEL_LOAD_ON_REQUEST\),$",
            r'        "any_path": False,  # mutation: policy never reports a usable load path',
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "[w9] 加载闸门守卫：逃生舱不再被认",
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r"^    if settings\.MODEL_LOAD_ON_REQUEST:$",
            r"    if False:  # mutation: escape hatch no longer honored",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "[w9] 加载闸门守卫：出厂默认不再开预加载",
            BACKEND_ROOT / "app" / "config.py",
            r"^    MODEL_PRELOAD_ENABLED: bool = True$",
            r"    MODEL_PRELOAD_ENABLED: bool = False  # mutation: preload default off",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "[w9] 加载闸门守卫：带闸门的公开入口被改名",
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r"^def request_embedder\(\):$",
            r"def _request_embedder():  # mutation: public entry point renamed away",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "[w9] 加载闸门守卫：健康检查又把模型加载起来了",
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r'^    return preload_state\(\)\["embedder"\] == PRELOAD_READY$',
            r"    return _get_embedder() is not None  # mutation: health check loads models again",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "[w9] 模型本地加载守卫：重排被禁用时预热谎称可用",
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r'^            status\["rerank_ok"\] = False$',
            r'            status["rerank_ok"] = True  # mutation: disabled rerank reported as ready',
            ["tests/test_model_local_load_guard.py"],
        ),
        (
            "[w9] 模型本地加载守卫：重排出厂默认被关掉",
            BACKEND_ROOT / "app" / "config.py",
            r"^    RERANK_ENABLED: bool = True$",
            r"    RERANK_ENABLED: bool = False  # mutation: rerank default off",
            ["tests/test_model_local_load_guard.py"],
        ),
        (
            "[w9] usage 开关守卫：LLM_INCLUDE_USAGE 又是死配置",
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"^    if not settings\.LLM_INCLUDE_USAGE:$",
            r"    if False:  # mutation: LLM_INCLUDE_USAGE is dead config again",
            ["tests/test_llm_usage_switch_guard.py"],
        ),
        (
            "[w9] usage 开关守卫：开关不再影响客户端",
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r'^    include_usage = _usage_request_enabled\(\) and cfg\.protocol != "anthropic"$',
            r"    include_usage = True  # mutation: switch no longer reaches the client",
            ["tests/test_llm_usage_switch_guard.py"],
        ),
        (
            "[w9] usage 开关守卫：400 类错误的状态码不再被读",
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"^        status = int\(status\) if status is not None else None$",
            r"        status = None  # mutation: status code no longer read",
            ["tests/test_llm_usage_switch_guard.py"],
        ),
        (
            "[w9] usage 开关守卫：光秃秃的 400 也被当成端点拒绝 usage",
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r'^        kw in text for kw in \("invalid", "unrecognized", "unsupported",'
            r' "not supported"\)$',
            r'        kw in text for kw in ("400",)'
            r"  # mutation: bare 400 treated as usage rejection",
            ["tests/test_llm_usage_switch_guard.py"],
        ),
        (
            "[w9] usage 开关守卫：自验证通过后也不再永久降级",
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"^            _USAGE_UNSUPPORTED = True$",
            r"            _USAGE_UNSUPPORTED = False  # mutation: no permanent downgrade",
            ["tests/test_llm_usage_switch_guard.py"],
        ),
        (
            "[w9] usage 开关守卫：降级后下一次调用仍然请求 usage",
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r'^    if _USAGE_UNSUPPORTED and getattr\(llm, "stream_usage", False\):$',
            r"    if False:  # mutation: downgraded instance still requests usage",
            ["tests/test_llm_usage_switch_guard.py"],
        ),
        # ── 批次 7-AI: 后端守卫「用例级覆盖」· 节点注册/健康/日志/导入/状态(worker w10) ──────────────
        (
            '[w10] 节点注册表：注册表里的节点必须在 loader.GRAPH_NODES 白名单里',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^    \\"general_conversation\\": GeneralConversationAgent,\\r?$',
            '    "general_conversation": GeneralConversationAgent, "knowledge_agent_alias": KnowledgeAgent,',
            ['tests/test_node_registry_guard.py'],
        ),
        (
            '[w10] 节点注册表：profile 声明的业务节点必须在注册表里',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^    \\"claim_agent\\": ClaimAgent,\\r?\\n',
            '',
            ['tests/test_node_registry_guard.py'],
        ),
        (
            '[w10] 节点注册表：建出来的图必须真的包含注册表的每个节点',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^        workflow\\.add_node\\(_node, _agent_class\\(_node\\)\\(\\)\\)\\r?$',
            '        if _node != "general_conversation": workflow.add_node(_node, _agent_class(_node)())',
            ['tests/test_node_registry_guard.py'],
        ),
        (
            '[w10] 红线：每个业务节点都必须收敛到安全合规层',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^            workflow\\.add_edge\\(_node, \\"safety_compliance\\"\\)\\r?$',
            '            workflow.add_edge(_node, "answer_fusion")',
            ['tests/test_node_registry_guard.py'],
        ),
        (
            '[w10] 红线：诊断门之后必须回到安全合规层',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^    workflow\\.add_edge\\(\\"diagnostic_gate\\", \\"safety_compliance\\"\\)\\r?$',
            '    workflow.add_edge("diagnostic_gate", "answer_fusion")',
            ['tests/test_node_registry_guard.py'],
        ),
        (
            '[w10] 启动期自检：profile 声明了未注册的业务节点必须报错',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^    missing = profile_nodes - registered\\r?$',
            '    missing = set()',
            ['tests/test_node_registry_guard.py'],
        ),
        (
            '[w10] 启动期自检：注册表节点不在 GRAPH_NODES 白名单必须报错',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^    not_whitelisted = registered - set\\(GRAPH_NODES\\)\\r?$',
            '    not_whitelisted = set()',
            ['tests/test_node_registry_guard.py'],
        ),
        (
            '[w10] 启动期自检：流式白名单里的节点没进注册表必须报错',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^    stream_missing = set\\(_PROFILE\\.answer_stream_nodes\\) - registered\\r?$',
            '    stream_missing = set()',
            ['tests/test_node_registry_guard.py'],
        ),
        (
            '[w10] 启动期自检：三方一致时不得报错',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^    errors: list\\[str\\] = \\[\\]\\r?$',
            '    errors: list[str] = ["forced inconsistency"]',
            ['tests/test_node_registry_guard.py'],
        ),
        (
            '[w10] 业务节点不得在 add_node 调用里被写死',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^    workflow\\.add_node\\(\\"supervisor\\", SupervisorAgent\\(\\)\\)\\r?$',
            '    workflow.add_node("supervisor", SupervisorAgent()); workflow.add_node("knowledge_agent", KnowledgeAgent())',
            ['tests/test_node_registry_guard.py'],
        ),
        (
            '[w10] 业务节点名不得以字面量形式散落在注册表之外',
            BACKEND_ROOT / "app" / "graph" / "supervisor.py",
            '^_BUSINESS_AGENT_CLASSES: dict\\[str, type\\] = \\{\\r?\\n    \\"knowledge_agent\\": KnowledgeAgent,\\r?\\n    \\"business_agent\\": BusinessAgent,\\r?\\n    \\"troubleshooting\\": TroubleshootingAgent,\\r?\\n    \\"claim_agent\\": ClaimAgent,\\r?\\n    \\"general_conversation\\": GeneralConversationAgent,\\r?\\n\\}$',
            '_BUSINESS_AGENT_CLASSES: dict[str, type] = dict({\n    "knowledge_agent": KnowledgeAgent,\n    "business_agent": BusinessAgent,\n    "troubleshooting": TroubleshootingAgent,\n    "claim_agent": ClaimAgent,\n    "general_conversation": GeneralConversationAgent,\n})',
            ['tests/test_node_registry_guard.py'],
        ),
        (
            '[w10] 健康语义：存活探针必须恒 200(依赖全挂也算活着)',
            BACKEND_ROOT / "app" / "main.py",
            '^    return \\{\\"status\\": \\"alive\\"\\}\\r?$',
            '    return Response(status_code=503, content=b\'{"status": "alive"}\', media_type="application/json")',
            ['tests/test_health_semantics_guard.py'],
        ),
        (
            '[w10] 健康语义：降级时 body 结构不许变(必须仍带 llm 字段)',
            BACKEND_ROOT / "app" / "main.py",
            '^        \\"llm\\": llm_status,\\r?$',
            '        "llm_status": llm_status,',
            ['tests/test_health_semantics_guard.py'],
        ),
        (
            '[w10] compose：四个服务必须都在(neo4j/milvus/backend/frontend)',
            BACKEND_ROOT.parent / "docker" / "docker-compose.yml",
            '^  frontend:\\r?$',
            '  frontend_ui:',
            ['tests/test_health_semantics_guard.py'],
        ),
        (
            '[w10] compose：前端必须有 healthcheck',
            BACKEND_ROOT.parent / "docker" / "docker-compose.yml",
            '^    healthcheck:\\r?\\n      test: \\[\\"CMD\\", \\"wget\\"[^\\n]*\\r?\\n      interval: 15s\\r?\\n      timeout: 5s\\r?\\n      retries: 5\\r?\\n      start_period: 30s\\r?\\n',
            '',
            ['tests/test_health_semantics_guard.py'],
        ),
        (
            '[w10] start.sh：就绪判据必须用 wait_backend_ready/http_code 两个助手',
            BACKEND_ROOT.parent / "start.sh",
            '^http_code\\(\\) \\{\\r?$',
            'http_code_v2() {',
            ['tests/test_health_semantics_guard.py'],
        ),
        (
            '[w10] start.sh：后端就绪不得再用只看 curl 退出码的 wait_http',
            BACKEND_ROOT.parent / "start.sh",
            '^(\\s*)wait_backend_ready \\"http://localhost:\\$BACKEND_PORT/api/health\\" 60 \\|\\| rc=\\$\\?\\r?$',
            '\\1wait_http "http://localhost:$BACKEND_PORT/api/health" 60 || rc=$?',
            ['tests/test_health_semantics_guard.py'],
        ),
        (
            '[w10] start.sh：status 必须把依赖降级单独显示出来',
            BACKEND_ROOT.parent / "start.sh",
            '运行中（依赖降级！）',
            '运行中（依赖异常！）',
            ['tests/test_health_semantics_guard.py'],
        ),
        (
            '[w10] start.sh：健康后端必须判就绪(退出码 0)',
            BACKEND_ROOT.parent / "start.sh",
            '^([ \\t]+)\\*\'\\"status\\":\\"healthy\\"\'\\*\\) return 0 ;;\\r?$',
            '\\1*\'"status":"healthy"\'*) return 2 ;;',
            ['tests/test_health_semantics_guard.py'],
        ),
        (
            '[w10] start.sh：连不上必须超时退出(退出码 1)而不是当成降级',
            BACKEND_ROOT.parent / "start.sh",
            '^([ \\t]+)elif \\[ \\"\\$code\\" = \\"503\\" \\]; then\\r?$',
            '\\1elif [ "$code" != "200" ]; then',
            ['tests/test_health_semantics_guard.py'],
        ),
        (
            '[w10] 日志接线：stdlib 的 INFO 日志必须真的被输出',
            BACKEND_ROOT / "app" / "utils" / "logging_config.py",
            '^    handler\\.setLevel\\(numeric\\)\\r?$',
            '    handler.setLevel(logging.WARNING)',
            ['tests/test_logging_wiring_guard.py'],
        ),
        (
            '[w10] 日志接线：装我们的 handler 不得拔掉 root 上别人的 handler',
            BACKEND_ROOT / "app" / "utils" / "logging_config.py",
            '^([ \\t]+)if getattr\\(existing, ROOT_HANDLER_MARKER, False\\):\\r?$',
            '\\1if True:',
            ['tests/test_logging_wiring_guard.py'],
        ),
        (
            '[w10] 日志接线：重复安装必须幂等(不得产生重复输出)',
            BACKEND_ROOT / "app" / "utils" / "logging_config.py",
            '^([ \\t]+)root\\.removeHandler\\(existing\\)\\r?$',
            '\\1pass',
            ['tests/test_logging_wiring_guard.py'],
        ),
        (
            '[w10] 日志接线：中间件必须把请求头带来的 trace_id 送到业务代码',
            BACKEND_ROOT / "app" / "utils" / "logging_config.py",
            '^([ \\t]+)trace_id = incoming or f\\"req_\\{uuid\\.uuid4\\(\\)\\.hex\\[:16\\]\\}\\"\\r?$',
            '\\1trace_id = f"req_{uuid.uuid4().hex[:16]}"',
            ['tests/test_logging_wiring_guard.py'],
        ),
        (
            '[w10] 日志接线：没有请求头时必须生成 req_ 前缀的 trace_id',
            BACKEND_ROOT / "app" / "utils" / "logging_config.py",
            '^([ \\t]+)trace_id = incoming or f\\"req_\\{uuid\\.uuid4\\(\\)\\.hex\\[:16\\]\\}\\"\\r?$',
            '\\1trace_id = incoming or f"trc_{uuid.uuid4().hex[:16]}"',
            ['tests/test_logging_wiring_guard.py'],
        ),
        (
            '[w10] chat.py：模块级必须有 import logging',
            BACKEND_ROOT / "app" / "api" / "chat.py",
            '^import logging\\r?\\n',
            '',
            ['tests/test_chat_stream_logging_guard.py'],
        ),
        (
            '[w10] chat.py：函数体内不得再写 import logging(UnboundLocalError 陷阱)',
            BACKEND_ROOT / "app" / "api" / "chat.py",
            '^([ \\t]+)if history is None:\\r?\\n[ \\t]+history = \\[\\]\\r?$',
            '\\1import logging\n    if history is None:\n        history = []',
            ['tests/test_chat_stream_logging_guard.py'],
        ),
        (
            '[w10] chat.py：_stream_response 必须存在(改名后哨兵不得空转)',
            BACKEND_ROOT / "app" / "api" / "chat.py",
            '^async def _stream_response\\(\\r?$',
            'async def _stream_response_v2(',
            ['tests/test_chat_stream_logging_guard.py'],
        ),
        (
            '[w10] BM25 重建：正常路径必须真的把索引写回磁盘',
            BACKEND_ROOT / "app" / "ingestion" / "ingest.py",
            '^    index\\.save\\(settings\\.BM25_INDEX_PATH\\)\\r?$',
            '    pass  # 变异: 跳过保存',
            ['tests/test_ingest_bm25_rebuild_guard.py'],
        ),
        (
            '[w10] BM25 重建：一路成功一路失败时仍要用已读到的部分重建',
            BACKEND_ROOT / "app" / "ingestion" / "ingest.py",
            '^    index\\.build\\(entries\\)\\r?$',
            '    index.build(entries[:0])',
            ['tests/test_ingest_bm25_rebuild_guard.py'],
        ),
        (
            '[w10] BM25 重建：重建后必须清掉进程内缓存',
            BACKEND_ROOT / "app" / "ingestion" / "ingest.py",
            '^    invalidate_bm25_cache\\(\\)\\r?$',
            '    from app.retrieval import bm25 as _bm25_cache_mod; _bm25_cache_mod.get_bm25()',
            ['tests/test_ingest_bm25_rebuild_guard.py'],
        ),
        (
            '[w10] BM25 缓存失效：invalidate_bm25_cache 必须把单例清成 None',
            BACKEND_ROOT / "app" / "retrieval" / "bm25.py",
            '^    _bm25_index = None\\r?$',
            '    _bm25_index = BM25Index()',
            ['tests/test_ingest_bm25_rebuild_guard.py'],
        ),
        (
            '[w10] BM25 重建：产物回读校验失败必须报 ERROR',
            BACKEND_ROOT / "app" / "ingestion" / "ingest.py",
            '^([ \\t]+)\\"\\[ingest\\] BM25 重建回读校验失败: 索引可加载但 ids 为空 \\(%d 条写入\\)。\\"\\r?$',
            '\\1"[ingest] BM25 重建回读校验异常: 索引可加载但 ids 为空 (%d 条写入)。"',
            ['tests/test_ingest_bm25_rebuild_guard.py'],
        ),
        (
            '[w10] BM25 重建：重建路径必须用 logger 而不是 print',
            BACKEND_ROOT / "app" / "ingestion" / "ingest.py",
            '^    store = get_chroma_store\\(\\)\\r?$',
            '    print("BM25 rebuild start"); store = get_chroma_store()',
            ['tests/test_ingest_bm25_rebuild_guard.py'],
        ),
        (
            '[w10] 抽取：部分块失败不得丢掉成功块的产出',
            BACKEND_ROOT / "app" / "ingestion" / "extractor.py",
            '^([ \\t]+)failed_count \\+= 1\\r?$',
            '\\1failed_count += 1; return {"entities": [], "relations": []}',
            ['tests/test_extraction_failure_status_guard.py'],
        ),
        (
            '[w10] 抽取：extract_from_chunk 的公共契约(失败返回空结构、不抛)不许变',
            BACKEND_ROOT / "app" / "ingestion" / "extractor.py",
            '^    return result\\r?$',
            '    raise ExtractionFailed("contract broken")',
            ['tests/test_extraction_failure_status_guard.py'],
        ),
        (
            '[w10] 抽取：空分块列表不算“全部失败”，不许抛',
            BACKEND_ROOT / "app" / "ingestion" / "extractor.py",
            '^    if total and ok_count == 0:\\r?$',
            '    if ok_count == 0:',
            ['tests/test_extraction_failure_status_guard.py'],
        ),
        (
            '[w10] 假 LLM 剧本：实体标签/关系类型必须落在 schema 白名单内',
            BACKEND_ROOT / "scripts" / "dev" / "fake_llm_server.py",
            '^([ \\t]+)\\{\\"name\\": \\"运维平台\\", \\"label\\": \\"Product\\", \\"description\\": \\"承载监控与告警的核心平台\\"\\},\\r?$',
            '\\1{"name": "运维平台", "label": "InvalidLabel", "description": "承载监控与告警的核心平台"},',
            ['tests/test_extraction_failure_status_guard.py'],
        ),
        (
            '[w10] 隔离：对话层连接必须落在临时库(不得落到内存库绕过磁盘断言)',
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            '^        conn = sqlite3\\.connect\\(path\\)\\r?$',
            '        conn = sqlite3.connect(":memory:")',
            ['tests/test_api_db_target_guard.py'],
        ),
        (
            '[w10] 隔离：任务域连接必须落在临时库(不得落到内存库绕过磁盘断言)',
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            '^    return sqlite3\\.connect\\(settings\\.SQLITE_PATH\\)\\r?$',
            '    return sqlite3.connect(":memory:")',
            ['tests/test_api_db_target_guard.py'],
        ),
        (
            '[w10] .env.example：必须声明 JWT_SECRET_KEY 这个键',
            BACKEND_ROOT / ".env.example",
            '^JWT_SECRET_KEY=\\r?\\n',
            '',
            ['tests/test_env_example_bootstrap_guard.py'],
        ),
        (
            '[w10] .env.example：Neo4j 端口必须与后端默认一致(27687)',
            BACKEND_ROOT / ".env.example",
            '^NEO4J_URI=bolt://localhost:27687\\r?$',
            'NEO4J_URI=bolt://localhost:7687',
            ['tests/test_env_example_bootstrap_guard.py'],
        ),
        (
            '[w10] start.sh：ensure_env_file 绝不覆盖已有的 JWT_SECRET_KEY',
            BACKEND_ROOT.parent / "start.sh",
            '^    if \\[ -z \\"\\$_jwt_secret\\" \\]; then\\r?$',
            '    if true; then',
            ['tests/test_env_example_bootstrap_guard.py'],
        ),
        (
            '[w10] 状态看板：同一个项不许出现两行',
            BACKEND_ROOT.parent / "deliverables" / "engineering-assurance" / "ai-system-optimization-2026-10-04.md",
            '^(\\| P9 \\| RRF 去重键用内容前 100 字符 \\|.*\\|)\\r?$',
            '\\1\n\\1',
            ['tests/test_optimization_status_board_guard.py'],
        ),
        (
            '[w10] 状态看板：登记了的项在看板上必须存在(不得漏项)',
            BACKEND_ROOT.parent / "deliverables" / "engineering-assurance" / "ai-system-optimization-2026-10-04.md",
            '^\\| P9 \\| RRF 去重键用内容前 100 字符 \\|.*\\|\\r?\\n',
            '',
            ['tests/test_optimization_status_board_guard.py'],
        ),
        (
            '[w10] 状态看板：看板文件必须存在且表格结构不许变',
            BACKEND_ROOT.parent / "deliverables" / "engineering-assurance" / "ai-system-optimization-2026-10-04.md",
            '^\\| 项 \\| 问题 \\| 状态 \\|',
            '| 项 | 问题 | 状态说明 |',
            ['tests/test_optimization_status_board_guard.py'],
        ),
        (
            '[w10] 派单摘要：必须带 intent/决策/intent_node/实体计数',
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            '^            \\"dispatch_entity_count\\": len\\(entities\\) if isinstance\\(entities, list\\) else 0,\\r?$',
            '            "dispatch_entity_count": 0,',
            ['tests/test_trace_dispatch_visibility_guard.py'],
        ),
        (
            '[w10] 派单摘要：一致/直接作答不算分歧',
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            '^([ \\t]+)intent_node and decision and decision != intent_node and decision != \\"direct\\"\\r?$',
            '\\1intent_node and decision and decision != intent_node',
            ['tests/test_trace_dispatch_visibility_guard.py'],
        ),
        (
            '[w10] 派单摘要：必须取最后一跳的派单而不是第一跳',
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            '^([ \\t]+)for e in reversed\\(log\\):\\r?$',
            '\\1for e in log:',
            ['tests/test_trace_dispatch_visibility_guard.py'],
        ),
        (
            '[w10] span meta：没有可报告的信息时必须是 None 而不是全 0',
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            '^    return meta or None\\r?$',
            '    return meta or {}',
            ['tests/test_trace_dispatch_visibility_guard.py'],
        ),
        (
            '[w10] SSE：_run_id 必须在使用之前初始化',
            BACKEND_ROOT / "app" / "api" / "chat.py",
            '^    _run_id = \\"\\"\\r?\\n',
            '',
            ['tests/test_sse_run_id_guard.py'],
        ),
        # ── 批次 7-AI: 后端守卫「用例级覆盖」· 契约单一真相源/agent 层(worker w11) ──────────────
        (
            "[w11] DDL 单一真相源：唯一定义处被留下第二份副本 ⇒ 扫描到的副本数不再是一",
            BACKEND_ROOT / "app" / "auth" / "user_repo.py",
            r'^CREATE TABLE IF NOT EXISTS user_roles \(\r?$',
            "CREATE TABLE IF NOT EXISTS user_roles ( -- 旧副本: CREATE TABLE IF NOT EXISTS user_roles (",
            ['tests/test_ddl_single_source_guard.py'],
        ),
        (
            "[w11] DDL 单一真相源：admin.py 自建 user_roles 表（历史第三份副本）⇒ 共享入口形同虚设",
            BACKEND_ROOT / "app" / "api" / "admin.py",
            r'^(\s+)_ensure_user_roles_table\(c\)\r?$',
            '\\1c.executescript("CREATE TABLE IF NOT EXISTS user_roles (user_id TEXT NOT NULL, role_id TEXT NOT NULL, PRIMARY KEY (user_id, role_id))")',
            ['tests/test_ddl_single_source_guard.py'],
        ),
        (
            "[w11] 再导出面：router 不再导出 route_after_intent ⇒ 调用方 ImportError",
            BACKEND_ROOT / "app" / "graph" / "router.py",
            r'^(\s+)route_after_intent,  # noqa: F401  \(再导出, 见上\)\r?$',
            r'\1route_after_intent as _route_after_intent,  # noqa: F401  (再导出, 见上)',
            ['tests/test_reexport_guard.py'],
        ),
        (
            "[w11] 再导出面：再导出的行没带 noqa ⇒ 下次 ruff --fix 会再删一遍",
            BACKEND_ROOT / "app" / "graph" / "router.py",
            r'^(\s+)route_after_supervisor,  # noqa: F401  \(再导出, 见上\)\r?$',
            r'\1route_after_supervisor,  # 再导出, 见上',
            ['tests/test_reexport_guard.py'],
        ),
        (
            "[w11] 再导出面：router 自己实现了一份 route_after_intent ⇒ 不再是同源再导出",
            # ⚠️ 2026-11-04 S1: 共享缓存 _graph 拆成 _graph_sync/_graph_async,
            #   锚点从 `^_graph = None` 挪到 `^_graph_async = None`(仍在原位置带)。
            BACKEND_ROOT / "app" / "graph" / "router.py",
            r'^_graph_async = None\r?$',
            "_graph_async = None; route_after_intent = (lambda f: lambda *a, **k: f(*a, **k))(route_after_intent)  # 变异: router 自己实现了一份, 不再是同源再导出",
            ['tests/test_reexport_guard.py'],
        ),
        (
            "[w11] 依赖契约：requirements.txt 混入非 ASCII ⇒ 中文 Windows 上的 pip 用 GBK 解码失败",
            BACKEND_ROOT / "requirements.txt",
            r'^fastapi>=0\.141,<0\.142\r?$',
            "fastapi>=0.141,<0.142  # Web 框架",
            ['tests/test_dependency_contract_guard.py'],
        ),
        (
            "[w11] 工具循环降级：降级后不再作答 ⇒ 用户的活直接干不成",
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r'^(\s+)return self\._answer\(question, context_text\), \[tool_loop_degradation\(exc\)\]\r?$',
            '\\1return "", [tool_loop_degradation(exc)]',
            ['tests/agents/test_tool_loop_degradation_visibility_guard.py'],
        ),
        (
            "[w11] 工具循环降级：没有降级也写 degradations 键 ⇒ 抹掉上游写的记录",
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r'^(\s+)if degradations:\r?$',
            r'\1if True:',
            ['tests/agents/test_tool_loop_degradation_visibility_guard.py'],
        ),
        (
            "[w11] 工具循环降级：降级记录改记异常消息 ⇒ 内部细节外泄",
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            '^(\\s+)"error": type\\(exc\\)\\.__name__,\\r?$',
            '\\1"error": str(exc),',
            ['tests/agents/test_tool_loop_degradation_visibility_guard.py'],
        ),
        (
            "[w11] 降级可见性：span meta 的 degradation_stages 取了 reason ⇒ 阶段与原因张冠李戴",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            '^(\\s+)stages = \\[p\\["stage"\\] for p in paired if p\\["stage"\\]\\]\\r?$',
            '\\1stages = [p["reason"] for p in paired if p["stage"]]',
            ['tests/agents/test_tool_loop_degradation_visibility_guard.py'],
        ),
        (
            "[w11] 降级可见性：没有降级也返回 span meta ⇒ 「没有」与「是 0」不再可区分",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r'^(\s+)return meta or None\r?$',
            r'\1return meta',
            ['tests/agents/test_tool_loop_degradation_visibility_guard.py'],
        ),
        (
            "[w11] 转人工声明：profile 的 handoff_text 自带合规声明 ⇒ fusion 的补偿逻辑形同虚设",
            BACKEND_ROOT / "app" / "domain" / "profiles" / "it_support.py",
            '^(\\s+)"> IT 服务台：内部热线 6000（工作时间 9:00-18:00）"\\r?$',
            '\\1"> IT 服务台：内部热线 6000（工作时间 9:00-18:00）。以上信息仅供参考"',
            ['tests/agents/test_transfer_disclaimer_guard.py'],
        ),
        (
            "[w11] 转人工声明：声明被加了两遍 ⇒ 重复叠加",
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            r'^(\s+)final_answer = _PROFILE\.transfer\.handoff_text\r?$',
            r'\1final_answer = _PROFILE.transfer.handoff_text + _PROFILE.safety.disclaimer * 2',
            ['tests/agents/test_transfer_disclaimer_guard.py'],
        ),
        (
            "[w11] 转人工声明：transfer 改成会过 safety ⇒ 拓扑事实变了",
            BACKEND_ROOT / "app" / "domain" / "profiles" / "it_support.py",
            '^(\\s+)short_circuit="answer_fusion",   # route_after_intent 直接进融合节点\\r?$',
            '\\1short_circuit="safety_compliance",   # route_after_intent 直接进融合节点',
            ['tests/agents/test_transfer_disclaimer_guard.py'],
        ),
        (
            "[w11] 转人工声明：general 的短路目标变了 ⇒ 闲聊路径也不再通向 safety",
            BACKEND_ROOT / "app" / "domain" / "profiles" / "it_support.py",
            '^(\\s+)short_circuit="general_conversation",\\r?$',
            '\\1short_circuit="answer_fusion",',
            ['tests/agents/test_transfer_disclaimer_guard.py'],
        ),
        (
            "[w11] 转人工声明：profile 的免责声明漏了一个关键词 ⇒ 声明不完整",
            BACKEND_ROOT / "app" / "domain" / "profiles" / "it_support.py",
            '^(\\s+)"如有疑问，请联系运维或对应系统负责人。"\\r?$',
            '\\1"如有疑问，请找对应系统负责人。"',
            ['tests/agents/test_transfer_disclaimer_guard.py'],
        ),
        (
            "[w11] 员工 prompt 契约：契约字面量被拆成两段 ⇒ 模块里不再只有一份字面量",
            BACKEND_ROOT / "app" / "agents" / "employee_prompt.py",
            '^TOOL_CALL_CONTRACT = "需要执行操作时\\*\\*必须调用工具\\*\\*, 不要只口头描述已经做了。"\\r?$',
            'TOOL_CALL_CONTRACT = "需要执行操作时**必须调用工具**" + ", 不要只口头描述已经做了。"',
            ['tests/agents/test_employee_prompt_single_source_guard.py'],
        ),
        (
            "[w11] 员工 prompt 契约：没有工具也塞契约 ⇒ 给模型一条无法执行的指令",
            BACKEND_ROOT / "app" / "agents" / "employee_prompt.py",
            r'^(\s+)if tool_names:\r?$',
            r'\1if True:',
            ['tests/agents/test_employee_prompt_single_source_guard.py'],
        ),
        (
            "[w11] 员工 prompt 契约：绑定系统的那块被短路 ⇒ 员工不再说自己接入了什么",
            BACKEND_ROOT / "app" / "agents" / "employee_prompt.py",
            r'^(\s+)if bound_systems:\r?$',
            r'\1if False:',
            ['tests/agents/test_employee_prompt_single_source_guard.py'],
        ),
        (
            "[w11] 后端覆盖矩阵守卫：快照存在也报「找不到快照」⇒ 真矩阵被判成不健康",
            BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py",
            r'^(\s+)if snapshot is None:\r?$',
            r'\1if snapshot is not None:',
            ['tests/test_backend_case_mutation_coverage_guard.py'],
        ),
        (
            "[w11] 后端覆盖矩阵守卫：实测快照读不出打红集合 ⇒ 夹具自己就不健康",
            BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py",
            '^(\\s+)out\\[label\\] = \\{_norm_pair\\(c\\) for c in \\(v\\.get\\("cases"\\) or \\[\\]\\)\\}\\r?$',
            r'\1out[label] = set()',
            ['tests/test_backend_case_mutation_coverage_guard.py'],
        ),
        (
            "[w11] 后端覆盖矩阵守卫：过期用例不再被报出来 ⇒ 清单过期查不出来",
            BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py",
            r'^(\s+)if case not in actual:\r?$',
            r'\1if case not in actual and False:',
            ['tests/test_backend_case_mutation_coverage_guard.py'],
        ),
        (
            "[w11] 后端覆盖矩阵守卫：注册表里没有的标签不再被报出来",
            BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py",
            r'^(\s+)hits = by_label\.get\(label\)\r?$',
            r'\1hits = by_label.get(label, [(None, [rel])])',
            ['tests/test_backend_case_mutation_coverage_guard.py'],
        ),
        (
            "[w11] 后端覆盖矩阵守卫：挂错测试文件的变异不再被报出来",
            BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py",
            r'^(\s+)if not any\(rel in \[str\(x\) for x in tests\] for _t, tests in hits\):\r?$',
            r'\1if not any(rel in [str(x) for x in tests] for _t, tests in hits) and False:',
            ['tests/test_backend_case_mutation_coverage_guard.py'],
        ),
        (
            "[w11] 后端覆盖矩阵守卫：一条变异被两条用例认领不再被报出来（阈值放宽到 >2）",
            BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py",
            r'^(\s+)if len\(who\) > 1:\r?$',
            r'\1if len(who) > 2:',
            ['tests/test_backend_case_mutation_coverage_guard.py'],
        ),
        (
            "[w11] 后端覆盖矩阵守卫：漏登记的用例不再被报出来（R5 完整性被架空）",
            BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py",
            r'^(\s+)if \(rel, case\) in proven:\r?$',
            r'\1if True:',
            ['tests/test_backend_case_mutation_coverage_guard.py'],
        ),
        (
            "[w11] 后端覆盖矩阵守卫：声明与实测不符不再被报出来（R6 被架空）",
            BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py",
            r'^(\s+)if \(rel, case\) not in red:\r?$',
            r'\1if False:',
            ['tests/test_backend_case_mutation_coverage_guard.py'],
        ),
        (
            "[w11] 后端覆盖矩阵守卫：没有实测快照时不再报问题（fail-closed 变成 fail-open）",
            BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py",
            '^(\\s+)problems\\.append\\(f"找不到实测快照: \\{SNAPSHOT_PATH\\} ⇒ 无法核对声明是否为真"\\)\\r?$',
            r'\1pass',
            ['tests/test_backend_case_mutation_coverage_guard.py'],
        ),
        (
            "[w11] 后端覆盖矩阵守卫：判据永远报问题 ⇒ 「健康矩阵不报问题」无法成立",
            BACKEND_ROOT / "tests" / "test_backend_case_mutation_coverage_guard.py",
            r'^(\s+)problems: list\[str\] = \[\]\r?$',
            '\\1problems: list[str] = ["自检哨兵: 判据永远报问题"]',
            ['tests/test_backend_case_mutation_coverage_guard.py'],
        ),
# ── 降级摘要的「用例级覆盖」(2026-10-24, 批次 7-U) ──────────────
        # ⭐ 前面那两条只覆盖了 traceDegradation.test.tsx 的 11 条里的 **2** 条
        #   (「不许硬配扁平数组」与「降级栏不再渲染」) ⇒ 剩下 **9 条**用例
        #   **没有任何一条变异冲着它来** ⇒ 它们断言的性质其实**没人证明**。
        #   (文件级"已覆盖"掩盖了这件事 —— 与批次 7-I「可计算 ≠ 看得见」同款:
        #    "这条用例红过" 与 "这条用例断言的性质被证明过" 是两件事。)
        # ⇒ 下面 9 条**一条对一个用例**: 每条只打红它对准的那一条, 其余保持绿。
        #   ⭐ 锚点纪律: 多行锚点写 `\r?\n` + 用 `[ \t]+` 而不是 `\s+`
        #   (后者会跨行吞掉换行) + 替换串的 `\1` 只出现在**开头**
        #   (脚本只支持 `\1` = 第一个捕获组, 放中间会把缩进插到错的地方)。
        (
            "降级配对守卫（新形态的配对记录不再被信任）",
            # 后果: degradation_entries 是**唯一可信的配对来源**, 却被标成
            #   "不可信"(paired: false) ⇒ 前端改走"分两栏列"的退化路径
            #   ⇒ 明明有成对的阶段与原因, 却报成"阶段: 工具循环；原因: 工具绑定失败"
            #   ⇒ 排查者每次都要手工把两栏对齐, 而对齐这一步本可以不做。
            #   (老行没有配对记录时**必须**退化 —— 新形态也退化就是浪费真信息。)
            BACKEND_ROOT.parent / "frontend" / "src" / "degradations.ts",
            r"^(\s+)return \{ count: count \?\? entries\.length, entries, stages, reasons, paired: true \}$",
            r"\1return { count: count ?? entries.length, entries, stages, reasons, paired: false }",
            ["tests/traceDegradation.test.tsx"],
        ),
        (
            "降级条数守卫（前端自己数条数 ⇒ 第二个真相源）",
            # 后果: 条数改用 entries.length ⇒ 前端**自己数**了一遍
            #   ⇒ 后端说 7 条、前端显示 1 条 ⇒ 两者对不上时**谁对没人知道**
            #   ⇒ 更坏的情形: 后端只给了 count 没给明细时, 前端会显示"0 项"
            #   ⇒ 用户看到"没有降级" ⇒ 降级又回到**看不见**。
            BACKEND_ROOT.parent / "frontend" / "src" / "degradations.ts",
            r"count: count \?\? entries\.length",
            r"count: entries.length",
            ["tests/traceDegradation.test.tsx"],
        ),
        (
            "降级旧行守卫（阶段与原因对调 ⇒ 张冠李戴）",
            # 后果: 旧行(只有两个扁平数组、长度相等)配对时把 stage 与 reason 写反
            #   ⇒ "工具绑定失败"被报成阶段、"工具循环"被报成原因
            #   ⇒ 排查者顺着"工具循环"去查, 而实际坏的是**工具绑定**
            #   ⇒ 看见了, 但看见的是**反的**。
            BACKEND_ROOT.parent / "frontend" / "src" / "degradations.ts",
            r"^(\s+)entries: canPair \? stages\.map\(\(s, i\) => \(\{ stage: s, reason: reasons\[i\] \}\)\) : null,$",
            r"\1entries: canPair ? stages.map((s, i) => ({ stage: reasons[i], reason: s })) : null,",
            ["tests/traceDegradation.test.tsx"],
        ),
        (
            "降级未知码守卫（前端编了一个不存在的阶段名）",
            # 后果: 遇到没见过的阶段码时, 前端不再原样显示, 而是**编一个**
            #   "未知阶段" ⇒ 用户看到的是**前端编的**词
            #   ⇒ 排查者去找"未知阶段"这个原因, 找不到 —— 它压根不存在。
            #   ⇒ 纪律: 漏 ⇒ 显示原始码(难看但可查), 不可编。
            BACKEND_ROOT.parent / "frontend" / "src" / "degradations.ts",
            r"^(\s+)return DEGRADATION_STAGE_LABELS\[code\] \|\| code$",
            r"\1return DEGRADATION_STAGE_LABELS[code] || '未知阶段'",
            ["tests/traceDegradation.test.tsx"],
        ),
        (
            "降级空态守卫（0 次降级被当成「有降级」）",
            # 后果: "查过了, 0 次降级"被渲染成"降级 0 项" ⇒ 与"这一轮压根没查"
            #   在数据上完全一样 ⇒ 前端**替后端编了一个结论**
            #   ("没有发生过" 与 "发生过 0 次" 是两回事)。
            #   ⚠️ 锚点用多行 + 缩进区分**旧形态**那一处(新形态那一处同样有
            #   "count > 0", 但前置行不同) ⇒ 命中恰好 1 次。
            BACKEND_ROOT.parent / "frontend" / "src" / "degradations.ts",
            r"^(  if \(stages\.length === 0 && reasons\.length === 0\) \{\r?\n    return count !== null && count )> 0",
            r"\1>= 0  // 变异: 0 次降级也被当成有降级",
            ["tests/traceDegradation.test.tsx"],
        ),
        (
            "降级明细缺失守卫（把「明细缺失」显示成「0 项」）",
            # 后果: 后端给了 count=3 但一条明细都读不出来(数据有问题)时,
            #   前端显示"0 项" ⇒ 用户以为**没有降级** ⇒ 数据有问题被静默吞掉
            #   ⇒ 正确口径是"明细缺失"(如实说读不出来), 而不是"0 项"。
            BACKEND_ROOT.parent / "frontend" / "src" / "degradations.ts",
            r"^(\s+)if \(!parts\.length\) return '明细缺失'$",
            r"\1if (!parts.length) return '0 项'",
            ["tests/traceDegradation.test.tsx"],
        ),
        (
            "降级空态渲染守卫（没有降级也把这一栏画出来）",
            # 后果: 空态也渲染降级栏 ⇒ 抽屉里永远有一栏"降级 0 项"
            #   ⇒ "这一轮没有任何降级"与"这一栏一直都在"混在一起
            #   ⇒ 真降级发生时反而**看不出区别** ⇒ 降级可见性被噪声稀释。
            #   (与上面那条「降级栏不再出现」是**反向**的一对: 那条杀"总是没有",
            #    这条杀"总是有" —— 中间才是对的。)
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRunDrawer.tsx",
            r"^(\s+)\{degradationRows\.length > 0 \? \($",
            r"\1{degradationRows.length >= 0 ? (  // 变异: 没有降级也渲染这一栏",
            ["tests/traceDegradation.test.tsx"],
        ),
        (
            "凹陷面纪律守卫（抽屉的降级栏改回 --bg-subtle）",
            # 后果: 浅色主题下 --bg-subtle 就是**白**(#FFFFFF), 而抽屉底也是白
            #   ⇒ 白卡涂白 = **隐形** ⇒ 降级这一栏"存在但看不见"
            #   ⇒ 比不渲染更坏: 用户以为系统没降级。
            # ⭐⭐ 2026-10-29 批次 8-E: T18 把 DOM 内联样式搬进 CSS 原子类 ⇒
            #   组件源码里**再也没有** `background: 'var(--bg-hover)'` ⇒ 锚点失效(命中 0 次)。
            #   ⇒ 变异改到**真正的落点**: 那条 CSS 规则(填充现在住在那里)。
            #   ⚠️ 这同时暴露了一个**空守卫**: 旧守卫断言的是组件源码里的
            #   `background: 'var(--bg-subtle)'` —— T18 之后这个模式在组件里
            #   **根本不存在** ⇒ 断言恒真 ⇒ 守卫全绿却什么都没守。
            #   ⇒ 守卫已改成"组件用的类 ⇒ 那条 CSS 规则不许涂 --bg-subtle"。
            BACKEND_ROOT.parent / "frontend" / "src" / "styles" / "views" / "workforce.css",
            r"^([ \t]+)background: var\(--bg-hover\);$",
            r"\1background: var(--bg-subtle);",
            ["tests/traceDegradation.test.tsx"],
        ),
        (
            "凹陷面纪律守卫（文档预览的凹陷面改回 --bg-subtle）",
            # 后果: 同款 —— 错误框/代码块浮在白面板上, 涂白底 = 没画底
            #   ⇒ 引用来源、错误提示这些"要看见的东西"看不见了。
            # ⭐⭐ 2026-11-20 批次 UX-v6 P2: 这条声明搬进了样式层
            #   (组件里不再有 `background: 'var(--bg-hover)'` 这种写法)
            #   ⇒ 锚点跟迁到 knowledge.css 的 .doc-preview-error 规则上。
            BACKEND_ROOT.parent / "frontend" / "src" / "styles" / "views" / "knowledge.css",
            r"^([ \t]+/\* ⭐ 凹陷面用 --bg-hover, \*\*不是\*\* --bg-subtle ——\r?\n(?:[ \t]+[^\r\n]*\r?\n){2}[ \t]+)background: var\(--bg-hover\);",
            r"\1background: var(--bg-subtle);",
            ["tests/traceDegradation.test.tsx"],
        ),
        # ── 用例级覆盖矩阵守卫自身的反例 (2026-10-24, 批次 7-U) ───────────
        (
            "用例级覆盖矩阵守卫（变异的名字被人改了 ⇒ 清单取不到它）",
            # ⭐ 这条守的是**覆盖矩阵**这条性质, 不是产品行为 ——
            #   它的「产品」是**注册表与清单之间的对应关系**。
            # 后果: 有人改了某条变异的**名字**(很常见的重命名), 而用例级覆盖
            #   清单没跟着改 ⇒ 那条用例在清单里指向一个**不存在**的变异
            #   ⇒ 它的覆盖关系**静默失效** ⇒ 而症状("矩阵检查还是绿的")与
            #   真相("那条用例没人证明了")**完全一样**。
            # ⇒ 这条变异把名字改掉 ⇒ 清单取不到 ⇒ 守卫必须红。
            # ⚠️ 锚点带 `^(\s+)` 是为了把缩进原样搬回去（脚本只支持 \1 = 第一个捕获组）。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r'^(\s+)"降级未知码守卫（前端编了一个不存在的阶段名）",$',
            r'\1"降级未知码守卫（名字被人改了）",',
            ["tests/test_frontend_case_mutation_coverage_guard.py"],
        ),
        # ── 批次 7-V: 「办公室场景」与「数据通路」两份守卫的**用例级**专属变异 ──
        # ⭐ 背景（2026-10-24 实测）: 7-U 只把覆盖矩阵做进了
        #   `frontend/tests/traceDegradation.test.tsx` 一个文件。实测发现
        #   `officeScene.test.tsx` 的 **27** 条用例里只有 **9** 条有专属变异
        #   ⇒ 另 **18** 条**彻底没人证明**（一个变异都碰不到它们）;
        #   而 `virtualOffice.test.tsx` 的 **15** 条里, 有 **2** 条
        #   （工位顺序两条）只是被别的变异**顺带**弄红 ⇒ 性质同样没人证明。
        # ⇒ 下面这一组把这两份文件的每条用例都配上**冲着它来**的变异。
        # ⭐⭐ 纪律: 一条用例 ↔ 一条**冲着它来**的变异, 一一对应 ——
        #   「一条变异把好几条用例打红」不叫「冲着它来」, 那叫**级联**。
        #   ⇒ 所以下面每条的锚点都选在**只有那一条用例会在意**的地方。
        (
            "办公室场景守卫（场景容器退回卡片栅格）",
            # ⭐ 用户明确说过"不要现在的卡片样式" ⇒ 场景化是**产品要求**,
            #   不是实现细节: `.office-scene`(整间办公室) ↔ `.office-grid`(旧卡片阵)。
            #   退回栅格 ⇒ 一屏扫过去看不出"谁在干什么" ⇒ 名册与办公室的分工就没了。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeScene.tsx",
            r'^([ \t]+)<div className="office-scene">$',
            r'\1<div className="office-grid">',
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（房间里的绿植被搬走了）",
            # ⭐ 房间的零件是**构图**的一部分: 墙/窗/门/白板/时钟/绿植/饮水机/地毯。
            #   少一个 ⇒ 画面立刻不像一间办公室 ⇒ 而"像不像办公室"正是这一页的存在理由。
            # ⚠️ 替换串落在 **JSX 子节点**里 ⇒ 注释必须用 `{/* */}`(JSX 注释容器),
            #   裸 `//` 在这里是**文本**而不是注释(会被渲染进 DOM)。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeRoom.tsx",
            r"^([ \t]+)<RoomPlant />$",
            r"\1{/* 变异: 绿植被搬走了 */}",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（名牌不写岗位了）",
            # ⭐ 名牌是**两行**: 名字 + 岗位。岗位那行没了 ⇒ 看画面的人只知道
            #   "有个叫财务专员的人"(名字里带岗位是巧合), 不知道他管什么。
            # ⚠️ 锚点必须带上 `office-nameplate-title` —— `employee.title` 在
            #   同一文件里出现两次(aria-label 与名牌), 不限定就会命中错的那处。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            r'^([ \t]+)<span className="office-nameplate-title">\{employee\.title \|\| \'未声明岗位\'\}</span>$',
            r'\1<span className="office-nameplate-title">未声明岗位</span>',
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（执行中的徽标类名被改了）",
            # ⭐ 四态各有各的**色/形**信号, 类名就是那个信号的载体
            #   (`.office-badge-running` / `-pending` / `-queued` / `-unknown`)。
            #   改掉"执行中"那一档 ⇒ 画布上少了一枚品牌色徽标 ⇒ 状态与颜色对不上。
            # ⭐ 为什么瞄**类名**而不是整块徽标逻辑: 类名错只伤"执行中"这一态,
            #   其它三态的载体**原封不动** ⇒ 不会级联到别的用例。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            r"^([ \t]+)running: 'running',$",
            r"\1running: 'executing',  // 变异: 执行中的徽标类名被改了",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（等审批的徽标类名被改了）",
            # ⭐ `awaiting_approval → pending` 是**故意**的同源映射(与全站
            #   --glow-pending / --warning 同一语义)。改成别的 ⇒ 工位头顶那枚
            #   琥珀徽标消失 ⇒ "卡着等人批"这件事在画布上**看不出来**。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            r"^([ \t]+)awaiting_approval: 'pending',$",
            r"\1awaiting_approval: 'approval',  // 变异: 等审批的徽标类名被改了",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（空闲态也挂了徽标）",
            # ⭐ 徽标回答的是"有没有需要你留意的事" ⇒ **空闲恰恰是"没有事"**。
            #   给空闲也挂一枚 ⇒ 徽标就不再是信号, 只是装饰 ⇒ 六张桌子全是徽标
            #   ⇒ 真正需要你留意的那一个反而被淹没了。
            # ⚠️ 用**单行**替换(逗号后追加一项): 多行替换串会让探针算不出来
            #   (探针按 `\1` 去掉缩进后要**逐字**出现在结果里)。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            r"^([ \t]+)queued: 'queued',$",
            r"\1queued: 'queued', idle: 'idle',  // 变异: 空闲态也挂了徽标",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（work_state 缺失就猜成空闲）",
            # ⭐⭐ 这是**最要命**的一条: work_state 缺失/认不出时, 猜成"空闲"
            #   等于把一次数据库故障说成"大家都没在干活" ——
            #   与后端 `app/api/tasks.py::_office_stats` 的纪律同源。
            #   正确做法是按 unknown 处理(桌面留空 + 灰问号)。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            r"^([ \t]+)const state: WorkState = employee\.work_state \?\? 'unknown'$",
            r"\1const state: WorkState = employee.work_state ?? 'idle'  // 变异: 认不出就猜成空闲",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（主状态就是等审批时也重复挂便签）",
            # ⭐ 「等审批」计数是**独立于主状态**的一件事; 但当主状态**本身就是**
            #   等审批时, 头顶那枚琥珀徽标已经说清楚了 ⇒ 再挂一枚便签是重复啰嗦。
            #   改动后 ⇒ 同一个"等审批"在工位上出现两次 ⇒ 信号被稀释。
            # ⚠️ 锚点选在 **JSX 显示条件**上而不是变量定义上:
            #   变量那行已经被另一条变异占用(藏掉徽标), 同文件同锚点会让两条变异互相干扰。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            r"^([ \t]+)\{showPendingBadge && \($",
            r"\1{(showPendingBadge || state === 'awaiting_approval') && (",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（零个待批也挂了便签）",
            # ⭐ 没有待批任务 ⇒ 工位上不该出现"等审批 0"这种徽标 ——
            #   它会让人以为"有件事卡住了, 数字是 0"(读起来像坏了)。
            #   `> 0` 写成 `>= 0` ⇒ 计数为 0 时也挂 ⇒ 徽标在骗人。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            r"^([ \t]+)const showPendingBadge = employee\.waiting_approval_count > 0 && state !== 'awaiting_approval'$",
            r"\1const showPendingBadge = employee.waiting_approval_count >= 0 && state !== 'awaiting_approval'  // 变异: 零个待批也挂了便签",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（降级横幅永远显示）",
            # ⭐ degraded = "后端判据不可信" ⇒ 健康时**不该**有横幅。
            #   横幅永远显示 ⇒ 一旦判据不可信过一次, 之后每次都挂 ⇒
            #   "状态未知"变成一句永远挂在那儿的噪音, 于是没人再看它。
            # ⭐ 与「显示条件被反转」共用同一行锚点, 但**方向相反** ——
            #   一条拆掉"降级时要有", 一条拆掉"健康时不能有" ⇒ 两边都被证明过。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "VirtualOffice.tsx",
            r"^([ \t]+)\{degraded && \($",
            r"\1{true && (",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（房间少了一个工位）",
            # ⭐ 房间是 3×3 = **9 个位置**（6 占用 + 3 空）—— 空位本身也是信息
            #   ("编制没满")。少一个 ⇒ 画面上只剩 2 个空位 ⇒ 那条信息说错了。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeScene.tsx",
            r"^export const OFFICE_SLOTS = COLS \* ROWS$",
            r"export const OFFICE_SLOTS = COLS * ROWS - 1  // 变异: 房间少了一个工位",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（空工位变得可点击了）",
            # ⭐ 空工位**不是**"一个待激活的按钮": 给了 role/tabindex ⇒
            #   键盘用户能 Tab 到一个空桌子并按下去 ⇒ 那是**骗人的交互位**。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            r'office-desk-cell office-desk-empty"',
            r'office-desk-cell office-desk-empty" role="button" tabIndex={0}',
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（公告板把执行中的计数算成排队）",
            # ⭐ 公告板与工位必须给出**同一个答案**（"1 人在执行" vs 工位上的徽标）。
            #   统计口径一错 ⇒ 抬头看汇总与低头看工位会得到两件事 ⇒ 用户不信任何一个。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "VirtualOffice.tsx",
            r"^([ \t]+)running: employees\.filter\(\(e\) => e\.work_state === 'running'\)\.length,$",
            r"\1running: employees.filter((e) => e.work_state === 'queued').length,  // 变异: 执行中的计数算成了排队",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（悬停卡不显示当前任务标题）",
            # ⭐ 悬停卡回答的是"此刻在办什么" ⇒ 标题是它唯一的内容。
            #   改成显示 goal(常为空) ⇒ 卡片变成空白 ⇒ 用户悬停得不到任何信息。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeDesk.tsx",
            r"employee\.current_task\.title",
            r"employee.current_task.goal",
            ["tests/officeScene.test.tsx"],
        ),
        (
            "办公室场景守卫（前端把工位按活跃度重排）",
            # ⭐⭐ 工位是**固定座位**: 人不该因为忙就换位置, 位置跳变会让
            #   "盯着某个人看"这件事失效（决策 D1）。
            #   按活跃度重排 ⇒ 忙的人被提到最前面 ⇒ 一刷新位置就变 ⇒ 座位不再是座位。
            # ⚠️ 排序必须**稳定**(同态之间保持原顺序) ⇒ 用 0/1 权重而不是 -1/1
            #   —— 后者会把"全是 running"的那一组也打乱 ⇒ 级联到"工位顺序"那条用例。
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeScene.tsx",
            r"^([ \t]+)const employee = employees\[i\]$",
            r"\1const employee = [...employees].sort((a, b) => (a.work_state === 'running' ? 0 : 1) - (b.work_state === 'running' ? 0 : 1))[i]",
            ["tests/virtualOffice.test.tsx"],
        ),
        # ── 7-V 新放宽的那条判据, 也得有反例证明它**能变红** ─────────────────
        (
            "用例级覆盖矩阵守卫（跨文件共享又被当成冲突 ⇒ 判据退回全局一对一）",
            # ⭐ 这条守的是 7-V **新放宽**的那条判据: 跨文件**共享**是合法的。
            #   如果有人把判据改回「全局一对一」, 清单里那 5 条跨文件共享的变异
            #   会被判成「一条变异认领了两条用例」⇒ 矩阵**整片红** ——
            #   而症状是「清单突然坏了」, 真相是「判据被改窄了」⇒ 两件事长得一样。
            # ⇒ 这条变异把「同文件内」重新变成「跨文件也算」⇒ 守卫必须红。
            # ⚠️ 只改**判据那一行** ⇒ 文件仍能编译 ⇒ 是「守卫红了」而不是「文件坏了」。
            BACKEND_ROOT / "tests" / "test_frontend_case_mutation_coverage_guard.py",
            r"^([ \t]+)if len\(who\) > 1:$",
            r"\1if len(who) > 1 or label in {l for (r, l) in owners if r != rel}:",
            ["tests/test_frontend_case_mutation_coverage_guard.py"],
        ),
        # ── 批次 7-W: 成本制品守卫自身的反例 (2026-10-24) ────────────────
        # ⭐ 这两条守的不是产品行为, 是「成本账目本身可不可信」:
        #   成本模型要**从数据算出来** ⇒ 那份数据必须**先**是可信的。
        (
            "成本制品守卫（没跑成的样本也被算进总额 ⇒ 成本表被静默低估）",
            # ⭐ fail-closed: 「没跑成的样本」若以极短耗时混进成本表, 就是一行
            #   **看不出问题**的假数据 ⇒ 比「表里少一行」危险得多（后者一眼看得出）。
            # ⇒ 这条变异让没跑成的样本**也进**求和 ⇒ 守卫必须红。
            # ⚠️ 只改**求和那一行** ⇒ 文件仍能编译 ⇒ 是「守卫红了」而不是
            #   「文件坏了」（后者会被判成 broken ⇒ 那条变异**不算数**）。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r'^([ \t]+)measured = \[t for t in timings if t\.get\("ran"\)\]$',
            r"\1measured = list(timings)  # 变异: 不排除没跑成的",
            ["tests/test_mutation_timing_artifact_guard.py"],
        ),
        (
            "成本制品守卫（把没测过的文件也塞进归因表 ⇒ 成本被超发）",
            # ⭐ 归因表是「成本按**被测文件**算」的输入 ⇒ 表里混进没测过的文件,
            #   就等于**凭空**给某个文件记了一笔成本 ⇒ 按它算出来的预算偏大,
            #   而症状（预算很宽、看不出哪儿不对）与真相**完全一样**。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r"^([ \t]+)by_file: dict\[str, dict\] = \{\}$",
            r'\1by_file: dict[str, dict] = {"tests/__never_run__.py": {"entries": 99, "seconds": 999.0}}',
            ["tests/test_mutation_timing_artifact_guard.py"],
        ),
        # ── 批次 7-X: 「打红了哪几条用例」抽取器的反例 (2026-10-24) ─────────
        # ⭐ 这五条守的不是产品行为, 是「**映射表本身**可不可信」:
        #   7-X 要用「只跑目标用例」把 CI 机时砍掉 ⇒ 那需要一张
        #   mutation → 用例 的映射表 ⇒ 而这张表若**静默失明**
        #   (抽不到 / 抽错 / 该抽的不抽), 过滤会匹配到 0 条 ⇒
        #   「没跑到测试」与「跑完了没红」返回码**长得一样** ⇒ 门禁静默失效。
        # ⇒ 这五条各自打破抽取器的一条性质 ⇒ 新守卫必须当场变红。
        (
            "用例抽取守卫（不剥 ANSI ⇒ vitest 的失败行认不出来 ⇒ 映射表全空）",
            # ⭐ **实测**（2026-10-24）：vitest 的失败行是
            #   ``\x1b[31m\x1b[1m\x1b[7m FAIL \x1b[27m...`` ⇒ 行首是 ESC。
            #   不剥 ANSI ⇒ 正则永远匹配不上 ⇒ 抽取器**静默失明**。
            # ⚠️ 只改**调用点**那一行 ⇒ 共享的 `_strip_ansi` 不受影响
            #   （它还被红/坏判定用着）⇒ 是「守卫红了」而不是「判定口径坏了」。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r"^([ \t]+)line = _strip_ansi\(raw\)\.strip\(\)$",
            r"\1line = raw.strip()",
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        (
            "用例抽取守卫（不归一化路径 ⇒ Windows 反斜杠 ⇒ nodeid 匹配不到）",
            # ⭐ **实测**（2026-10-24）：pytest 在 Windows 上打的是
            #   ``FAILED tests\\x.py::test_a`` ⇒ 不归一化成 "/" ⇒
            #   同一个用例在「映射表」与「命令行 nodeid」里长得不一样
            #   ⇒ 过滤匹配 0 条 ⇒ 门禁静默失效。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r'^([ \t]+)names\.append\(path\.replace\("\\\\", "/"\) \+ sep \+ rest\)$',
            r"\1names.append(path + sep + rest)",
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        (
            "用例抽取守卫（绿/坏也点名用例 ⇒ 替没红的守卫背书）",
            # ⭐ 「什么时候该点名」是**独立**于「怎么抽」的一条性质:
            #   绿/坏/没跑成**都不该**点名 ⇒ 点名了等于替它们背书。
            # ⚠️ 变异写成「白名单少一项」的真实形态 ⇒ 恰好打红"绿却点名了用例"那一条。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r'^([ \t]+)if verdict != "red":$',
            r'\1if verdict != "red" and verdict != "green":',
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        (
            "用例抽取守卫（制品里不落 cases ⇒ 覆盖度永远算成 0 ⇒ 失明没人知道）",
            # ⭐ fail-closed 的形态: 「red 却没点名用例」必须**暴露在 totals 里**。
            #   这条变异让记录里**没有** cases 字段 ⇒ 覆盖度恒为 0
            #   ⇒ 症状（一切正常）与真相（抽取器失明）完全一样。
            # ⚠️⚠️ **这条变异原先打偏了**(2026-10-24 实测): 它改的是**循环里**
            #   的记录字典, 而守卫只测了制品构建器(拿合成记录喂它)
            #   ⇒ 守卫**一条断言都没碰到** ⇒ 变异**仍绿** ⇒ 什么都没证明。
            #   ⇒ 修法: 把记录构建抽成纯函数 `_entry_record` ⇒ 守卫直接断言它。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r'^([ \t]+)"cases": list\(cases\),$',
            r'\1"cases_dropped": list(cases),',
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        (
            "用例抽取守卫（red_entries_with_cases 不看 cases ⇒ 覆盖度虚高）",
            # ⭐ 覆盖度必须**真的**看 cases 有没有 ⇒ 否则它恒等于 red 条目数
            #   ⇒ 数字好看, 而抽取器失明没人知道（比"看不到"更危险）。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r'^([ \t]+)1 for t in measured if t\.get\("verdict"\) == "red" and t\.get\("cases"\)$',
            r'\1 1 for t in measured if t.get("verdict") == "red"',
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        (
            "用例抽取守卫（日志里不印点名覆盖 ⇒ 抽取器失明在 CI 上看不见）",
            # ⭐ 「看得见」是 fail-closed 的最后一环: 判红却抽不到用例名时,
            #   两个数必须**不一样** ⇒ 差异当场出现在 CI 日志里。
            #   ⇒ 这条变异让两个数永远相等 ⇒ 失明**看不出来**。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r'^([ \t]+)named = t\["red_entries_with_cases"\]$',
            r'\1named = t["red_entries"]',
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        # ── 批次 7-Y: pytest 侧改用**结构化**来源（report.nodeid） ──────
        (
            "用例抽取守卫（插件永远写空名单 ⇒ pytest 侧一条用例都点不出名）",
            # ⭐ 7-Y 实测: pytest 的 "FAILED <nodeid>" 行**反解不出** nodeid
            #   (参数化 id 带空格 ⇒ 截断; 带 " - " ⇒ 有歧义; 消息后缀时有时无)
            #   ⇒ 唯一可靠来源是 report 对象 ⇒ 插件是 pytest 侧的**权威**。
            #   ⇒ 这条变异让插件永远写空名单 ⇒ pytest 侧**全盲**
            #   ⇒ 而症状(一切正常)与真相(全盲)**完全一样** ⇒ 只能靠守卫抓住。
            BACKEND_ROOT / "scripts" / "dev" / "_plugins" / "vrstaff_case_probe.py",
            r'^([ \t]+)json\.dump\(_FAILED, fh, ensure_ascii=False\)$',
            r'\1json.dump([], fh, ensure_ascii=False)',
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        (
            "用例抽取守卫（插件不记 nodeid ⇒ 名单永远是空的）",
            # ⚠️ 与上一条**不同的**性质: 上一条是"写了但内容是空",
            #   这一条是"压根不记" ⇒ 两条变异各自打红各自的断言。
            BACKEND_ROOT / "scripts" / "dev" / "_plugins" / "vrstaff_case_probe.py",
            r'^([ \t]+)if nodeid and nodeid not in _FAILED:$',
            r'\1if False and nodeid and nodeid not in _FAILED:',
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        (
            "用例抽取守卫（合并时把**截断**的文本名也放进来 ⇒ 映射表指向选不中的用例）",
            # ⭐⭐ 症状: 映射表里躺着一堆**根本选不中**的用例名
            #   ⇒ 阶段二「只跑目标用例」匹配 0 条 ⇒ **门禁静默失效**。
            #   ⇒ 这条变异专门打破「pytest 形态只认结构化来源」这条纪律。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r'^([ \t]+)for case in list\(probe_cases\) \+ \[c for c in text_cases if " > " in c\]:$',
            r'\1for case in list(probe_cases) + list(text_cases):',
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        (
            "用例抽取守卫（选择器不锚定 ⇒ vitest 子串匹配会多选）",
            # ⭐ 7-Y 实测: vitest 的 -t 是**正则 + 子串匹配**
            #   ⇒ 不加 ^...$ ⇒ "A B" 会连 "A B C" 一起选中。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r'^([ \t]+)return \[file_name, "-t", "\^" \+ _js_regex_escape\(full_name\) \+ "\$"\]$',
            r'\1return [file_name, "-t", _js_regex_escape(full_name)]',
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        (
            "用例抽取守卫（归一化连坐 ⇒ 参数里的 \\uXXXX 被换成 / ⇒ nodeid 损坏）",
            # ⭐ 同款连坐: 「路径归一化」一旦越过 ``::`` 去动参数部分
            #   ⇒ ``[\\u62a5]`` 变成 ``[/u62a5]`` ⇒ nodeid **损坏**
            #   ⇒ 命令行选不中 ⇒ 门禁静默失效。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r'^([ \t]+)path, sep, rest = nodeid\.partition\("::"\)$',
            r'\1path, sep, rest = nodeid, "", ""',
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        (
            "用例抽取守卫（插件没挂上 ⇒ pytest 启动就失败 ⇒ 整轮全被跳过）",
            # ⚠️ 这一条打的是**接线**: 插件名写错 ⇒ pytest 直接启动失败
            #   ⇒ 每一轮都判"未真正执行测试" ⇒ 整轮被跳过（fail-closed）
            #   ⇒ 症状是"什么都没验", 而真相是"验不了" ⇒ 必须能红。
            BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py",
            r'^CASE_PROBE_MODULE = "vrstaff_case_probe"$',
            r'CASE_PROBE_MODULE = "vrstaff_case_probe_disabled"',
            ["tests/test_mutation_failed_cases_guard.py"],
        ),
        (
            "加载闸门守卫（预热不再加载重排模型）",
            # 后果: 重排模型永远不在启动期就绪 ⇒ 首个带精排的查询要现加载
            # ~1.2GB 权重(实测本机 ~7s; 坏介质上是"永不返回") ⇒ 首请求 TTFT
            # 崩掉 —— 而这正是 7-I 把加载收敛成"只有启动期预加载"要躲的那一刀。
            BACKEND_ROOT / "app" / "utils" / "embedding_client.py",
            r'^([ \t]+)rerank\("预热查询", \["预热文档"\], top_n=1\)  # 触发 reranker 加载 \+ 一次打分$',
            r"\1pass  # 变异: 预热不再加载重排模型",
            ["tests/test_model_preload_gate_guard.py"],
        ),
        (
            "权重替身守卫（加载闸门守卫不再替身重排加载器）",
            # 后果: 守卫文件退回到"真读 ~1.2GB 权重"的老形态 ——
            # ① 成本: 整文件从 12.2s 回到 65.5s(2026-10-24 实测),
            #    而 228 轮变异验证里这一个文件就吃掉 19.6% 机时;
            # ② 更阴: 成本变得**依赖本机有没有装权重** ⇒ 同一份代码在开发机
            #    与 CI(不下模型)上差 5 倍 ⇒ 预算模型对不上任何一台。
            # ⚠️ 变异的是**测试文件**: 这条守的是"测试期不得真读权重"这条
            #   **成本属性**, 产品侧没有对应的判定分支可破坏 —— 它的"变异"
            #   就是把替身删掉, 而那正是它守护的场景本身
            #   (同款: 文档守卫的变异就是把文档改错)。
            BACKEND_ROOT / "tests" / "test_model_preload_gate_guard.py",
            r'^([ \t]+)monkeypatch\.setattr\(ec, "_load_reranker", _fake_load\)$',
            r"\1pass  # 变异: 删掉重排替身(真读 ~1.2GB 权重)",
            [
                "tests/test_model_preload_gate_guard.py",
                "tests/test_no_real_model_weights_in_tests_guard.py",
            ],
        ),
        # ── 批次 7-AB: 测试期不得真连外部依赖 (2026-10-24) ────────────────
        (
            "权限语义守卫（agent 不再停在检索接缝处）",
            # 后果: 假检索改成返回一个结果字典 ⇒ agent **继续往下走**:
            #   · troubleshoot 的 `is_high_risk=True` 分支 = 「KB 未命中」=
            #     **诊断模式** ⇒ 真跑 DiagnosticAgent → 真检索(真 Milvus/Neo4j/
            #     真 MCP stdio 子进程) + 真 LLM(主仓有 key 时真花钱);
            #   · knowledge/business/claim 走 LLM 生成分支。
            # ⇒ 症状: 该文件从 7.6s 退回 ~62s, 且会去连开发者正在跑的容器。
            # ⚠️ 变异的是**测试文件**: 这条守的是"测试期不得真连外部依赖"这条
            #   **成本 + 隔离属性**, 产品侧没有对应的判定分支可破坏。
            BACKEND_ROOT / "tests" / "test_permissions_semantics.py",
            (
                r"^        def _spy\(\*\*kwargs\):\r?\n"
                r"            captured\.update\(kwargs\)\r?\n"
                r"            raise _RetrievalObserved$"
            ),
            (
                "        def _spy(**kwargs):\n"
                "            captured.update(kwargs)\n"
                '            return {"is_high_risk": True, "context_text": "",\n'
                '                    "merged": [], "doc_results": []}'
            ),
            [
                "tests/test_permissions_semantics.py",
                "tests/test_no_external_calls_in_tests_guard.py",
            ],
        ),
        (
            "权限语义守卫（第五路扩展源清单不再替身）",
            # 后果: 第五路(扩展源)读 extensions 表 ⇒ 拿到 4 个 enabled=1 的内置
            #   demo MCP server ⇒ 每次检索逐个真跑 ⇒ 每个拉起一个 **stdio
            #   子进程**(实测每个 ~1.7s)。2026-10-24 全量实测: 整个
            #   backend/tests 套件共拉起 **125 次**, 其中 102 次是"意外"。
            # ⇒ 症状: 该文件从 7.6s 退回 ~62s, 而测试**照样全绿**。
            BACKEND_ROOT / "tests" / "test_permissions_semantics.py",
            r"^([ \t]+)no_extensions\(\),$",
            r"\1# 变异: 不再替身扩展源清单",
            [
                "tests/test_permissions_semantics.py",
                "tests/test_no_external_calls_in_tests_guard.py",
            ],
        ),
        (
            "外部接缝探针（记账失效 ⇒ 探针变摆设）",
            # 后果: 探针不再记账 ⇒ 「测试期不得真连外部依赖」这条守卫**根本没
            #   生效**: 权限语义守卫会悄悄去拉 MCP 子进程 / 连 Milvus / 连真 LLM,
            #   而症状只是「这个文件变慢了」—— 不报错、不告警、测试照样全绿。
            # ⚠️ 这是 7-X 的老坑: 只钉"探针存在"不够, 必须钉"探针真的会响"。
            BACKEND_ROOT / "tests" / "_hermetic.py",
            r"^([ \t]+)report\.record\(seam\)$",
            r"\1pass  # 变异: 探针不再记账",
            ["tests/test_no_external_calls_in_tests_guard.py"],
        ),
        # ── 批次 7-AD: 测试期「MCP stdio 子进程」闸门 ─────────────────────
        (
            "MCP 子进程闸门（局部闸门被摘掉 ⇒ 该文件重新真起子进程）",
            # 后果: 6 个「意外」文件之一的模块级 autouse 闸门被掏空
            #   ⇒ 它重新去真跑内置 demo MCP server ⇒ 每个拉起一个 stdio 子进程
            #   ⇒ 2026-10-24 全量实测: 整个 backend/tests 共 108 次子进程,
            #     其中 **70 次是「意外」**（就来自这 6 个文件）。
            #   ⇒ 症状只有「这个文件变慢了」—— 不报错、不告警、测试照样全绿。
            #   ⭐ 这条变异打红**两处**: ① 该文件自己的用例被全局检测判违规;
            #     ② 静态断言（守卫文件）发现"局部闸门不见了"。
            BACKEND_ROOT / "tests" / "test_graph_rag.py",
            r"^([ \t]+)with no_extensions\(\):\r?\n([ \t]+)yield$",
            r"\1yield  # 变异: 局部闸门被摘掉",
            ["tests/test_graph_rag.py", "tests/test_extension_gate_guard.py"],
        ),
        (
            "MCP 子进程闸门（全局探针不再记账）",
            # 后果: 探针还在接缝上, 但**不记账** ⇒ 违规的用例永远不会被判红
            #   ⇒ 闸门退化成"装了但不生效"—— 而症状与"没装"完全一样。
            #   ⭐ 只打红守恒律那一条（裁决那条把计数打了桩 ⇒ 不连坐）。
            BACKEND_ROOT / "tests" / "_mcp_guard.py",
            r"^([ \t]+)_CALLS\.append\(\{\"params\": repr\(params\)\[:200\], \"where\": where\}\)$",
            r"\1return  # 变异: 探针不再记账",
            ["tests/test_mcp_spawn_guard.py"],
        ),
        (
            "MCP 子进程闸门（裁决把豁免判反）",
            # 后果: `if exempt:` 变成 `if not exempt:` ⇒ 豁免的用例被判违规
            #   (6 个「就是测 MCP」的文件全红), 不豁免的反而放行
            #   ⇒ 闸门正好反着来。
            BACKEND_ROOT / "tests" / "_mcp_guard.py",
            r"^([ \t]+)if exempt:$",
            r"\1if not exempt:",
            ["tests/test_mcp_spawn_guard.py"],
        ),
        (
            "MCP 子进程闸门（豁免 marker 的登记被改名）",
            # 后果: pyproject 的 markers 里登记的名字不再是 real_mcp
            #   ⇒ 本仓库开了 --strict-markers ⇒ 任何带这个 marker 的文件
            #     **直接报错**(unknown mark) ⇒ 报错点离根因(登记漏了/改名了)很远。
            #   ⇒ 豁免口等于不存在 ⇒ 要真 MCP 的测试只能把闸门整个拆掉。
            # ⚠️⚠️ 仓库根的文件必须写 `BACKEND_ROOT.parent / ...` ——
            #   **不能**新造一个 `REPO_ROOT` 常量: 清单会被**两个**求值器消费,
            #   而 `ci_timeout_budget.registry_entry_list()` 的命名空间**只有**
            #   `BACKEND_ROOT` 与 `Path` ⇒ 新常量在那边是 NameError
            #   ⇒ 症状: 前端覆盖矩阵守卫整片红, 而 `--check-anchors` **照样全绿**
            #   (它走的是本脚本自己的命名空间) ⇒ 锚点检查通过 ≠ 清单可被消费。
            BACKEND_ROOT.parent / "pyproject.toml",
            r"^([ \t]+)\"real_mcp:",
            # ⚠️⚠️ 替换串里要含双引号 ⇒ 必须用**单引号**包裹的 raw 字符串。
            #   用 r"\1\"real_mcp_OFF:" 的话, raw 串里的 \" 会留下一个**反斜杠**
            #   ⇒ 落盘成 `    \"real_mcp_OFF: ...` ⇒ **非法 TOML** ⇒ pytest 根本没启动
            #   ⇒ 那条变异被判成"未真正执行测试"而**跳过**（不是变红）
            #   ⇒ 看着像"验过了", 其实什么都没验（假阴性）。
            r'\1"real_mcp_OFF:',
            ["tests/test_mcp_spawn_guard.py"],
        ),
        (
            "MCP 子进程闸门（豁免白名单被悄悄扩大）",
            # 后果: 白名单多了一个文件 ⇒ 那个文件可以贴 marker 绕过闸门
            #   ⇒ 它会重新去拉 MCP stdio 子进程, 而症状仍然只是"它变慢了"。
            #   ⇒ 闸门成了"给新文件贴个标签就能绕过去"的后门。
            BACKEND_ROOT / "tests" / "test_extension_gate_guard.py",
            r"^([ \t]+)\"test_extension_status_truth\.py\",$",
            '\\1"test_extension_status_truth.py",\n    "test_graph_rag.py",',
            ["tests/test_extension_gate_guard.py"],
        ),
        # ── 批次 7-AJ（2026-10-26）：3 个新守卫的用例 ↔ 专属变异 ──────────
        # ⭐ 这批补的是「**新写的守卫没人证明自己能红**」这个洞:
        #   7-AJ 新建了三个守卫文件(fusion 的 hop 对齐 / enqueue 竞态窗口 /
        #   对话路径失败落账), 共 11 条用例 —— 但它们**没进覆盖矩阵**
        #   ⇒ 覆盖矩阵守卫的 R5 根本看不见它们 ⇒ 它们断言的性质**无人证明**。
        #   ⇒ 本批: 8 条**新造**变异 + 2 条**复用**既有变异(把新守卫文件加进
        #     它们的用例列表 —— 同一个机制同时打红两处, 那是**诚实的连带**,
        #     不是重复造变异) + 1 条**连带**打红(见下)。
        #   ⇒ 最后那条(test_done_task_is_untouched)**没有**专属变异可造:
        #     它的性质(PENDING / DONE 不被误伤)被**同一处 CAS 条件**保护,
        #     单条变异打不红它(而"旁路 CAS 状态条件"那条会把它一起打红)
        #     ⇒ 这是**双层防线**, 不是"没人证明"。
        (
            r"[7-AJ] 融合：用 current_hop 判本跳（safety 调用点错开）",
            BACKEND_ROOT / "app" / "agents" / "fusion.py",
            r"^([ \t]+)hop = latest_produce_hop\(state\)$",
            r"\1hop = current_hop(state)  # 变异: 用错判据(current_hop)",
            ["tests/graph/test_fusion_hop_alignment_guard.py"],
        ),
        (
            r"[7-AJ] 产出跳数取最早一批（min）而不是最新（max）",
            BACKEND_ROOT / "app" / "graph" / "dispatch_log.py",
            r"^([ \t]+)return max\(hops\) if hops else 0$",
            r"\1return min(hops) if hops else 0  # 变异: 取最早一批产出",
            ["tests/graph/test_fusion_hop_alignment_guard.py"],
        ),
        (
            r"[7-AJ] 产出跳数：空状态不再返回 0",
            BACKEND_ROOT / "app" / "graph" / "dispatch_log.py",
            r"return max\(hops\) if hops else 0",
            r"return max(hops) if hops else 1  # 变异: 空状态返回 1",
            ["tests/graph/test_fusion_hop_alignment_guard.py"],
        ),
        (
            r"[7-AJ] 队列竞态：同载荷输家不再报 dedup",
            BACKEND_ROOT / "app" / "tasks" / "queue.py",
            r"^([ \t]+)deduped=True,$",
            r"\1deduped=False,  # 变异: 竞态输家不再标记 dedup",
            ["tests/tasks/test_queue_race_guard.py"],
        ),
        (
            r"[7-AJ] 队列竞态：输家任务不再被取消",
            BACKEND_ROOT / "app" / "tasks" / "queue.py",
            r'to_status=TaskStatus\.CANCELLED\.value,(\r?\n\s+actor="queue",\r?\n\s+reason=f"并发同 dedup_key=\{dedup_key!r\} 投递, 事件已由)',
            r"to_status=TaskStatus.PENDING.value,  # 变异: 输家任务不再取消\1",
            ["tests/tasks/test_queue_race_guard.py"],
        ),
        (
            r"[7-AJ] 队列竞态：不同载荷不再报冲突",
            BACKEND_ROOT / "app" / "tasks" / "queue.py",
            r'^([ \t]+)if winner is not None and winner\["payload_hash"\] != phash:$',
            r"\1if False:  # 变异: 不同载荷不再判冲突",
            ["tests/tasks/test_queue_race_guard.py"],
        ),
        (
            r"[7-AJ] 对话失败落账：终态写成 WAITING_APPROVAL",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r'^([ \t]+)to_status="FAILED",$',
            r'\1to_status="WAITING_APPROVAL",  # 变异: 落成错误终态',
            ["tests/test_chat_task_failure_guard.py"],
        ),
        (
            r"[7-AJ] 乐观并发：状态条件被旁路（非执行中的任务也会被改）",
            # ⚠️ 2026-11-04 S2: repo 新增 create_approval_and_suspend_task, 其
            #   CAS 子句同款 WHERE ⇒ 锚点从裸 WHERE 收紧到 compare_and_set_status
            #   独有的 "SET status = ?, updated_at = ?" 前缀(新函数第一个 SET 值
            #   是字面量 'WAITING_APPROVAL', 不会再撞)。
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            r"UPDATE tasks SET status = \?, updated_at = \? WHERE task_id = \? AND status = \?",
            r"UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ? AND (status = ? OR 1=1)",
            ["tests/test_chat_task_failure_guard.py"],
        ),
        # ── 批次 8-E · D-8: 挂起追问的会话**不得被自动选中** ─────────────────────
        # ⭐ D-8 的要害是"两处叠加": 后端「pending ⇒ 下一条消息即 resume」
        #   + 前端「加载后自动选最近更新的那条」。⇒ 用户在别处问的任何问题
        #   都会被吞成旧追问的回复。
        # ⇒ 下面四条分别打**后端标记**与**前端自动选中**两侧, 证明两条守卫
        #   真的在守(而不是恒真)。
        (
            r"[8-E] D-8: 列表接口永远说「没挂起」(前端无从避开它)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r'^([ \t]+)"pending_interrupt": bool\(row\["pending_interrupt"\]\),\r?$',
            r'\1"pending_interrupt": False,  # 变异: 永远说"没挂起"',
            ["tests/test_conversation_pending_interrupt.py"],
        ),
        (
            r"[8-E] D-8: 挂起时不再标记(列表里永远没有挂起会话)",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r"^([ \t]+)await asyncio\.to_thread\(set_pending_interrupt, conversation_id, True\)\r?$",
            r"\1pass  # 变异: 挂起时不再标记",
            ["tests/test_conversation_pending_interrupt.py"],
        ),
        (
            r"[8-E] D-8: 这一轮跑完不再清零(答完了还挂着「等你补充」)",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r"^([ \t]+)await asyncio\.to_thread\(set_pending_interrupt, conversation_id, False\)\r?$",
            r"\1pass  # 变异: 跑完不再清零",
            ["tests/test_conversation_pending_interrupt.py"],
        ),
        (
            r"[8-E] D-8: 前端无条件自动选中(挂起会话也被选中 ⇒ 问题被吞)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)activeConversationId: pickInitialConversationId\(state\.activeConversationId, incoming\),\r?$",
            r"\1activeConversationId: state.activeConversationId || incoming[0]?.id || null,  // 变异: 无条件自动选中",
            ["tests/conversationPendingInterrupt.test.tsx"],
        ),
        (
            r"[8-E] D-8: 侧栏不再提示「有对话在等你补充信息」",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            # ⚠️ 锚点随 8-I 的条件变化更新过(多了 pendingTotal > 0) ——
            #   ⭐ **锚点断了就是"这条性质没人守了"** ⇒ 锚点自检(check-anchors)
            #   会当场报"命中 0 次" ⇒ 必须跟着产品改, 不能装作没这回事。
            r"^([ \t]+)\{pendingFirst && pendingTotal > 0 && \(\r?$",
            r"\1{false && pendingFirst && pendingTotal > 0 && (  // 变异: 不再提示",
            ["tests/conversationPendingInterrupt.test.tsx"],
        ),
        (
            # ⭐ D-9: AGENTS.md 里的 DAG 口径漂回旧值("21 节点/49 边")
            #   —— 手抄进文档的数字**必然漂**, 而文档**不在**既有守卫的比对范围里
            #   ⇒ 没有这条变异, 这次的漂移就只是一句"记得改"。
            #   锚点刻意含"拓扑"二字 ⇒ 只命中**当前事实**那一处,
            #   不会撞上历史回顾里的同款数字。
            r"[8-E] D-9: AGENTS.md 的 DAG 口径漂回旧值(手抄的数字没人钉)",
            BACKEND_ROOT.parent / "AGENTS.md",
            r"\*\*22 节点/62 边\*\*拓扑",
            r"**21 节点/49 边**拓扑  # 变异: DAG 口径漂回旧值",
            ["tests/docs/test_docs_match_code.py"],
        ),
        # ── 批次 8-F · G-1: 「我没权限看」被演成了「没有待办」 ──────────────────
        # ⭐ 审批中心以前只有一个 `approvals` 数组: 取不到时它停在初值 [] ⇒
        #   antd Table 渲染成空态「当前没有待审批的动作」。
        #   ⇒ editor(后端 403, 因为 action:approve 只有 admin)看到的是
        #   "没有待批的东西", 于是安心离开 —— **审批被静默跳过**。
        #   ⇒ 下面三条分别打「后端标记」「传输层」「渲染层」, 三条都要能红:
        #   少一条, 就有一层是没人守的。
        (
            r"[8-F] G-1: 403 不再被标记为「无权」(退回成空态 ⇒ 审批被静默跳过)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)approvalsForbidden: true,\r?$",
            r"\1approvalsForbidden: false,  // 变异: 403 不再标记为无权",
            ["tests/approvalPermissionBoundary.test.tsx"],
        ),
        (
            r"[8-F] G-1: API 错误不再带状态码(前端分不出 403 与 500)",
            BACKEND_ROOT.parent / "frontend" / "src" / "api" / "client.ts",
            # ⚠️ 锚点含中文串「请求失败」—— 只命中 request(), 不命中 login()
            #   (两处都是 `throw new ApiError(err.detail || ...)`)。
            #   ⚠️ 该文件是 **CRLF** ⇒ 锚点不带行尾, 无需 \r?。
            r"throw new ApiError\(err\.detail \|\| `请求失败 \(\$\{res\.status\}\)`, res\.status\)",
            r"throw new Error(err.detail || `请求失败 (${res.status})`)",
            ["tests/approvalPermissionBoundary.test.tsx"],
        ),
        (
            r"[8-F] G-1: 组件不再区分「无权」(403 时也渲染表格 ⇒ 空态出现)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)\{store\.approvalsForbidden \? \(\r?$",
            r"\1{false && store.approvalsForbidden ? (  // 变异: 不再区分无权",
            ["tests/approvalPermissionBoundary.test.tsx"],
        ),
        # ── 批次 8-F · 审批的两条安全红线(后端侧) ──────────────────────────────
        (
            r"[8-F] 自审批不再被拦(发起人与审批人同一人也放行)",
            BACKEND_ROOT / "app" / "tasks" / "approval.py",
            r"^([ \t]+)if requester and requester in decider_ids:\r?$",
            r"\1if False and requester and requester in decider_ids:  # 变异: 不再拦自审批",
            ["tests/tasks/test_approval.py", "tests/tasks/test_approval_api.py"],
        ),
        (
            r"[8-F] 拒绝后动作不落 REJECTED(账本停在待审批 ⇒ 看起来还在等批)",
            BACKEND_ROOT / "app" / "actions" / "resume.py",
            r'^([ \t]+)"REJECTED",\r?$',
            r'\1"EXECUTING",  # 变异: 被拒的动作不落 REJECTED',
            ["tests/actions/test_resume.py"],
        ),
        (
            # ⭐ D-10: 动作账本的 executed_at —— 待审批的动作本来**不该**有执行时间
            #   (repo.py::list_actions_by_employee 的注释与那段 COALESCE 排序
            #   就是为这个不变量写的)。以前 insert_action 无条件写 _now(),
            #   ⇒ 审计在"这件事到底发生没发生"这一格上**说谎**。
            r"[8-F] D-10: 待审批的动作也带执行时间(审计说谎)",
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            r"^([ \t]+)executed_at = _now\(\) if effective_status in _EXECUTED_STATES else None\r?$",
            r"\1executed_at = _now()  # 变异: 无条件写执行时间",
            ["tests/tasks/test_action_executed_at_truth.py"],
        ),
        (
            # ⭐ D-10 的另一半: 被**拒**的动作同样没跑过执行器 ——
            #   finish_action 以前无条件盖执行时间, 于是"拒绝"这条路径在账本上
            #   看起来"执行过", 而"它没执行"恰恰是拒绝要证明的事。
            r"[8-F] D-10: 被拒的动作也被盖上执行时间(拒绝路径在账本上说谎)",
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            r"^([ \t]+)executed_at = _now\(\) if status in _EXECUTED_STATES else None\r?$",
            r"\1executed_at = _now()  # 变异: 无条件盖执行时间",
            ["tests/tasks/test_action_executed_at_truth.py"],
        ),
        # ── 批次 8-G · 编排画布: 「画布 == 运行期真图」这条性质从未有人守 ──
        # ⭐ 背景: 8-E §23 记录的失效模式是"加了员工忘了重导" ——
        #   而当时补的守卫比的是 .ts ↔ .mmd **两个静态文件**,
        #   真图变了而没人重导, 它俩照样互相一致 ⇒ 守卫全绿。
        #   ⇒ 下面两条打在**投影**上, 由后端守卫(它建真图)来判红。
        (
            r"[8-G] 画布投影少一个节点(加了岗位忘了重导 ⇒ 画布撒谎)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "dagTopology.ts",
            r"^([ \t]+)\{ id: 'handoff', label: '转交仲裁', type: 'planner', x: 890, y: 560 \},\r?\n",
            r"",
            ["tests/graph/test_dag_canvas_matches_live_graph.py"],
        ),
        (
            # ⭐ 主链/条件的**分类**也要一致 —— 分类错了, 图例就在骗人。
            r"[8-G] 主链边被改成条件边(主链路的分类漂了)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "dagTopology.ts",
            r"^([ \t]+)\{ from: '__start__', to: 'intent_recognition', main: true \},\r?$",
            r"\1{ from: '__start__', to: 'intent_recognition' },",
            ["tests/graph/test_dag_canvas_matches_live_graph.py"],
        ),
        # ── 批次 8-G · G-3: 回环边横穿画布 ──────────────────────────────
        (
            # ⭐ 8-G 实测: 17 条回环边被横着画过整张图, 造成 45 处穿越
            #   (被穿过的有 13 个节点, 包括 HITL 诊断门与合规闸)。
            #   ⇒ 下面这条把绕行彻底关掉, 几何守卫必须红。
            r"[8-G] G-3: 连线永远走直线(回环边又横穿整张画布)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "dagGeometry.ts",
            r"^([ \t]+)if \(pathCrossings\(straight, allBoxes, endpoints\)\.length === 0\) \{\r?$",
            r"\1if (true) {  // 变异: 永远走直线(不再绕行)",
            ["tests/dagCanvasGeometry.test.ts"],
        ),
        (
            # ⭐ G-2 的另一半: 主链边的流动动画是"动效克制纪律"的兑现点,
            #   此前只在**数据层**断言过, 渲染层没人验。
            r"[8-G] 主链边不再带流动动画类(动效纪律在渲染层失守)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "DagCanvas.tsx",
            r"className=\{!unresolved && g\.main && style\.animated \? 'dag-edge-flow' : undefined\}",
            r"className={undefined}",
            ["tests/dagCanvasIntegrity.test.tsx"],
        ),
        (
            # ⭐ 主链与条件边必须**颜色不同** —— 8-G 之前只差线宽 1.6 vs 1,
            #   缩放后根本分不出, 于是图例的"主链路"指不出来。
            # ⚠️ 锚点**不能**带行尾: 替换串里写 \n 会落成字面量 "\n" (raw string),
            #   把 TS 改坏 —— 实测踩过: 变异自身报错, 守卫根本没跑。
            r"[8-G] 主链与条件边不再用不同颜色(图例又指不出主链路)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "DagCanvas.tsx",
            r"\? colors\.edgeMain",
            r"? colors.edgeConditional",
            ["tests/dagCanvasIntegrity.test.tsx"],
        ),
        (
            # ⭐ 图例样本与画布上的边必须**逐项相同** ——
            #   8-G 真缺陷 G-2 就是"图例说实线、图上全是虚线"。
            r"[8-G] 图例样本与画布脱钩(图例与实现对不上)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "DagCanvas.tsx",
            r"strokeDasharray=\{EDGE_STYLE\.main\.dasharray\}",
            r"strokeDasharray={'2 2'}",
            ["tests/dagCanvasIntegrity.test.tsx"],
        ),
        (
            # ⭐ 「不许静默丢边」: 元素在 ≠ 画出来了。
            #   `d` 空的 path 是**透明占位** —— 元素计数对得上, 画布上什么都没有。
            # ⚠️ 这条必须打在**当前就会走到**的路径上 (组件渲染 `d`),
            #   不能打在"节点缺失"那条分支上 —— 那条分支今天根本不执行,
            #   变异后行为没变 ⇒ 守卫当然还绿 (无效变异)。
            r"[8-G] 边不再把几何画出来(元素在, 画布上是空的)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "DagCanvas.tsx",
            r"d=\{g\.path\}",
            r'd=""',
            ["tests/dagCanvasIntegrity.test.tsx"],
        ),
        # ── 批次 8-H · 侧栏分组计数必须说真话 ──────────────────────────
        # ⭐ 背景: 侧栏标题写「我的会话 (N)」⇒ 用户读作"我名下有多少条会话",
        #   而 8-H 实测发现 N 算的是「**已加载的那一页**」
        #   ⇒ 用户有 71 条会话时侧栏写 (50) ⇒ 显示与实际不符。
        #   而前端**自己算不出来** (admin 的 total 是"全部"、普通用户的 total
        #   是"严格自己的") ⇒ 只能让后端给按归属分组的 total。
        (
            # ⭐ 后端: 他人数必须是"总数 - 我的数", 不是"总数"。
            #   写成 total 的话, admin 会看到「其他用户 (71)」。
            r"[8-H] 后端的他人数直接用总数(不等于总数减掉我的)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r"^([ \t]+)others_count = total - mine_count\r?$",
            r"\1others_count = total  # 变异: 他人数直接用总数",
            ["tests/test_conversation_owner_counts.py"],
        ),
        (
            # ⭐ 后端: mine_count 的口径必须是「**缺省即自己**」
            #   (无归属的会话在产品里算"我的" —— Sidebar.tsx:82-89)。
            #   去掉 IS NULL 之后, admin 的 mine_count 会少算无归属的那条。
            # ⚠️ 替换串**保持占位符个数不变**(仍是 1 个 ?)——
            #   少一个会让 sqlite 报"bindings 数量不对" ⇒ 变异自身报错,
            #   守卫根本没跑(8-G 实测踩过这个坑)。
            r"[8-H] 后端不再「缺省即自己」(无归属的会话不算我的)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            # ⚠️ 锚点随 8-I 更新过: 8-I 在同一文件里加了**同形**的归属条件
            #   (pending_where) ⇒ 裸锚点会命中 2 次 ⇒ 必须带**行尾**区分。
            #   ⭐ 这正是"锚点必须恰好命中 1 次"的含义: 命中 2 次时,
            #   变异会改错地方, 而守卫照样绿 —— 静默失效。
            # ⚠️ 锚点随 8-K 更新过: 8-K 把三条查询的 WHERE **子句顺序**调成
            #   「LIKE 在前、归属在后」(三条一致) ⇒ mine_count 那一行现在以
            #   `"AND (? = 1 OR c.user_id = ?) AND (...)"` 开头, **不再以 WHERE 开头**
            #   ⇒ 锚点去掉 `WHERE ` 前缀。
            #   ⚠️ 仍然唯一: pending_where 那行以 `) "` 结尾 ≠ `)",` ⇒ 不会命中两处。
            r"\(\? = 1 OR c\.user_id = \?\) AND \(c\.user_id IS NULL OR c\.user_id = \?\)\",",
            #   ⚠️ 替换串**必须保留行尾那个逗号** —— 锚点把 `",` 一起吃掉了,
            #     少一个逗号 ⇒ 字符串后面直接跟一个 `(` ⇒ python 报
            #     "'str' object is not callable" ⇒ 变异自身是坏的。
            r'(? = 1 OR c.user_id = ?) AND (c.user_id = ? AND c.user_id IS NOT NULL)",',
            ["tests/test_conversation_owner_counts.py"],
        ),
        (
            # ⭐ 前端: 括号里的数必须用**后端给的总条数**,
            #   一旦退回"已加载的那一页", 就又变成显示与实际不符。
            r"[8-H] 侧栏标题又用已加载页的条数(不是总数)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            # ⚠️ 锚点随 8-K 更新过: 8-K 恢复成三行写法
            #   (`const mineCount = serverMineCount !== undefined` / `? ...` / `: ...`)
            #   ⇒ 命中的是中间那行 `? serverMineCount + draftCount`。
            r"^([ \t]+)\? serverMineCount \+ draftCount\r?$",
            r"\1? filteredMine  // 变异: 又用已加载页的条数",
            # ⭐ 8-K 的新守卫也钉这条性质(命中数必须来自后端) ⇒ 一并跑。
            ["tests/sidebarGroupCount.test.tsx", "tests/conversationSearch.test.tsx"],
        ),
        (
            # ⭐ 前端: 本地草稿(后端还没这一行)必须被计入 ——
            #   否则用户新建一条会话后, 括号里的数字**不变**。
            r"[8-H] 本地草稿没被计入(新建会话后数字不变)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            # ⚠️ 锚点随 8-K 更新过: 8-K 改成数 **filtered** 里的草稿
            #   (搜索时不匹配的草稿不在列表里 ⇒ 不能算进命中数)。
            r"^([ \t]+)const draftCount = filtered\.filter\(\(c\) => c\.local_draft === true\)\.length\r?$",
            r"\1const draftCount = 0  // 变异: 草稿没被计入",
            ["tests/sidebarGroupCount.test.tsx"],
        ),
        (
            # ⭐ 前端: 落库成功后草稿标记必须清掉 ——
            #   不清的话这条会话会被**数两遍**(后端数一次 + 草稿再数一次)。
            r"[8-H] 落库后草稿标记没清(同一条会话被数两遍)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"c\.id === id \? \{ \.\.\.c, local_draft: undefined \} : c,",
            r"c.id === id ? { ...c } : c,",
            ["tests/sidebarGroupCount.test.tsx"],
        ),
        (
            # ⭐ 前端: 删掉一条会话后, 计数不能陈旧 ——
            #   后端给的 mine_count 是**删除前**的数, 不扣减就会多一条。
            # ⚠️ 用 `if (false)` 而不是按行块替换: 后者会留下悬空缩进
            #   (8-G 实测: 撤回后语法不合法 ⇒ 收集错误, 不算证据)。
            r"[8-H] 删会话后计数不扣减(标题比实际多一条)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)if \(typeof mineCount === 'number'\) mineCount = Math\.max\(0, mineCount - 1\)\r?$",
            r"\1if (false) mineCount = Math.max(0, mineCount - 1)  // 变异: 删会话不扣计数",
            ["tests/sidebarGroupCount.test.tsx"],
        ),
        (
            # ⭐ 前端: 「还有更多」必须说出口 —— 旧实现只在 !hasMore 时提示,
            #   于是**还有更多的时候侧栏一个提示都没有**, 用户被静默截断在第一页。
            r"[8-H] 「还有更多」的提示消失了(用户被静默截断在第一页)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            # ⚠️ 锚点随 8-I 更新过: 8-I 改了「已加载 X」的**来源** ⇒ 锚点断过一次
            #   (当场被 --check-anchors 抓住); 收官时来源又回退成 `conversations.length`
            #   ⇒ 锚点指向的**变量名**没变 ⇒ 仍然恰好命中 1 次。
            #   ⇒ 锚点断了 = 这条性质没人守 ⇒ 锚点自检当场报"命中 0 次"。
            r"^([ \t]+)\{hasMore && loadedCount >= PAGE_HINT && \(\r?$",
            r"\1{false && hasMore && loadedCount >= PAGE_HINT && (",
            ["tests/sidebarGroupCount.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 草稿**转正**的那一刻, 两份数必须交接 ——
            #   侧栏标题 = 后端 mine_count + 仍带草稿标记的条数。
            #   草稿落库后: 标记被清掉(草稿数 -1), 而后端从这一刻起
            #   把这条**算进** mine_count 了 ⇒ 前端缓存的 mine_count 必须 +1,
            #   否则标题 = 旧总数 ⇒ **比实际少 1**。
            # ⚠️ 这是 8-H **自己的实现**引入的: 计数从"数已加载列表"
            #   换成"后端总数 + 草稿数"之后, 转正确实要把这两份数接上。
            r"[8-H] 草稿转正时缓存的 mine_count 不 +1(标题比实际少一条)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)wasDraft && typeof state\.mineCount === 'number' \? state\.mineCount \+ 1 : state\.mineCount,\r?$",
            r"\1wasDraft && typeof state.mineCount === 'number' ? state.mineCount + 0 : state.mineCount,  // 变异: 草稿转正时计数不 +1",
            ["tests/sidebarGroupCount.test.tsx"],
        ),
        # ── 批次 8-I · 挂起追问的横幅必须说真话 ──────────────────────
        # ⭐ 背景: 侧栏顶部横幅写「有 N 个对话在等你补充信息」⇒ 用户读作
        #   "**全部**等我补充的对话"。而挂起追问的会话**可能排在第一页之外**
        #   (列表按 updated_at DESC, 分页上限 50) ⇒ 前端只数**已加载的那一页**
        #   ⇒ 横幅**整个不出现**(8-I 探针实测: 第一页 50 行里 pending=True 的有 0 条)
        #   ⇒ 那条对话从此"半死不活" —— 而这个横幅存在的理由正是让它可见。
        #   ⇒ 后端给 pending_count(真总数) + pending_conversations(可跳过去的摘要)。
        (
            # ⭐⭐⭐ 后端: 归属口径必须是「缺省即自己」——
            #   去掉它 ⇒ admin 看不见自己名下那条无归属的挂起会话 ⇒ 横幅少报。
            #   ⚠️ **占位符个数必须不变**(仍是 3 个 ?)—— 少一个会让 sqlite 报错,
            #   守卫根本没跑(8-G 实测踩过这个坑)。
            r"[8-I] 后端不再「缺省即自己」(无归属的挂起会话不算我的)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            # ⚠️ 锚点**带行尾**(`) "`): 8-I 自己的 pending_where 与 8-H 的 mine_count
            #   是**同形**的归属条件 ⇒ 裸锚点会命中多处 ⇒ 变异会改错地方而守卫照样绿
            #   (静默失效) ⇒ 必须区分到行。
            r"\(c\.user_id IS NULL OR c\.user_id = \?\) \"$",
            r'(c.user_id = ? AND c.user_id IS NOT NULL) "',
            ["tests/test_conversation_pending_counts.py"],
        ),
        (
            # ⭐⭐⭐ 后端: 挂起条件必须是 pending_interrupt = 1 ——
            #   写成 0 ⇒ pending_count 恒为 0 ⇒ 横幅永远不出现(回到 8-I 的缺陷态)。
            r"[8-I] 后端不再按挂起态过滤(挂起总数恒为 0)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r'"AND c\.pending_interrupt = 1"',
            r'"AND c.pending_interrupt = 0"',
            ["tests/test_conversation_pending_counts.py"],
        ),
        (
            # ⭐ 后端: 摘要列表必须按 updated_at DESC(与列表同序)——
            #   变成 ASC ⇒ 「去补充」跳到的是**最旧**那条 ⇒ 与旧行为不一致。
            r"[8-I] 挂起摘要列表的顺序反了(跳过去的是最旧那条)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r'"ORDER BY c\.updated_at DESC LIMIT \?"',
            r'"ORDER BY c.updated_at ASC LIMIT ?"',
            ["tests/test_conversation_pending_counts.py"],
        ),
        (
            # ⭐⭐ 后端: 摘要列表的**上限**是 20 ——
            #   守卫**写字面量 20**而不 import 产品常量(否则是"断言自己")。
            #   改成 5 ⇒ 挂起 25 条时摘要只剩 5 条 ⇒ 守卫必须红。
            r"[8-I] 挂起摘要列表的上限被改小(上限那条性质没人守了)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r"^PENDING_SUMMARY_LIMIT = 20\r?$",
            r"PENDING_SUMMARY_LIMIT = 5",
            ["tests/test_conversation_pending_counts.py"],
        ),
        (
            # ⭐⭐⭐ 前端: 横幅的条数必须是**后端给的真总数**——
            #   退回"数已加载的那一页" ⇒ 挂起会话在第一页之外时横幅整个不出现。
            r"[8-I] 横幅的条数又数已加载的那一页",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            r"^([ \t]+)const pendingTotal = serverPendingCount \?\? pendingConversations\.length\r?$",
            r"\1const pendingTotal = pendingConversations.length  // 变异: 横幅又数已加载的那一页",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 横幅的**目标**必须能用后端给的摘要 ——
            #   去掉摘要兜底 ⇒ 挂起会话在第一页之外时找不到目标 ⇒ 横幅整个不出现。
            r"[8-I] 横幅不再用后端给的挂起摘要(列表外的那条跳不到)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            r"^([ \t]+)\(serverPendingConversations\?\.\[0\]\r?$",
            r"\1(false && serverPendingConversations?.[0]",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 列表外的挂起会话必须**补进列表** ——
            #   不补 ⇒ fetchMessages 找不到这行就 early-return ⇒ 跳过去是**空白**。
            r"[8-I] 不再把列表外的挂起会话补进列表(跳过去是空白)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)conversations: \[injected, \.\.\.state\.conversations\],\r?$",
            r"\1conversations: state.conversations,  // 变异: 不补行 ⇒ 跳过去是空白",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # ⭐⭐ 前端: 必须把后端给的挂起总数**存进 store** ——
            #   不存 ⇒ 横幅退回旧口径 ⇒ 挂起会话在第一页之外时横幅整个不出现。
            r"[8-I] store 不再存后端给的挂起总数",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)const pendingCount = typeof data\.pending_count === 'number' \? data\.pending_count : undefined\r?$",
            r"\1const pendingCount = undefined  // 变异: 不存后端给的挂起总数",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # ⭐⭐ 前端: store 必须把后端给的挂起**摘要**存进 store ——
            #   不存 ⇒ 前端拿不到列表外那条的 id ⇒ 「去补充」跳不过去。
            r"[8-I] store 不再存后端给的挂起摘要",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]{10})pendingConversations,\r?$",
            r"\1pendingConversations: undefined,  // 变异: 不存后端给的挂起摘要",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 翻页 offset 必须是「**服务器已经给了多少行**」——
            #   用 `conversations.length` ⇒ 8-I 补进列表的那一行也被算进去
            #   ⇒ offset 多 1 ⇒ **中间那一条会话被静默跳过**(用户永远看不到它)。
            #   ⚠️ 这条打的是 8-I **自己的实现**引入的缺陷:
            #     补行让"数组长度"比"服务器给的行数"多 1
            #     ⇒ 「翻页游标」必须与「显示条数」**分开记**。
            r"[8-I] 翻页 offset 又用数组长度(中间那条会话被静默跳过)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)const offset = append \? \(state\.serverRowsServed \?\? 0\) : 0\r?$",
            r"\1const offset = append ? state.conversations.length : 0  // 变异: offset 多 1 ⇒ 跳过一条",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # ⭐⭐ 前端: 底部「已加载 X / Y」的 X 必须是**界面上真的有几条**——
            #   改用"服务器给了多少行"(50) ⇒ 用户看到 51 条却被告知「已加载 50」
            #   ⇒ 又一处"显示与实际不符"(补进去的那条**确实显示在侧栏里**)。
            r"[8-I] 底部「已加载 X」改用服务器行数(谎报少 1 条)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            r"^([ \t]+)const loadedCount = conversations\.length\r?$",
            r"\1const loadedCount = (useConversationStore((s) => s.serverRowsServed) ?? conversations.length)  // 变异: 谎报少 1 条",
            ["tests/pendingBanner.test.tsx"],
        ),
        # ── 批次 8-K · 会话搜索必须是**服务端**的 ──────────────────────
        # ⭐⭐⭐ 背景: 侧栏搜索框写「搜索历史会话」⇒ 用户读作"我能搜到我所有的会话"。
        #   而旧实现是**前端**对**已加载的那一页**(≤50)做的客户端过滤
        #   ⇒ 排在第一页之外的会话**根本搜不到** ⇒ 用户以为对话丢了。
        #   ⭐ 探针实测(backend/tests/zzprobe_search.py): 带 `?q=` 的请求 **HTTP 200**,
        #   返回**同样** 50 行、**同样** total ⇒ 后端**完全不认识**搜索参数
        #   (FastAPI 静默忽略未知参数) ⇒ 搜索的"半失效"是**无声**的。
        # ⇒ 8-K 把搜索搬到服务端: 后端加 `q` 过滤(覆盖全部可见行, 标题口径)
        #   + 三个计数跟着过滤; 前端把搜索词发出去 + 防抖 + 丢弃过期响应
        #   + 只对**本地草稿**做客户端过滤(它还没落库, 服务端不知道它)。
        (
            # ⭐⭐⭐ 后端: 列表必须按 q 过滤 ——
            #   锚点**带行首缩进**(`^[ \t]+AND`): total/mine_count 两处的同款子句
            #   是**以引号开头**的 ⇒ 裸锚点会命中 3 次 ⇒ 变异改错地方而守卫照样绿
            #   (静默失效)。
            #   ⚠️ **占位符个数必须不变**(仍是 2 个 ?)—— 少一个会让 sqlite 报
            #   "bindings 数量不对" ⇒ 变异自身报错, 守卫根本没跑(8-G 实测踩过)。
            r"[8-K] 后端列表不再按 q 过滤(第一页之外的那条搜不到)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            # ⚠️ 锚点**带行首缩进**(`^[ \t]+WHERE`): total/mine_count 两处的同款子句
            #   是**以引号开头**的 ⇒ 裸锚点会命中 3 次 ⇒ 变异改错地方而守卫照样绿
            #   (静默失效)。
            #   ⚠️ **占位符个数必须不变**(仍是 2 个 ?)—— 少一个会让 sqlite 报
            #   "bindings 数量不对" ⇒ 变异自身报错, 守卫根本没跑(8-G 实测踩过)。
            r"^([ \t]+)WHERE \(\? = 0 OR c\.title LIKE \? ESCAPE '\\\\'\)\r?$",
            # ⚠️⭐ 这里的注释符必须是 **sqlite 的 `--`**(不是 `#`!) ——
            #   sqlite **不认 `#`**(只认 `--` 与 `/* */`) ⇒ 用 `#` 会把 SQL 弄成
            #   "unrecognized token" ⇒ 守卫是**报错红**的, 不是"断言红"的
            #   ⇒ 判红因会判错(8-K 实测踩到: 探针第一次跑就抓到了)。
            #   ⇒ `--` 后面必须跟一个空白(sqlite 要求) ⇒ 这里跟的是空格。
            #   ⭐ 而 Python 侧的注释符是 `#` —— 两个语言的纪律**不能混用**。
            r"\1WHERE (? = 0 OR c.title LIKE ? ESCAPE '\\' OR 1=1)  -- 变异: 列表不再按 q 过滤",
            ["tests/test_conversation_search.py"],
        ),
        (
            # ⭐⭐⭐ 后端: total 必须与列表走**同一个**过滤条件 ——
            #   否则界面写「命中 3 条」而实际命中 30 条(又一次"显示与实际不符")。
            #   ⚠️ 锚点**跨 6 行**: total 与 mine_count 的 LIKE 子句**逐字相同**
            #   ⇒ 单行锚点无法区分 ⇒ 必须把整块 WHERE 圈出来。
            r"[8-K] 后端 total 不再按 q 过滤(命中数说谎)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r'total = conn\.execute\(\n[ \t]+"SELECT COUNT\(\*\) FROM conversations c "\n'
            r'[ \t]+"WHERE \(\? = 0 OR c\.title LIKE \? ESCAPE \'\\\\\'\) "\n'
            r'[ \t]+"AND \(\? = 1 OR c\.user_id = \?\)",\n'
            r"[ \t]+\(search_flag, like_pattern, admin_flag, user\.id\),\n"
            r"[ \t]+\)\.fetchone\(\)\[0\]",
            # ⭐ 替换串是**字面替换**(不解析 \n) ⇒ 必须写真实换行 ⇒ 用三引号。
            #   ⭐⭐ 且**不能用 \1 回填缩进**: 工具的"探针"检查会先删掉 \1 再比对,
            #   删掉后的多行文本与实际写入的不一致 ⇒ 变异会被误判成"没写进去"。
            #   ⇒ 缩进**写死**(与源码一致)。
            r'''total = conn.execute(
            "SELECT COUNT(*) FROM conversations c "
            "WHERE (? = 0 OR c.title LIKE ? ESCAPE '\\' OR 1=1) "
            "AND (? = 1 OR c.user_id = ?)",
            (search_flag, like_pattern, admin_flag, user.id),
        ).fetchone()[0]''',
            ["tests/test_conversation_search.py"],
        ),
        (
            # ⭐⭐ 后端: mine_count 必须跟着过滤 ——
            #   它是侧栏「我的会话 (N)」括号里的那个 N ⇒ 说谎 = 显示与实际不符。
            r"[8-K] 后端 mine_count 不再按 q 过滤(分组括号里的数说谎)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r'mine_count = conn\.execute\(\n[ \t]+"SELECT COUNT\(\*\) FROM conversations c "\n'
            r'[ \t]+"WHERE \(\? = 0 OR c\.title LIKE \? ESCAPE \'\\\\\'\) "\n'
            r'[ \t]+"AND \(\? = 1 OR c\.user_id = \?\) AND \(c\.user_id IS NULL OR c\.user_id = \?\)",\n'
            r"[ \t]+\(search_flag, like_pattern, admin_flag, user\.id, user\.id\),\n"
            r"[ \t]+\)\.fetchone\(\)\[0\]",
            r'''mine_count = conn.execute(
            "SELECT COUNT(*) FROM conversations c "
            "WHERE (? = 0 OR c.title LIKE ? ESCAPE '\\' OR 1=1) "
            "AND (? = 1 OR c.user_id = ?) AND (c.user_id IS NULL OR c.user_id = ?)",
            (search_flag, like_pattern, admin_flag, user.id, user.id),
        ).fetchone()[0]''',
            ["tests/test_conversation_search.py"],
        ),
        (
            # ⭐⭐ 后端: 通配符必须被**转义** ——
            #   不转义的话 `%`/`_` 是 LIKE 的通配符 ⇒ 搜"100%"会命中"1000"
            #   ⇒ 搜出来的东西**与用户要的完全无关** —— 而界面**不会报错**。
            #   ⚠️ 一条变异同时打红 `%` 与 `_` 两条守卫(同一个模式构造器)。
            r"[8-K] 通配符不再转义(搜 100% 会命中 1000)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r'^([ \t]+)return f"%\{escaped\}%"\r?$',
            r'\1return f"%{raw}%"  # 变异: 通配符不转义',
            ["tests/test_conversation_search.py"],
        ),
        (
            # ⭐⭐ 后端: 挂起横幅是**全局**信号 ⇒ 不受 q 影响 ——
            #   过滤掉它 ⇒ 横幅说"没有要补充的", 而「去补充」要跳的那条**未必匹配**
            #   当前关键词 ⇒ 两个口径混在一起。
            #   ⚠️ 变异后 **占位符与参数同步加 2 个**(5 ? / 5 个参数) ⇒
            #   否则 sqlite 会报 bindings 数量不对 ⇒ 变异自身报错 = 假绿。
            r"[8-K] 挂起数跟着搜索口径走(横幅说的是全局信号)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r'pending_count = conn\.execute\(\n[ \t]+f"SELECT COUNT\(\*\) FROM conversations c \{pending_where\}",\n'
            r"[ \t]+\(admin_flag, user\.id, user\.id\),\n"
            r"[ \t]+\)\.fetchone\(\)\[0\]",
            r'''pending_count = conn.execute(
            f"SELECT COUNT(*) FROM conversations c {pending_where} AND (? = 0 OR c.title LIKE ? ESCAPE '\\')",
            (admin_flag, user.id, user.id, search_flag, like_pattern),
        ).fetchone()[0]''',
            ["tests/test_conversation_search.py"],
        ),
        (
            # ⭐⭐ 后端: 空 q ⇒ **完全不过滤** ——
            #   search_flag 恒为 1 ⇒ 空搜索时 like_pattern 是空串 ⇒ 命中 0 行
            #   ⇒ 首屏列表整个空了。
            r"[8-K] 空搜索也被过滤(空 q 必须完全不过滤)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r"^([ \t]+)search_flag = 1 if search_term else 0\r?$",
            r"\1search_flag = 1  # 变异: 空搜索也被过滤",
            ["tests/test_conversation_search.py"],
        ),
        (
            # ⭐⭐ 后端: 可见范围不能被搜索**放宽** ——
            #   普通用户搜别人的会话 ⇒ 不可见的东西不能算。
            r"[8-K] 可见范围被打破(普通用户能搜到别人的会话)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r"^([ \t]+)admin_flag = 1 if is_admin_view else 0\r?$",
            r"\1admin_flag = 1  # 变异: 所有角色都看得到全部",
            ["tests/test_conversation_search.py"],
        ),
        (
            # ⭐ 后端: 搜索后仍按 updated_at DESC 排(与不搜索时同序)。
            r"[8-K] 列表顺序反了(搜索后不再按 updated_at DESC)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r"^([ \t]+)ORDER BY c\.updated_at DESC\r?$",
            # ⚠️ 注释符用 sqlite 认的 `--`(不是 `#`) —— 同 B1: `#` 会把 SQL 弄坏。
            r"\1ORDER BY c.updated_at ASC  -- 变异: 顺序反了",
            ["tests/test_conversation_search.py"],
        ),
        (
            # ⭐ 后端: 英文标题的搜索必须**大小写不敏感** ——
            #   sqlite 的 LIKE 对 ASCII 默认不敏感; 一旦连接打开
            #   case_sensitive_like ⇒ 搜 "zebrafish" 命中不到 "ZebraFish Report"。
            #   ⚠️ 锚点用**8 空格缩进**区分 `_ConnMgr.connect`(8)与
            #   `init_db`(4) —— 同名语句在文件里有两处。
            r"[8-K] LIKE 变成大小写敏感(英文标题搜不到)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            r'^        conn\.execute\("PRAGMA foreign_keys=ON"\)\r?$',
            r'        conn.execute("PRAGMA foreign_keys=ON"); conn.execute("PRAGMA case_sensitive_like=ON")',
            ["tests/test_conversation_search.py"],
        ),
        (
            # ⭐⭐⭐ 前端: 搜索词**必须发给后端** ——
            #   不发 ⇒ 后端返回未过滤的第一页 ⇒ 前端再过滤 = 回到 8-K 的缺陷态。
            r"[8-K] 前端不再把搜索词发给后端(搜索退回客户端过滤)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)const data = await getConversations\(PAGE_SIZE, offset, query\)\r?$",
            r"\1const data = await getConversations(PAGE_SIZE, offset)  // 变异: 不带 q",
            ["tests/conversationSearch.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 过期响应**必须丢弃** ——
            #   防抖只保证"同一串按键只发一次", 但**上一串**的请求可能还在飞
            #   ⇒ 慢响应后到 ⇒ 用旧结果覆盖新结果 ⇒ 界面表现为"搜了新的却看到旧的命中"。
            r"[8-K] 过期响应不再被丢弃(慢的旧响应覆盖新结果)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)if \(seq !== listSeq\) return\r?$",
            r"\1if (false && seq !== listSeq) return  // 变异: 过期响应不丢弃",
            ["tests/conversationSearch.test.tsx"],
        ),
        (
            # ⭐⭐ 前端: 去抖必须**清掉上一个计时器** ——
            #   不清 ⇒ 一串按键发 N 次请求 ⇒ 打爆后端(且结果按响应顺序乱序落地)。
            r"[8-K] 去抖不再清上一个计时器(一串按键发多次请求)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)if \(searchTimer\) clearTimeout\(searchTimer\)\r?$",
            r"\1if (false && searchTimer) clearTimeout(searchTimer)  // 变异: 不清上一个计时器",
            ["tests/conversationSearch.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 服务端返回的行**不得**被前端再过滤一次 ——
            #   服务端已经按 q 过滤过(覆盖全部可见行) ⇒ 前端再过滤一遍
            #   ⇒ 语义被降级成"按**已加载的那一页**过滤" ⇒ 回到 8-K 的缺陷态。
            r"[8-K] 前端对服务端行又过滤了一遍(语义退回已加载页)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            r"^([ \t]+)c\.local_draft === true \? \(c\.title \|\| '新会话'\)\.toLowerCase\(\)\.includes\(q\) : true,\r?$",
            r"\1c.local_draft === true ? (c.title || '新会话').toLowerCase().includes(q) : (c.title || '').toLowerCase().includes(q),  // 变异: 服务端行也过滤",
            ["tests/conversationSearch.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端(G-13): 服务端重载**不能抹掉本地草稿** ——
            #   草稿的 messages 只存在于内存 ⇒ 被替换掉 ⇒ **正在流式输出的
            #   提问与回答一起消失**(数据丢失级)。
            r"[8-K] 服务端重载把本地草稿抹掉(正在流式输出的提问会一起消失)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)conversations: mergeDrafts\(state\.conversations, incoming\),\r?$",
            r"\1conversations: incoming,  // 变异: 本地草稿被抹掉",
            ["tests/conversationSearch.test.tsx"],
        ),
        (
            # ⭐ 前端(G-13): 草稿与服务端行**同 id** 时只能留一行 ——
            #   草稿落库后 clearDraftFlag 还没跑到 ⇒ 两处都有同一个 id。
            r"[8-K] 草稿不按 id 去重(同一条会话出现两行)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)const drafts = current\.filter\(\(c\) => c\.local_draft === true && !incomingIds\.has\(c\.id\)\)\r?$",
            r"\1const drafts = current.filter((c) => c.local_draft === true)  // 变异: 不按 id 去重",
            ["tests/conversationSearch.test.tsx"],
        ),
        (
            # ⭐⭐ 前端: 搜索时**优先**判空 ——
            #   搜一个不存在的词 ⇒ 列表本身变空 ⇒ 走"列表为空"分支
            #   ⇒ 界面说「暂无历史会话」⇒ 用户读作"我的会话全没了"。
            r"[8-K] 搜索优先判空被撤销(搜不到写「暂无历史会话」)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            r"^([ \t]+)\{searching && filtered\.length === 0 \? \(\r?$",
            r"\1{false && searching && filtered.length === 0 ? (  // 变异: 搜索优先判空被撤销",
            ["tests/conversationSearch.test.tsx"],
        ),
        # ============================================================
        # 2026-10-30 批次 8-L: 全站「计数 / 信号」口径
        # ============================================================
        # ⭐ 这一批的病根是**同一个形状**: 界面显示的数, 其实是另一个集合的数。
        #   · 前端拿 .length 当"总数"   ⇒ 超过 limit 时徽标永久封顶
        #   · 前端写死"N 天"           ⇒ 后端窗口一改, 界面就在撒谎
        #   · 大盘绕过后端过滤直接 COUNT ⇒ 与文档管理页不是同一个集合
        #   · 采样被截断却不说         ⇒ 读者以为"全都统计了"
        #   · 渲染层再封一次顶(antd Badge overflowCount) ⇒ 换了个数字继续封顶
        # ⇒ 下面每条变异**只**破坏一个, 好让"变红"能指到具体那条性质。
        (
            # ⭐ 后端: /api/tasks 的 total 退回"这一页的条数" ——
            #   这就是 8-L 头号缺陷(G-14)的原始形态。
            r"[8-L] /api/tasks 的 total 退回这一页的条数(徽标又封顶在 50)",
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r"^([ \t]+)total = repo\.count_tasks\(status=status_filter, employee_id=employee_id\)$",
            r"\1total = len(rows)  # 变异: total 退回这一页的条数",
            ["tests/test_count_semantics.py"],
        ),
        (
            # ⭐ 后端: active_total 恒为 0 ⇒ 员工工作台那句「共 N 个任务，
            #   其中 M 个进行中」的 M 永远是 0(读者会以为任务都没在跑)。
            r"[8-L] /api/tasks 的 active_total 恒为 0(进行中数被吞掉)",
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r"^([ \t]+)active_total = repo\.count_active_tasks\(status=status_filter, employee_id=employee_id\)$",
            r"\1active_total = 0  # 变异: 进行中数恒为 0",
            ["tests/test_count_semantics.py"],
        ),
        (
            # ⭐ 后端: /api/approvals 的 total 退回一页 ⇒
            #   「待我审批 (N)」在待办超过 50 时永久封顶。
            r"[8-L] /api/approvals 的 total 退回这一页的条数",
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r"^([ \t]+)total = repo\.count_approvals\(status=status_filter\)$",
            r"\1total = len(rows)  # 变异: 待批总数退回这一页的条数",
            ["tests/test_count_semantics.py"],
        ),
        (
            # ⭐ 后端: trace 窗口不再按保留期收敛 ⇒ 界面又写「近 30 天」,
            #   而 30 天窗口的后 23 天恒为空(那 23 天是**假的**)。
            r"[8-L] trace 窗口不再按保留期收敛(又声称近 30 天)",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"^([ \t]+)return max\(1, min\(requested, int\(settings\.TRACE_RETENTION_DAYS\)\)\)$",
            r"\1return requested  # 变异: 窗口不再按保留期收敛",
            ["tests/test_count_semantics.py"],
        ),
        (
            # ⭐ 后端: 下发的 window_days 不再是**实际**窗口 ⇒
            #   前端照着它渲染, 于是界面精确地撒了一个谎。
            r"[8-L] aggregate_traces 下发的 window_days 不是实际窗口",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"^([ \t]+)\"window_days\": days,$",
            # ⚠️⚠️ 替换串里要**字面引号**时必须用**单引号**定界符 ——
            #   raw string 里的 \" 是"反斜杠+引号", 写进文件就是语法错误
            #   (registry 自检当场报 "unexpected character after line continuation")。
            r'\1"window_days": 30,  # 变异: 下发的不是实际窗口',
            ["tests/test_count_semantics.py"],
        ),
        (
            # ⭐ 后端: 大盘文档数关掉权限过滤 ⇒ 大盘 4 / 文档页 3,
            #   同一产品两个「文档总数」。
            r"[8-L] 大盘文档数关掉权限过滤(与文档管理页不是同一个集合)",
            BACKEND_ROOT / "app" / "api" / "dashboard.py",
            # ⚠️⚠️ dashboard.py 是 **CRLF** 文件 ⇒ 锚点必须带 `\r?`,
            #   否则命中 0 次 ⇒ 这条变异被**静默跳过**(不是变红!)
            #   ⇒ "那条性质本轮没人验证", 而症状与"一切正常"完全一样。
            r"^([ \t]+)permitted = set\(compute_permitted_doc_ids\(doc_dicts, user_dict\)\)\r?$",
            r'\1permitted = {d["id"] for d in all_docs}  # 变异: 关掉权限过滤',
            ["tests/test_count_semantics.py"],
        ),
        (
            # ⭐ 后端: 趋势图用了另一个窗口 ⇒ 同屏两个「提问量」两个范围。
            #   ⚠️ 改的是**趋势**而不是 KPI: 两者必须相等, 改哪边都该红 ——
            #   守卫守的是"同窗口"这个性质, 不是"哪个是基准"。
            r"[8-L] 大盘趋势图用了另一个窗口(同屏两个提问量两个范围)",
            BACKEND_ROOT / "app" / "api" / "dashboard.py",
            r"^([ \t]+)trend = fill_trend_gaps\(date_counts, days=30\)\r?$",
            r"\1trend = fill_trend_gaps(date_counts, days=45)  # 变异: 趋势用了另一个窗口",
            ["tests/test_count_semantics.py"],
        ),
        (
            # ⭐⭐ 后端: KPI 提问数**不带窗口**(回到全量) —— 这就是 G-17 的原始形态:
            #   同屏三个「提问量」三个范围(KPI 全量 / 趋势 30 天 / 热点采样)。
            #   ⚠️⚠️ 为什么锚点这么长(跨 4 行 + 前瞻):
            #   `WHERE role='user' AND substr(...) >= ?` 这一行在 dashboard.py 里
            #   **出现 4 次**(question_count / trend_rows / hot_q_rows /
            #   window_question_count) ⇒ 短锚点会命中多次(注册表自检会红),
            #   而"命中多次"意味着变异落到哪一处全靠"谁先出现"(不可复现)。
            #   ⇒ 用前瞻把范围锁定在**紧挨 trend_rows 的那一处**(= question_count)。
            #   ⭐ 替换串用**三引号 + 真换行**: 替换是**字面替换**, 不解析 \n ——
            #     raw string 里的 "\n" 会原样进文件 ⇒ 语法错误。
            r"[8-L] 大盘 KPI 提问数不带窗口(回到全量计数)",
            BACKEND_ROOT / "app" / "api" / "dashboard.py",
            (
                r"^([ \t]+)\"WHERE role='user' AND substr\(created_at, 1, 10\) >= \?\",\r?\n"
                r"[ \t]+\(cutoff,\),\r?\n"
                r"[ \t]+\)\.fetchone\(\)\[\"c\"\] or 0\)\r?\n"
                r"[ \t]+trend_rows = conn\.execute\("
            ),
            r'''\1"WHERE role='user' AND ? IS NOT NULL",
            (cutoff,),
        ).fetchone()["c"] or 0)
        trend_rows = conn.execute(
''',
            ["tests/test_count_semantics.py"],
        ),
        (
            # ⭐ 后端: 采样被上限截断却不说 ⇒
            #   读者以为"近 30 天所有提问"都被统计了。
            r"[8-L] 热点采样被截断时不告知",
            BACKEND_ROOT / "app" / "api" / "dashboard.py",
            r"^([ \t]+)hot_truncated = window_question_count > len\(user_contents\)\r?$",
            r"\1hot_truncated = False  # 变异: 采样截断不告知",
            ["tests/test_count_semantics.py"],
        ),
        (
            # ⭐ 前端: store 的 tasksTotal 由 .length 顶替 ⇒
            #   后端把精确总数送到前端, 前端又丢掉(G-14 的原始形态)。
            r"[8-L] 前端 store 的 tasksTotal 由 .length 顶替(徽标又封顶)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)tasksTotal: res\.total,$",
            r"\1tasksTotal: res.tasks.length,  // 变异: total 由 .length 顶替",
            ["tests/countSemantics.test.tsx"],
        ),
        (
            # ⭐ 前端: 审批总数同理 —— 通知抽屉与角标一起封顶。
            r"[8-L] 前端 store 的 approvalsTotal 由 .length 顶替",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)approvalsTotal: res\.total,$",
            r"\1approvalsTotal: res.approvals.length,  // 变异: 待批总数由 .length 顶替",
            ["tests/countSemantics.test.tsx"],
        ),
        (
            # ⭐ 前端: 右下角角标改回数已加载行。
            # ⚠️ 2026-10-30 批次 8-P: 锚点**跟着产品代码搬家**了 ——
            #   8-P 把这一行从 `approvalsTotal` 改成 `pendingApprovalCount`
            #   (口径校验)。性质没变(角标必须用后端给的总数, 不是已加载行数),
            #   变的是**写法** ⇒ 变异锚点要跟着改, 否则它会**静默失明**
            #   (锚点命中 0 次 = 变异从没生效过, 而清单自检会报出来)。
            # ⚠️⚠️ 2026-11-02 批次 8-AA: 锚点**又**跟着搬了一次 ——
            #   8-AA 把 `?? 0` 去掉了(兜底成 0 会把「取不到」算成「真的是 0」),
            #   兜底挪进了 JSX 的 `count={badgeCount ?? 0}`。
            #   ⇒ 性质不变, 写法又变 ⇒ 锚点必须再跟一次。
            r"[8-L] 右下角待审批角标改回数已加载行",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "MessageDock.tsx",
            r"^([ \t]+)const badgeCount = useWorkforceStore\(pendingApprovalCount\)\r?$",
            r"\1const badgeCount = useWorkforceStore((s) => s.approvals.length as number | undefined)  // 变异: 角标退回已加载行数",
            ["tests/messageDock.test.tsx"],
        ),
        (
            # ⭐ 前端: 任务台页签徽标改回数这一页的行数。
            # ⚠️ 2026-10-31 批次 8-T: 锚点**跟着产品改动同步更新** ——
            #   8-T 给徽标加了"取不到时显示 —"的分支, 于是
            #   `label: \`任务台 (${store.tasksTotal})\`` 变成了
            #   `label: \`任务台 (${taskPhase === 'error' ? '—' : store.tasksTotal})\``。
            #   ⇒ 原锚点命中 0 次(静默失效!) ⇒ 锚点必须跟着产品走。
            #   ⭐ 语义不变: 仍然是"徽标改回数这一页的行数"。
            #   ⚠️ 破折号用 `[^']*` 匹配 —— 免得文案一改就静默失配;
            #   而 \1 捕获的是**含破折号的整段前缀**, 替换时原样带回。
            # ⚠️⚠️ 2026-11-02 批次 8-AB: 锚点**第三次**跟着产品改动搬 ——
            #   8-AB 把整段判断收成了共享纯函数:
            #   `label: \`任务台 (${taskPhase === 'error' ? '—' : store.tasksTotal})\``
            #   ⇒ `label: \`任务台 (${countLabel({ count: store.tasksTotal, phase: taskPhase })})\``
            #   ⇒ 旧锚点再次命中 0 次 —— **这正是"改了产品之后早先批次的变异
            #   必须复验"那条纪律的现场**: 锚点静默失效, 症状是"一切正常"。
            #   ⭐ 语义仍然不变: 把总数换成**这一页的行数**。
            r"[8-L] 任务台页签徽标改回数这一页的行数",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)label: `任务台 \(\$\{countLabel\(\{ count: store\.tasksTotal, phase: taskPhase \}\)\}\)`,\r?$",
            r"\1label: `任务台 (${countLabel({ count: store.tasks.length, phase: taskPhase })})`,  // 变异: 徽标退回已加载行数",
            ["tests/countSemantics.test.tsx"],
        ),
        (
            # ⭐ 前端: 员工工作台不校验 scope ⇒ 共享槽位里"别的集合"的数
            #   被当成这个员工的数显示出来。
            r"[8-L] 员工工作台不校验 scope(借用别的集合的数)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"^([ \t]+)const scopeMatches = scope\?\.employee_id === employee\.employee_id$",
            r"\1const scopeMatches = true  // 变异: 不校验 scope",
            ["tests/countSemantics.test.tsx"],
        ),
        (
            # ⭐ 前端: 计数徽标的溢出阈值改回 99 ⇒
            #   137 条待审批被渲染成 "99+" —— 换了个数字继续封顶,
            #   而且同屏出现两个数(抽屉 137 / 角标 99+)。
            r"[8-L] 计数徽标的溢出阈值改回 99(137 又变 99+)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "CountBadge.tsx",
            r"^export const COUNT_OVERFLOW_THRESHOLD = 99999$",
            "export const COUNT_OVERFLOW_THRESHOLD = 99  // 变异: 徽标又封顶在 99",
            ["tests/countBadge.test.tsx"],
        ),
        (
            # ⭐ 前端: 窗口天数写死在 JSX 里 ⇒ 后端窗口一改, 界面就在撒谎
            #   (trace 面板「近 30 天」就是这么来的)。
            r"[8-L] 前端把窗口天数写死在 JSX 里(近 30 天)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DashboardView.tsx",
            r"^([ \t]+)title=\{`近 \$\{data\.window_days\} 天提问趋势`\}$",
            r"\1title={`近 30 天提问趋势`}  // 变异: 窗口天数写死",
            ["tests/countSemantics.test.tsx"],
        ),
        # ============================================================
        # 2026-10-30 批次 8-M: 角色权限矩阵"写了不生效" / 自定义角色权限集为空
        # ============================================================
        # ⭐ 每条只破坏**一个**性质, 好让"变红"能指到具体那条性质。
        (
            # ⭐⭐ 后端: 自定义角色**不查** role_permissions 表 ⇒ 权限集恒为空。
            #   这就是 8-M 的头号缺陷: 该用户所有受保护端点 403、
            #   连 public 文档都检索不到 (全盘不可见)。
            r"[8-M] 自定义角色不查 role_permissions 表(权限集恒为空)",
            BACKEND_ROOT / "app" / "rbac.py",
            r"^([ \t]+)db_perms = _db_role_permissions\(ref\)$",
            r"\1db_perms = None  # 变异: 自定义角色不查表",
            ["tests/test_role_permission_effectiveness.py"],
        ),
        (
            # ⭐ 后端: 系统角色的矩阵不再拒改 ⇒ 直调接口就能改 admin 的权限分配。
            #   界面只读是**前端**那一层; 后端这层一撤, "只靠前端藏按钮"的老毛病
            #   就回来了 (8-M 之前 action:approve 那条注释就是被这种做法坑过)。
            r"[8-M] 系统角色的矩阵不再拒改(前端只读, 后端却能改)",
            BACKEND_ROOT / "app" / "api" / "admin.py",
            (
                r'^([ \t]+)raise HTTPException\(\r?\n'
                r'[ \t]+status_code=409,\r?\n'
                r'[ \t]+detail="系统角色的权限由代码定义 \(app/rbac\.py\), 不可修改",\r?\n'
                r'[ \t]+\)$'
            ),
            r"\1pass  # 变异: 系统角色矩阵不再拒改",
            ["tests/test_role_permission_effectiveness.py"],
        ),
        (
            # ⭐ 后端: 权限目录少一个码 ⇒ 权限矩阵里**勾不到**它 ⇒
            #   自定义角色永远拿不到任务/审批类权限 ("配了也没用")。
            #   8-M 之前 task:read / task:create / action:approve / action:execute
            #   这 4 个码就只存在于硬编码字典里, permissions 表里根本没有。
            r"[8-M] 权限目录少一个码(矩阵里根本勾不到)",
            BACKEND_ROOT / "app" / "api" / "admin.py",
            r'^([ \t]+)\("perm_task_read", "task:read", "查看任务与审批", "task"\),$',
            # ⭐ 整行删掉 (替换成空串) ⇒ 该行变成空行, Python 语法仍合法
            "",
            ["tests/test_role_permission_effectiveness.py"],
        ),
        (
            # ⭐ 后端: 系统角色列表不再返回**生效**的那份权限 ⇒
            #   界面上的"权限数"与用户真实能力对不上 (8-M 之前是 13 vs 17)。
            r"[8-M] 系统角色列表不返回生效权限(界面显示与真实能力对不上)",
            BACKEND_ROOT / "app" / "api" / "admin.py",
            r"^([ \t]+)codes = sorted\(system_role_permissions\(r\[1\]\)\)$",
            r"\1codes = []  # 变异: 系统角色不显示生效权限",
            ["tests/test_role_permission_effectiveness.py"],
        ),
        (
            # ⭐ 后端: 悬空 permission_id 不校验 ⇒ 界面显示"配了"、鉴权查不到那个码。
            r"[8-M] 悬空 permission_id 不校验(配了也不生效)",
            BACKEND_ROOT / "app" / "api" / "admin.py",
            r'^([ \t]+)raise HTTPException\(status_code=400, detail=f"Unknown permission id: \{pid\}"\)$',
            r"\1pass  # 变异: 不校验 permission_id",
            ["tests/test_role_permission_effectiveness.py"],
        ),
        (
            # ⭐ 后端: 最后一个 admin 保护失效 ⇒ 能把唯一的 admin 降级 ⇒
            #   改完没人还有 role:manage ⇒ 永远改不回来 (永久锁死)。
            r"[8-M] 最后一个 admin 保护失效(降级后无人能改回来)",
            BACKEND_ROOT / "app" / "api" / "admin.py",
            r"^([ \t]+)return int\(row\[0\]\) if row else 0$",
            r"\1return 1  # 变异: 总是以为还有别的 admin",
            ["tests/test_role_permission_effectiveness.py"],
        ),
        (
            # ⭐ 后端: 悬空 role_id 不校验 ⇒ "配了角色"但那个角色解析不出权限。
            r"[8-M] 悬空 role_id 不校验(配了角色也没权限)",
            BACKEND_ROOT / "app" / "api" / "admin.py",
            r'^([ \t]+)raise HTTPException\(status_code=400, detail=f"Unknown role id: \{rid\}"\)$',
            r"\1pass  # 变异: 不校验 role_id",
            ["tests/test_role_permission_effectiveness.py"],
        ),
        (
            # ⭐⭐ 后端: 矩阵改了**不落库** ⇒ 权限不更新 ⇒
            #   "改了矩阵没生效" 的原始形态 (8-M 的正主)。
            #   ⚠️ 动的是 INSERT 那几行(不是 DELETE) ⇒ 不会撞 UNIQUE 约束,
            #   500; 结果是"矩阵变空" ⇒ 权限真的不变 ⇒ 红因指向的正是那条性质。
            r"[8-M] 矩阵改了但不落库(权限不更新)",
            BACKEND_ROOT / "app" / "api" / "admin.py",
            (
                r"^([ \t]+)c\.execute\(\r?\n"
                r'[ \t]+"INSERT INTO role_permissions \(role_id, permission_id\) VALUES \(\?, \?\)\",\r?\n'
                r"[ \t]+\(role_id, pid\),\r?\n"
                r"[ \t]+\)$"
            ),
            r"\1pass  # 变异: 矩阵改了但不落库",
            ["tests/test_role_permission_effectiveness.py"],
        ),
        (
            # ⭐⭐ 后端: 「空权限集」被当成显式的"零权限" ⇒
            #   直接 new 出来的 UserContext (permissions 默认空集) 变成零权限用户
            #   ⇒ 连 public 文档都看不到 (实测: 8-M 第一版大盘「文档总数」= 0)。
            #   判据必须是**键在不在**, 不是"空不空"。
            r"[8-M] 空权限集被当成显式零权限(零权限用户看不到任何文档)",
            BACKEND_ROOT / "app" / "permissions" / "user_dict.py",
            r"^([ \t]+)if perms:$",
            r"\1if perms is not None:  # 变异: 空集也带上",
            ["tests/test_role_permission_effectiveness.py"],
        ),
        (
            # ⭐ 前端: 系统角色的勾选框不再禁用 ⇒ 界面又许诺"这里能改"。
            # ⚠️ RoleManager.tsx 是 **CRLF** 文件 ⇒ 锚点必须带 `\r?`,
            #   否则命中 0 次 ⇒ 这条变异被**静默跳过**(不是变红!)。
            # ⭐⭐⭐ 批次 8-Z: 锚点**跟着属性搬家**(8-E 纪律) ——
            #   8-Z 把 `disabled={disabled}` 改成 `disabled={disabled || permissionsError !== null}`
            #   ⇒ 锚点不跟 ⇒ `--check-anchors` 命中 0 次 ⇒ 这条变异**静默失效**
            #   ⇒ 实测: 改完产品的同一轮自检当场抓到了这一处。
            r"[8-M] 前端系统角色的权限矩阵仍可勾(界面许诺做不到的事)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "RoleManager.tsx",
            r"^([ \t]+)<CheckboxGroup value=\{selected\} onChange=\{onChange\} disabled=\{disabled \|\| permissionsError !== null\}>\r?$",
            r"\1<CheckboxGroup value={selected} onChange={onChange}>",
            ["tests/rolePermissions.test.tsx"],
        ),
        (
            # ⭐ 前端: 保存系统角色时**仍然提交** permission_ids ⇒
            #   后端会拒(409), 而界面表现为"保存失败" ⇒ 用户以为系统坏了。
            r"[8-M] 前端保存系统角色时仍发 permission_ids(后端会拒)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "RoleManager.tsx",
            r"^([ \t]+)else \{ delete data\.permission_ids \}\r?$",
            # ⭐ 整行删掉 ⇒ data 里保留 permission_ids ⇒ 提交时带上它
            "",
            ["tests/rolePermissions.test.tsx"],
        ),
        # ============================================================
        # 2026-10-30 批次 8-N: 界面把系统内部标识/原始枚举当人话显示
        # ============================================================
        # ⭐ 每条只破坏**一个**性质, 好让"变红"能指到具体那条性质。
        (
            # ⭐ 后端: 用户名解析只认 user_id 一套口径 ⇒ 存量 username 那一半
            #   永远显示成裸 id (库里两套口径都落过, 见 tasks/approval.py 的注释)。
            r"[8-N] 用户名解析只认 user_id 一套口径(存量 username 解析不出)",
            BACKEND_ROOT / "app" / "auth" / "user_repo.py",
            r"^([ \t]+)name = by_id\.get\(ref\) or by_name\.get\(ref\)$",
            r"\1name = by_id.get(ref)  # 变异: 只认 user_id 一套口径",
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 后端: 解析不出来的引用也给占位名 ⇒ 界面会显示一个**编出来的**名字。
            #   "猜一个名字"比"显示原始值"更糟 —— 后者至少是真的。
            r"[8-N] 解析不出来的引用也给占位名(界面显示编出来的名字)",
            BACKEND_ROOT / "app" / "auth" / "user_repo.py",
            r"^([ \t]+)if name:$",
            r"\1if True:  # 变异: 认不出来也给占位名",
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 后端: user: 前缀不剥 ⇒ "user:<id>" 整串被当键去查 ⇒ 解析不出来。
            r"[8-N] user: 前缀不剥(带前缀的 actor 解析不出来)",
            BACKEND_ROOT / "app" / "tasks" / "display.py",
            r"^([ \t]+)user_pairs\.append\(\(ref, ref\[len\(_USER_PREFIX\) :\]\)\)$",
            r"\1user_pairs.append((ref, ref))  # 变异: 不剥 user: 前缀",
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 后端: 保留标识(system/queue/unknown)不直译 ⇒ 界面上摆 "system"。
            r"[8-N] 保留标识不直译(system 原样漏到界面)",
            BACKEND_ROOT / "app" / "tasks" / "display.py",
            r"^([ \t]+)out\[ref\] = RESERVED_ACTOR_LABELS\[ref\]$",
            r"\1out[ref] = ref  # 变异: 保留标识不直译",
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 后端: employee: actor 不解析成员工显示名 ⇒ 时间线摆 "employee:hr"。
            r"[8-N] employee actor 不解析成员工显示名(界面摆 employee:hr)",
            BACKEND_ROOT / "app" / "tasks" / "display.py",
            r"^([ \t]+)display = names\.get\(eid\)$",
            r"\1display = None  # 变异: employee actor 不解析",
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 后端: 审批列表不 JOIN tasks ⇒ task_title 恒空 ⇒
            #   审批中心的「任务」列退回裸 task_id。
            r"[8-N] 审批列表不 JOIN tasks(task_title 恒空)",
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            r"a\.expires_at AS expires_at, a\.created_at AS created_at, t\.title AS task_title ",
            r"a.expires_at AS expires_at, a.created_at AS created_at, NULL AS task_title ",
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 后端: 审批列表改用 INNER JOIN ⇒ 任务行一丢, **整条待办消失** ——
            #   少一条待办比显示半条更危险。
            r"[8-N] 审批列表改用 INNER JOIN(任务行缺失时整条待办消失)",
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            r'^([ \t]+)"LEFT JOIN tasks t ON t\.task_id = a\.task_id"$',
            r'\1"JOIN tasks t ON t.task_id = a.task_id"',
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 后端: API 层不补显示名 ⇒ 界面只能显示裸 id。
            r"[8-N] API 层不补显示名(界面只能显示裸 id)",
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r'^([ \t]+)r\[f"\{k\}_name"\] = resolved\.get\(str\(raw\)\) if raw else None$',
            r'\1r[f"{k}_name"] = None  # 变异: 不补显示名',
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 后端: 图谱总数用**加载数**冒充 ⇒ 截断被藏起来, "全量"继续撒谎。
            r"[8-N] 图谱总数用加载数冒充(截断被藏起来)",
            BACKEND_ROOT / "app" / "kg" / "queries.py",
            r'^([ \t]+)total_node_count = int\(count_record\["total"\]\) if count_record else 0$',
            r"\1total_node_count = len(nodes)  # 变异: 用加载数冒充总数",
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 后端: 总数算不出来时写 0 ⇒ 0 会被界面读成"图谱是空的"
            #   (把一次数据库故障演成"图谱本来就这么小")。
            r"[8-N] 图谱总数算不出来时写 0(把故障伪装成空图)",
            BACKEND_ROOT / "app" / "kg" / "queries.py",
            r"^([ \t]+)total_node_count: int \| None = None$",
            r"\1total_node_count: int | None = 0  # 变异: 算不出来写 0",
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 前端: 动作状态文案表少一个键 ⇒ 那个状态以英文原样漏到界面。
            #   跨源守卫(backend/tests/tasks/test_display_names.py::N7)会红。
            r"[8-N] 前端动作状态文案表少一个键(该状态以英文原样漏到界面)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)PENDING_APPROVAL: '待审批',\r?\n",
            r"",
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 前端: 任务来源文案表少一个键(demo) ⇒ 演示任务的来源列摆裸 "demo"。
            r"[8-N] 前端任务来源文案表少一个键(demo 以英文原样漏到界面)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)demo: '演示数据',\r?\n",
            r"",
            ["tests/tasks/test_display_names.py"],
        ),
        (
            # ⭐ 前端: 动作账本的「结果」列不再翻中文 ⇒ 英文枚举原样漏到界面。
            r"[8-N] 前端动作结果列不再翻中文(英文枚举原样漏到界面)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)<SemanticTag tone=\{actionTone\(v\)\}>\{ACTION_LABELS\[v\] \?\? v\}</SemanticTag>\r?$",
            r"\1<SemanticTag tone={actionTone(v)}>{v}</SemanticTag>",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # ⭐ 前端: 审批「发起人」不再用人名 ⇒ 回落到裸 user_id。
            r"[8-N] 前端审批发起人不再用人名(回落到裸 id)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)const name = a\?\.requested_by_name$",
            r"\1const name = a?.requested_by",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # ⭐ 前端: 审批「任务」列不再用后端 JOIN 的标题 ⇒ 回落到裸 task_id。
            r"[8-N] 前端审批任务列不再用后端 JOIN 的标题(回落到裸 task_id)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)\{a\?\.task_title \?\? t\?\.title \?\? v\}$",
            r"\1{t?.title ?? v}",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # ⭐ 前端: 任务台「来源」列不再翻中文。
            r"[8-N] 前端任务台来源列不再翻中文(原始枚举漏到界面)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)render: \(v: string\) => <Tag>\{SOURCE_LABELS\[v\] \?\? v\}</Tag>,\r?$",
            r"\1render: (v: string) => <Tag>{v}</Tag>,",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # ⭐ 前端: 员工工作台的时间线不再用人名。
            r"[8-N] 前端员工工作台时间线不再用人名(裸 actor 漏到界面)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"^([ \t]+)\{ev\.actor_name \?\? ev\.actor\}$",
            r"\1{ev.actor}",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # ⭐ 前端: 图谱 tooltip 的"全量"用加载数冒充 ⇒ G-19 复发。
            r"[8-N] 前端图谱 tooltip 用加载数冒充全量(G-19 复发)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "graphStatsTitle.ts",
            r"^([ \t]+)const total = stats\?\.total_node_count$",
            r"\1const total = stats?.node_count",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # ⭐ 前端: 员工工作台**跨任务流水**的「结果」列不再翻中文。
            #   ⚠ 员工工作台有**两个**动作表(任务页签里的「动作账本」+ 第三个页签的
            #     「动作账本」)。只修一个 = 修了一处、另一处照旧。
            r"[8-N] 前端跨任务流水的结果列不再翻中文(英文枚举原样漏到界面)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            # ⚠ 锚点用**写死的 28 格缩进**定位"跨任务流水"那一张表 ——
            #   另一个动作表的同一行是 24 格 ⇒ 用 `[ \t]+` 会命中两处(≥2 次 = 变异落到哪一处全靠"谁先出现")。
            r"^([ ]{28})\{ACTION_LABELS\[s\] \?\? s\}$",
            r"\1{s}",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # ⭐ 前端: 编排页的「结局」列不再翻中文(同表「风险档」列已是中文)。
            r"[8-N] 前端编排页的结局列不再翻中文(英文枚举原样漏到界面)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "OrchestrationPage.tsx",
            r"^([ \t]+)<SemanticTag tone=\{actionTone\(v\)\}>\{ACTION_LABELS\[v\] \?\? v\}</SemanticTag>$",
            r"\1<SemanticTag tone={actionTone(v)}>{v}</SemanticTag>",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # ⭐ 前端: 编排页事件流水里的 actor 不再用人名 ⇒ 内部标识摊给读者。
            r"[8-N] 前端编排页事件流水不再用人名(裸 actor 漏到界面)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "OrchestrationPage.tsx",
            r"^([ \t]+)const meta = \[e\.actor_name \?\? e\.actor, e\.reason\]\.filter\(Boolean\)\.join\(' · '\)$",
            r"\1const meta = [e.actor, e.reason].filter(Boolean).join(' · ')",
            ["tests/displayNames.test.tsx"],
        ),
        # ============================================================
        # 2026-10-30 批次 8-O: 界面显示的权限 == 后端实际生效的
        # ============================================================
        # ⭐ 每条只破坏**一个**性质, 好让"变红"能指到具体那条性质。
        #   根因: 前端按**角色名**判断能力, 后端按**权限码**判断 ⇒ 两套口径。
        #   自定义角色的 roles 里是 role_<hex12> ⇒ 按角色名判时一个能力都判不出来,
        #   而后端是放行的 ⇒ 界面显示的权限与实际生效的权限脱节。
        (
            # ⭐ 后端: 登录响应不下发权限码 ⇒ 前端只能按角色名猜
            #   ⇒ 自定义角色一个能力都判不出来(而它明明有权限)。
            r"[8-O] 登录响应不下发权限码(前端只能按角色名猜)",
            BACKEND_ROOT / "app" / "auth" / "providers.py",
            r'^([ \t]+)"permissions": sorted\(resolve_user_permissions\(role_ids\)\),$',
            r'\1"permissions": [],  # 变异: 不下发权限码',
            ["tests/test_permission_capability_visibility.py"],
        ),
        (
            # ⭐ 后端: /me 不下发权限码 ⇒ 刷新页面也拿不到最新权限。
            r"[8-O] /me 不下发权限码(刷新页面拿不到最新权限)",
            BACKEND_ROOT / "app" / "api" / "auth.py",
            r"^([ \t]+)permissions=sorted\(user\.permissions\),$",
            r"\1permissions=[],  # 变异: /me 不下发权限码",
            ["tests/test_permission_capability_visibility.py"],
        ),
        (
            # ⭐ 后端: 角色显示名不解析 ⇒ 界面退化成裸 role_<hex12>。
            r"[8-O] 角色显示名不解析(界面退化成裸 role id)",
            BACKEND_ROOT / "app" / "auth" / "user_repo.py",
            r"^([ \t]+)out\[ref\] = by_key\[ref\]$",
            r"\1out[ref] = ref  # 变异: 显示名不解析",
            ["tests/test_permission_capability_visibility.py"],
        ),
        (
            # ⭐ 前端: 审批状态中文表少一个键 ⇒ 那个状态以英文原文漏到界面上。
            #   (由**跨源守卫**读后端 repo.py::APPROVAL_STATUSES 抓住)
            r"[8-O] 前端审批状态中文表少一个键(英文原样漏到界面)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)expired: '已过期',$",
            r"\1expired_at: '已过期',  // 变异: 审批状态表少一个键",
            ["tests/test_permission_capability_visibility.py"],
        ),
        (
            # ⭐ 前端: 视图门控改回按**角色名** ⇒ 与后端的权限码口径脱节。
            r"[8-O] 视图门控改回按角色名(与后端权限码口径脱节)",
            BACKEND_ROOT.parent / "frontend" / "src" / "views.ts",
            r"^([ \t]+)requiresPermission: 'role:manage',$",
            r"\1requiresPermission: 'admin',  // 变异: 改回按角色名门控",
            ["tests/permissionVisibility.test.tsx"],
        ),
        (
            # ⭐ 前端: canSee 拿角色名去比权限码 ⇒ 权限码永远匹配不上。
            r"[8-O] canSee 拿角色名比权限码(那个视图永远看不见)",
            BACKEND_ROOT.parent / "frontend" / "src" / "views.ts",
            r"^([ \t]+)return !!permissions\?\.includes\(req\)$",
            r"\1return !!permissions?.includes('admin')  // 变异: 拿角色名比权限码",
            ["tests/permissionVisibility.test.tsx"],
        ),
        (
            # ⭐ 前端: 权限码**打错一个字** ⇒ 那个能力永远静默不出现。
            #   (跨源守卫读后端权限目录核对 ⇒ 这条会红)
            r"[8-O] 前端权限码打错字(那个能力永远静默不出现)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)const canCreateTask = !!userPermissions\?\.includes\('task:create'\)$",
            r"\1const canCreateTask = !!userPermissions?.includes('task:creat')  // 变异: 权限码打错字",
            [
                "tests/permissionVisibility.test.tsx",
                "tests/test_permission_capability_visibility.py",
            ],
        ),
        (
            # ⭐ 前端: 角色徽标不查显示名 ⇒ 界面上摆裸 role_<hex12>。
            r"[8-O] 角色徽标不查显示名(界面摆裸 role id)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "UserMenu.tsx",
            r"^([ \t]+)\{roleLabel\(user, r\)\}$",
            r"\1{r}  // 变异: 角色徽标不查显示名",
            ["tests/permissionVisibility.test.tsx"],
        ),
        (
            # ⭐ 前端: 通知抽屉不分三态 ⇒ 把「没权限看」演成「没有待办」。
            r"[8-O] 通知抽屉不分三态(把没权限演成没有待办)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "NotificationDrawer.tsx",
            r"^([ \t]+)\{approvalsForbidden \? \($",
            r"\1{approvalsForbidden && approvals.length > 0 ? (  // 变异: 不分三态",
            ["tests/permissionVisibility.test.tsx"],
        ),
        (
            # ⭐ 前端: 通知抽屉摊裸 task_id。
            r"[8-O] 通知抽屉摊裸 task_id(任务列显示内部标识)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "NotificationDrawer.tsx",
            r'^([ \t]+)<span className="notification-item-title">\{a\.task_title \?\? a\.task_id\.slice\(0, 12\)\}</span>$',
            r'\1<span className="notification-item-title">{a.task_id.slice(0, 12) /* 变异: 摊裸 task_id */}</span>',
            ["tests/permissionVisibility.test.tsx"],
        ),
        (
            # ⭐ 前端: 通知抽屉的审批状态不翻中文 ⇒ 英文枚举漏到界面。
            r"[8-O] 通知抽屉的审批状态不翻中文(英文枚举漏到界面)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "NotificationDrawer.tsx",
            r"^([ \t]+)<SemanticTag tone=\"var\(--warning\)\">\{APPROVAL_LABELS\[a\.status\] \?\? a\.status\}</SemanticTag>$",
            r'\1<SemanticTag tone="var(--warning)">{a.status /* 变异: 状态不翻中文 */}</SemanticTag>',
            ["tests/permissionVisibility.test.tsx"],
        ),
        (
            # ⭐ 前端: 任务台时间线显示裸 actor (8-N 漏掉的第三个渲染点)。
            r"[8-O] 前端任务台时间线显示裸 actor(8-N 漏掉的第三个渲染点)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)\{ev\.actor_name \?\? ev\.actor\}$",
            r"\1{ev.actor /* 变异: 裸 actor 漏到界面 */}",
            ["tests/permissionVisibility.test.tsx"],
        ),
        (
            # ⭐ 前端: 不再拉 /me ⇒ 角色改了要重新登录才看得到。
            r"[8-O] 前端不再拉 /me(角色改了要重新登录才看得到)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "auth.ts",
            r"^([ \t]+)const me = await apiCurrentUser\(\)$",
            r"\1const me = await Promise.resolve(null as never)  // 变异: 不再拉 /me",
            ["tests/permissionVisibility.test.tsx"],
        ),
        # ============================================================
        # 2026-10-30 批次 8-P: 界面不许许诺做不到的事
        # ============================================================
        # ⭐ 每条只破坏**一个**性质, 好让"变红"能指到具体那条性质。
        #   本批的共同形状: 界面上**许诺**了它做不到的事 ——
        #     · 选了不起作用的筛选器 / 没有 onClick 的死按钮
        #     · 写死的第二份真相源(窗口 / 时限 / 份数)
        #     · 指向**另一个集合**的数(「待批 N」没有口径)
        #     · 会腐化的实测数(拿过期成绩当现状)
        #   这一族的共同点: **机制层面一切正常**(端点通、按钮在、字段有),
        #   效果层面全错 ⇒ 守卫必须打**效果**, 不能打机制。
        (
            # ⭐ 后端: 名册统计不下发窗口天数 ⇒ 前端只能写死窗口。
            r"[8-P] 名册统计不下发窗口天数(前端只能写死窗口)",
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            r'^([ \t]+)"window_days": EMPLOYEE_STATS_WINDOW_DAYS,\r?$',
            r'\1"window_days_removed": EMPLOYEE_STATS_WINDOW_DAYS,  # 变异: 不下发窗口天数',
            ["tests/test_promise_honesty.py"],
        ),
        (
            # ⭐ 后端: 兜底 stats 形状不含窗口 ⇒ 两个端点字段集不一致。
            r"[8-P] 兜底 stats 形状不含窗口(两个端点字段集不一致)",
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            r'^([ \t]+)"window_days": EMPLOYEE_STATS_WINDOW_DAYS,\r?$',
            r'\1"window_days_removed": EMPLOYEE_STATS_WINDOW_DAYS,  # 变异: 兜底形状不含窗口',
            ["tests/test_promise_honesty.py"],
        ),
        (
            # ⭐⭐⭐ 后端: 改窗口常量而**字段名没改** ⇒ done_7d 里装的是别的窗口的数。
            #   (机械守卫: 字段名里嵌着的数字必须与常量一致)
            r"[8-P] 窗口常量改了而字段名没改(字段名在说谎)",
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            r"^EMPLOYEE_STATS_WINDOW_DAYS = 7\r?$",
            r"EMPLOYEE_STATS_WINDOW_DAYS = 30  # 变异: 改常量不改字段名",
            ["tests/test_promise_honesty.py"],
        ),
        (
            # ⭐ 后端: 转人工事件不下发时限 ⇒ 前端只能自己写死。
            r"[8-P] 转人工事件不下发时限(前端只能自己写死)",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r'^([ \t]+)"sla_text": _DOMAIN\.transfer\.sla_text,\r?$',
            r'\1"sla_text_removed": _DOMAIN.transfer.sla_text,  # 变异: 不下发时限',
            ["tests/test_promise_honesty.py"],
        ),
        (
            # ⭐ 后端: profile 不承诺时限 ⇒ 界面本该不显示任何时限。
            r"[8-P] profile 不承诺时限(界面本该不显示任何时限)",
            BACKEND_ROOT / "app" / "domain" / "profiles" / "it_support.py",
            r'^[ \t]+sla_text="受理人会在 30 分钟内（紧急故障 15 分钟）与您联系",\r?$',
            r'\1sla_text="",  # 变异: 不承诺时限',
            ["tests/test_promise_honesty.py"],
        ),
        (
            # ⭐⭐⭐ 后端: profile 的 next_steps 承诺**界面上不存在的入口**
            #   (【拓展】页压根没有新建工单 ⇒ 承诺链是断的)。
            r"[8-P] profile 承诺了不存在的入口(【拓展】页新建工单)",
            BACKEND_ROOT / "app" / "domain" / "profiles" / "it_support.py",
            r'^([ \t]+)"2\. 把问题的\*\*系统 / 错误码 / 影响范围\*\*补充在对话里，受理人接手更快\\n"\r?$',
            r'\1"2. 或在【拓展】页新建工单\n"  # 变异: 承诺不存在的入口',
            ["tests/test_promise_honesty.py"],
        ),
        (
            # ⭐⭐⭐ 前端: 名册卡写死窗口 ⇒ 第二份真相源(两个渲染点之一)。
            r"[8-P] 前端名册写死窗口(第二份真相源 · 渲染点一)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeesRoster.tsx",
            r"^([ \t]+)\{showDone && <>\{win\} 日完成 \{stats\.done_7d\}</>\}\r?$",
            r"\1{showDone && <>{7} 日完成 {stats.done_7d}</>}",
            [
                "tests/promiseHonesty.test.tsx",
                "tests/test_promise_honesty.py",
            ],
        ),
        (
            # ⭐⭐⭐ 前端: 办公室抽屉写死窗口 ⇒ 第二个渲染点(8-N 的教训)。
            r"[8-P] 前端办公室抽屉写死窗口(第二份真相源 · 渲染点二)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeEmployeeDrawer.tsx",
            r"^([ \t]+)<Stat label=\{`\$\{detail\.stats\.window_days\} 日完成`\} value=\{detail\.stats\.done_7d\} />\r?$",
            r"\1<Stat label={`7 日完成`} value={detail.stats.done_7d} />",
            [
                "tests/promiseHonesty.test.tsx",
                "tests/test_promise_honesty.py",
            ],
        ),
        (
            # ⭐⭐⭐ 前端: 转人工卡片写死时限 ⇒ 显示后端可能已不承诺的那句话。
            r"[8-P] 前端转人工卡片写死时限(显示后端没承诺的话)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TransferHandoff.tsx",
            r"^([ \t]+)\{transfer\.slaText \? ` · \$\{transfer\.slaText\}` : ''\}\r?$",
            r"\1{' · 紧急故障 15 分钟内响应'}",
            [
                "tests/promiseHonesty.test.tsx",
                "tests/test_promise_honesty.py",
            ],
        ),
        (
            # ⭐⭐⭐ 前端: 转人工卡片摆回「新建工单」⇒ 承诺了不存在的入口。
            r"[8-P] 转人工卡片摆回新建工单(承诺不存在的入口)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TransferHandoff.tsx",
            r"^([ \t]+)拨打 \{transfer\.hotline\}\r?$",
            r"\1新建工单",
            [
                "tests/promiseHonesty.test.tsx",
                "tests/test_promise_honesty.py",
            ],
        ),
        (
            # ⭐⭐⭐ 前端: 转人工卡片的按钮没有可执行动作(死按钮)。
            r"[8-P] 转人工卡片的按钮没有可执行动作(死按钮)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TransferHandoff.tsx",
            r"^([ \t]+)href=\{`tel:\$\{transfer\.hotline\}`\}\r?$",
            r'\1data-testid="dead-button"',
            [
                "tests/promiseHonesty.test.tsx",
                "tests/test_promise_honesty.py",
            ],
        ),
        (
            # ⭐⭐⭐ 前端: 文档管理器摆回写死的份数(后端没有"份数"这个概念)。
            r"[8-P] 文档管理器摆回写死的份数(那些数字是编的)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentManager.tsx",
            r"^([ \t]+)后端暂无分组能力, 暂不过滤\r?$",
            r"\1IT 支持组 · 78 份",
            [
                "tests/promiseHonesty.test.tsx",
                "tests/test_promise_honesty.py",
            ],
        ),
        (
            # ⭐⭐ 前端: 「权限」段不挂演示档角标 ⇒ 纯前端 state 被摆成真实配置。
            r"[8-P] 权限段不挂演示档角标(纯前端 state 被摆成真实配置)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "RetrievalConfigDrawer.tsx",
            r'<SectionLabel label="权限" badge />',
            r'<SectionLabel label="权限" />',
            ["tests/promiseHonesty.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 审批待办不做在飞去重 ⇒ 开一次抽屉打两次端点。
            r"[8-P] 审批待办不做在飞去重(开一次抽屉打两次端点)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)const inflight = approvalsInFlight\.get\(status\)\r?$",
            r"\1const inflight: Promise<void> | null = null  // 变异: 不做在飞去重",
            ["tests/promiseHonesty.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 「待批 N」不校验口径 ⇒ 显示的是**另一个集合**的数。
            r"[8-P] 待批 N 不校验口径(显示的是另一个集合的数)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)if \(!state\.approvalsScope \|\| state\.approvalsScope\.status !== 'pending'\) return null\r?$",
            r"\1return state.approvalsTotal  // 变异: 不校验口径",
            # ⭐⭐⭐ 2026-11-02 批次 8-AA: 这条变异**跨文件共享** ——
            #   8-AA 的新守卫文件里也有一条「口径不是 pending ⇒ null」的用例,
            #   而它的专属变异就是这一条(不另造: 口径规则只写一处, 造第二条
            #   变异只会让同一条规则有两个"锚点" ⇒ 迟早漂)。
            ["tests/promiseHonesty.test.tsx", "tests/approvalCountUnknown.test.tsx"],
        ),
        (
            # ⭐⭐ 前端: 观测快照放回某一轮的实测成绩 ⇒ 拿过期成绩当现状。
            #   ⚠️ 2026-10-31 批次 8-S: 锚点**跟着产品改动同步更新** ——
            #     8-S 给 metrics 加了稳定语义键 `key`, 这一行变成了
            #     `{ key: 'threshold', label: '意图门禁', value: '≥95% ...' }`。
            #   ⇒ 锚点漂移是**静默失效**: 不更新它, 这条变异会变成 no-op,
            #     而"变异后仍绿"会被读成"守卫没在守"(8-Q 那条纪律)。
            r"[8-P] 观测快照放回某一轮的实测成绩(拿过期成绩当现状)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "ObservabilityPage.tsx",
            r"^([ \t]+)\{ key: 'threshold', label: '意图门禁', value: '≥95% \(只算非对抗档\)' \},\r?$",
            r"\1{ key: 'threshold', label: '意图门禁', value: '91.7%' },",
            [
                "tests/promiseHonesty.test.tsx",
                "tests/test_promise_honesty.py",
            ],
        ),
        (
            # ⭐⭐ 样式层: 多一条没人用的类规则 ⇒ 死规则是误判的温床。
            r"[8-P] 样式层多一条死规则(死规则是误判的温床)",
            BACKEND_ROOT.parent / "frontend" / "src" / "styles" / "tokens.css",
            r"^\.status-ring-live    \{ box-shadow: var\(--glow-live\); \}\r?$",
            r".status-ring-live    { box-shadow: var(--glow-live); } .shimmer-brand { box-shadow: var(--brand-text); }",
            ["tests/deadCssClassGuard.test.ts"],
        ),
        # ============================================================
        # 2026-10-31 批次 8-Q: 同一份数据的每个渲染点都要同一口径
        # ============================================================
        # ⭐ 8-Q 的主题是**判据本身**要升级:
        #   8-O 的判据是「该组件被某个测试 import 过」⇒ 那是一条**弱代理**,
        #   而 8-Q 查出的活缺陷恰恰**既在清单里、又被 import 过**
        #   ⇒ 那条判据**结构上就抓不到它**。
        # ⇒ 8-Q 换成三层: ①推导式(清单 == 从源码推导的结果)
        #   ②效果级(每个渲染点必须走该族的真相源) ③元守卫(清单只许住一处)。
        (
            # ⭐⭐⭐ 前端: 编排页事件流水里的**状态**摊成裸英文枚举(8-Q G-44)。
            #   背景: 8-N 修了同一处的 **actor**(人名), 8-O 补了第三个渲染点,
            #   而**状态枚举**从来没被管过 ⇒ 任务台/员工工作台都走 STATUS_LABELS,
            #   只有编排页这一处是原文插值 ⇒ 同一条时间线两个口径。
            #   ⭐ 变异只破坏**一个**性质(from_status), to_status 保持查表 ——
            #   这样"变红"能指到具体那条性质, 而不是"整块都不查表了"。
            r"[8-Q] 编排页事件流水摊裸状态枚举(G-44)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "OrchestrationPage.tsx",
            r"^([ \t]+)\? `\$\{STATUS_LABELS\[e\.from_status as TaskStatus\] \?\? e\.from_status\} → \$\{\r?$",
            r"\1? `${e.from_status} → ${",
            [
                "tests/test_render_point_consistency.py",
                "tests/displayNames.test.tsx",
            ],
        ),
        (
            # ⭐⭐⭐ 前端: 审批 toast 的**兜底分支**摊裸审批状态(8-Q G-45)。
            #   背景: 点「批准」但后端返回的不是 approved/expired 时, toast 走
            #   「审批单当前状态: X, 未变更」那条分支 ⇒ X 必须走 APPROVAL_LABELS。
            #   ⚠️ 锚点必须**唯一**: 这段模板在批准分支与拒绝分支里**逐字相同**
            #   ⇒ 只能靠上面那行**独有的**「不能再批」来区分(拒绝分支是「不能再拒」)。
            #     捕获组把"到目标行之前"整段兜住 ⇒ 替换时原样回填。
            r"[8-Q] 审批 toast 摊裸审批状态(G-45)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"(message\.warning\('该审批单已过期, 不能再批'\)\r?\n[ \t]+\} else \{\r?\n[ \t]+message\.info\(\r?\n[ \t]+)`审批单当前状态: \$\{APPROVAL_LABELS\[row\.status\] \?\? row\.status\}, 未变更`",
            r"\1`审批单当前状态: ${row.status}, 未变更`",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 拒绝 toast 摊裸动作枚举(8-Q G-46)。
            #   ⚠️ 替换串**保留**「动作状态将标记为」这半句 ——
            #   效果层用例是**先**用这半句定位那条 toast 的; 把它一起删掉的话,
            #   用例会变成"找不到 toast"(断言锚点错), 而不是"出现了裸英文 REJECTED"。
            r"[8-Q] 拒绝 toast 摊裸动作枚举(G-46)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)message\.info\(`已拒绝, 动作状态将标记为「\$\{ACTION_LABELS\.REJECTED\}」`\)\r?$",
            r"\1message.info(`已拒绝, 动作状态将标记为 REJECTED`)",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 共享层: 扫描范围漏掉 shell/ ⇒ 推导出的渲染点少了几个
            #   ⇒ 手写清单与推导结果**对不上** ⇒ 推导式判据(对账)立刻红。
            #   ⭐ 这条同时证明: 「扫描范围」这个**元参数**是被真的对账着的,
            #   不是"写了就没人看"(8-O 那份清单硬过滤 components/ 前缀,
            #   shell/ 下 4 个渲染点与 App.tsx **永远进不了任何清单**)。
            r"[8-Q] 渲染点扫描漏掉 shell/(清单与推导对不上)",
            BACKEND_ROOT / "tests" / "render_points.py",
            r'^SCAN_ROOTS: tuple\[str, \.\.\.\] = \("components", "shell"\)\r?$',
            'SCAN_ROOTS: tuple[str, ...] = ("components",)  # 变异: 扫描漏掉 shell/',
            ["tests/test_render_point_consistency.py"],
        ),
        (
            # ⭐⭐⭐ 前端: 审计表的**风险档列**不查标签表 ⇒ 摊裸英文枚举。
            #   ⭐ 这条同时证明 8-Q 顺手修掉的那个**空判据**是真的被修掉了:
            #     判据原先是 requires_field("RISK_LABELS") —— 只要 import 行里
            #     出现过这个名字就**恒真** ⇒ 把查表整个删掉也照样通过。
            #     现在换成 requires_lookup_property(要求真的 `RISK_LABELS[...]` 表达式)
            #     ⇒ 这条变异才会红。
            r"[8-Q] 审计表风险档不查标签表(查表判据不是空判据)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "OrchestrationPage.tsx",
            r"^([ \t]+)\{RISK_LABELS\[v\]\?\.text \?\? v\}\r?$",
            r"\1{v}",
            ["tests/test_render_point_consistency.py"],
        ),
        (
            # ⭐⭐⭐ 元守卫: 渲染点路径**硬编码**在测试文件里(清单只许住一处)。
            #   背景: 8-O 的三份清单与 8-P 的那份分别住在两个测试文件里,
            #   互不知道对方 ⇒ 各自漂移、各自漏点。
            #   ⇒ 8-Q 把「清单」收编成单一真相源(rp.PATHS / rp.FAMILIES),
            #     任何散落的硬编码路径都必须先登记。
            #   ⚠️ 替换成一个**未登记**的组件路径 ⇒ 元守卫(扫散落硬编码)立刻红。
            r"[8-Q] 渲染点路径硬编码在测试文件里(清单只许住一处)",
            BACKEND_ROOT / "tests" / "test_promise_honesty.py",
            r'rp\.PATHS\["document_manager"\]',
            '"components/EmployeeActivityBar.tsx"',
            ["tests/test_render_point_consistency.py"],
        ),
        # ============================================================
        # 2026-10-31 批次 8-R: 「按钮存在」不等于「事情会发生」
        # ============================================================
        # ⭐ 8-R 的主题: **入口的后果**必须被验。
        #   前几批守的都是「界面上那**一句话**是不是真的」;
        #   这一批盯的是**点下去之后到底发生了什么** ——
        #   而那一层的失败形态全都是**静默**的: 界面不报错, 只是什么都不发生。
        (
            # ⭐⭐⭐ 前端: 工作台的「交办任务」按钮**撤掉权限门控**。
            #   背景: 后端 POST /api/tasks 是 require_permission("task:create") 的硬门,
            #   而 viewer 只有 task:read ⇒ 没有门控时他点下去必然拿到一个 403,
            #   而且 (onOk 无 try/catch 时) 界面**什么都不显示**。
            #   ⚠️ 锚点必须**唯一**: 同一文件里 `{canCreateTask && (` 出现两次
            #   (按钮 + 空态 CTA) ⇒ 这里用后面的 `<Button` 把它区分开。
            r"[8-R] 交办任务按钮撤掉权限门控(没权限的人点它必然 403)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"\{canCreateTask && \(\r?\n[ \t]+<Button",
            "{true && (\n<Button",
            [
                "tests/entryOutcome.test.tsx",
                "tests/test_entry_outcome_guard.py",
            ],
        ),
        (
            # ⭐⭐⭐ 前端: 空态里的派单引导**撤掉权限门控**。
            #   背景: 空态写着"点右上角「交办任务」派第一个活给他",
            #   而那个按钮对没有 task:create 的人**根本不存在**
            #   ⇒ 界面在指一条死路 (8-P「不许许诺做不到的事」同族)。
            #   ⚠️ 锚点用 `<>` 区分: 按钮那处跟的是 `<Button`。
            #   ⚠️ 替换串里**不许**有捕获组: 变异脚本的探针
            #     (替换串去掉 \1 后的字面量) 必须是结果的**连续子串** ——
            #     带 \1 的写法会让探针变成 "{true && (<Button" 这种
            #     实际不存在的串 ⇒ 变异被自己的探针拦下(实测踩过)。
            r"[8-R] 空态派单引导撤掉权限门控(界面在指一条死路)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"\{canCreateTask && \(\r?\n[ \t]+<>",
            "{true && (\n<>",
            [
                "tests/entryOutcome.test.tsx",
                "tests/test_entry_outcome_guard.py",
            ],
        ),
        (
            # ⭐⭐ 前端: 权限判据换成**别的权限码**。
            #   背景: 判据必须是后端下发的权限码(8-O), 一旦换成另一个码,
            #   界面显示的能力就与后端实际生效的**脱节**了。
            r"[8-R] 权限门控换成别的权限码(界面与后端脱节)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"!!userPermissions\?\.includes\('task:create'\)",
            "!!userPermissions?.includes('action:execute')",
            [
                "tests/entryOutcome.test.tsx",
                "tests/test_entry_outcome_guard.py",
            ],
        ),
        (
            # ⭐⭐⭐ 前端: 交办成功后**不给任何提示**。
            #   背景: 用户点完「创建」, 界面毫无变化 ⇒ 不知道到底派没派出去。
            #   (任务台的「新建任务」一直有 message.success, 工作台这条链漏了。)
            r"[8-R] 交办成功没有提示(用户不知道派没派出去)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"message\.success\(`已交办给 \$\{employee\.display_name\}`\)",
            "void 0",
            ["tests/entryOutcome.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 交办失败**不报错**(静默)。
            #   背景: onOk 没有 try/catch 时, 403/500 一律静默 ——
            #   弹窗卡住、无任何提示, 用户面对的是"点了没反应"。
            #   ⚠️ 替换整条 message.error(...) ⇒ 失败路径彻底没有出口。
            r"[8-R] 交办失败不报错(点了没反应)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"message\.error\(\s*isForbiddenError\(e\)\s*\? '你没有创建任务的权限'\s*: "
            r"`交办失败: \$\{e\?\.message \?\? e\}`,?\s*\)",
            "void 0",
            [
                "tests/entryOutcome.test.tsx",
                "tests/test_entry_outcome_guard.py",
            ],
        ),
        (
            # ⭐⭐ 前端: 任务台的「新建任务」也**不报错**。
            #   背景: 它是工作台「交办任务」的**同一件事的两份实现** ——
            #   只修一份, 另一份照旧 ⇒ 同族缺陷就这么长出来的。
            r"[8-R] 新建任务失败不报错(两份实现漂了)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"message\.error\(\s*isForbiddenError\(e\) \? '你没有创建任务的权限' : "
            r"`创建失败: \$\{e\?\.message \?\? e\}`,?\s*\)",
            "void 0",
            ["tests/test_entry_outcome_guard.py"],
        ),
        (
            # ⭐⭐⭐ 前端: 建完任务后的重载**不带 filter** ⇒ 共享槽位口径被冲掉。
            #   背景: store.tasks/tasksScope 是**共享槽位**; 工作台按 employee_id,
            #   任务台全量。创建后的重载若用无 filter 的 loadTasks(),
            #   工作台的「按员工」口径被清空 ⇒ 徽标退化成「—」,
            #   提示文案谎称「正在取这个员工的任务…」(其实请求早就结束了)。
            #   ⇒ 这是 8-L「计数必须同源」那条契约被打破。
            r"[8-R] 建完任务的重载不带 filter(工作台口径被冲掉)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"await get\(\)\.loadTasks\(filter\)",
            "await get().loadTasks()",
            [
                "tests/entryOutcome.test.tsx",
                "tests/test_entry_outcome_guard.py",
            ],
        ),
        (
            # ⭐⭐⭐ 前端: 文档详情抽屉显示**文档 id**而不是文件名。
            #   背景 (8-R G-51): 详情面板此前**一个文件名都不显示** ——
            #   只有 "MARKDOWN · 0 KB · 0 块 · 0 实体 · 0 关系", 抽屉标题又只是
            #   通用的「文档」⇒ 用户从引用来源跳过来, 认不出是哪份文档
            #   ⇒ 「引用溯源」断在最后一步。
            #   ⚠️ 变异改成显示 id —— 一个极常见的"改错字段"回归。
            r"[8-R] 详情抽屉显示文档 id 而不是文件名(认不出是哪份文档)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentDetailPanel.tsx",
            r"\{doc\.name\}",
            "{doc.id}",
            [
                "tests/documentDetailStatus.test.tsx",
                "tests/test_entry_outcome_guard.py",
            ],
        ),
        (
            # ⭐⭐⭐ 后端: 门控点**覆盖度扫描**漏掉前端守卫目录。
            #   背景 (8-R): 本批给「交办任务」加了 task:create 门控 ⇒
            #   EmployeeWorkspace.tsx 成了**新的门控点** ⇒ 按 8-O 立的那条
            #   「新增能力门控点必须登记」必须登记进 GATE_FILES。
            #   ⇒ 顺带补上「**清单 ≠ 覆盖**」那一半: 每个登记的门控点都必须
            #   **真的**被至少一个守卫文件在代码里点名(否则清单齐了而覆盖是空的)。
            #   ⚠️ 变异把前端守卫目录整个漏掉 ⇒ views.ts 的覆盖度归零
            #   ⇒ 那条判据必须红(它唯一的非自证覆盖就在前端测试里)。
            r"[8-R] 门控点覆盖度扫描漏掉前端守卫目录(清单齐了覆盖是空的)",
            BACKEND_ROOT / "tests" / "render_points.py",
            r"sorted\(FRONTEND_TESTS\.rglob\(\"\*\.ts\*\"\)\)",
            'sorted(FRONTEND_TESTS.rglob("*.zz_no_such_ext"))',
            ["tests/test_permission_capability_visibility.py"],
        ),
        # ============================================================
        # 2026-10-31 批次 8-S: 「面板宣称的东西必须是真的」
        # ============================================================
        # ⭐ 8-S 的主题: **演示档快照会腐化**。
        #   观测页有两个演示档面板 (黄金评测集 / 守卫报表), 里面全是**写死**的声明。
        #   实测坐实三条活缺陷:
        #     · G-52 守卫报表点名了一个**根本不存在的守卫文件**;
        #     · G-53 面板转述的是那个守卫**早已不守**的性质;
        #     · G-54 「用例总数」这个数字**没有任何守卫覆盖**。
        #   ⇒ 这一批的变异全部落在**声明侧**:
        #     声明侧错了 ⇒ 源码层/效果层/浏览器层必须**各自**红。
        (
            # ⭐⭐⭐ 前端: 守卫报表点名一个**不存在的守卫文件** (G-52 原形)。
            #   真实缺陷: 面板写着 `demoBadgeGuard.test.ts`, 而真身是 `.tsx`。
            #   ⇒ 这一条正是"把真缺陷原样复原"的变异。
            #   ⚠️ 锚点**恰好命中一次**: 同一文件上方那段 8-S 说明注释里写的是
            #     `demoBadgeGuard.test.ts` (没有 x) ⇒ 不会误命中。
            r"[8-S] 守卫报表点名一个不存在的守卫文件(面板展示了一个不存在的守卫)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "ObservabilityPage.tsx",
            r"demoBadgeGuard\.test\.tsx",
            "demoBadgeGuard.test.ts",
            [
                "tests/test_observability_snapshot_truth.py",
                "tests/observabilitySnapshot.test.tsx",
            ],
        ),
        (
            # ⭐⭐⭐ 前端: 守卫报表转述一个**已经腐化**的性质 (G-53 原形)。
            #   真实缺陷: 那条写的是「右下角浮动消息面板存在性」,
            #   而 messageDock.test.tsx 现在守的是「FAB / 通知抽屉 / 点通知不跳页」。
            #   ⚠️ 替换串里**不许**有捕获组 (探针必须是结果的连续子串)。
            r"[8-S] 守卫报表转述一个已经腐化的性质(它说的不是那个守卫现在守的东西)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "ObservabilityPage.tsx",
            r"点击 FAB → 打开通知抽屉 \(kind=notification\)",
            "右下角浮动消息面板存在性",
            ["tests/test_observability_snapshot_truth.py"],
        ),
        (
            # ⭐⭐⭐ 前端: 「用例总数」与金标集真值**脱节** (G-54 原形)。
            #   真实缺陷: 这个数字**没有任何守卫覆盖**, 注释还写着"有 docs 守卫钉着"。
            #   ⇒ 改成 47 ⇒ 与 specs/evaluation-golden-set.json 的 golden_set 长度对不上。
            #   ⚠️ 源码层(读常量)与效果层(渲染出来的数字)必须**各自**红 ——
            #     两条是独立实现, 互不顶替。
            r"[8-S] 快照里的用例总数与金标集真值脱节(面板在拿过期数字当现状)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "ObservabilityPage.tsx",
            r"label: '用例总数', value: '48'",
            "label: '用例总数', value: '47'",
            [
                "tests/test_observability_snapshot_truth.py",
                "tests/observabilitySnapshot.test.tsx",
            ],
        ),
        (
            # ⭐⭐⭐ 共享层: 对账器的**锚点漂移** ⇒ 静默失效。
            #   背景 (8-Q): "锚点漂移是静默失效" —— 常量一改名, 抽取器返回空,
            #   若判据把"空"当"没问题" ⇒ 守卫从此再也不会红, 而且没有任何症状。
            #   ⇒ 变异把锚点指向一个不存在的常量名 ⇒ 必须报 anchor_drift。
            #   ⚠️ 这里动的是**判据层**, 不是产品 —— 因为"锚点漂移"这个失效形态
            #     **只在判据侧**才可能发生 (产品改名的话, 抽取器照样找得到新名字)。
            r"[8-S] 对账器的锚点漂移(常量改名后守卫不再报 ⇒ 静默失效)",
            BACKEND_ROOT / "tests" / "render_points.py",
            r'extract_js_block\(src, "const GOLDEN_SNAPSHOT"\)',
            'extract_js_block(src, "const GOLDEN_SNAPSHOT_V2")',
            ["tests/test_observability_snapshot_truth.py"],
        ),
        (
            # ⭐⭐ 前端: 渲染层把**数字吃掉**了 (常量对、界面空)。
            #   这一条与上一条是**不同的失效形态**: 常量一个字没改,
            #   但界面上的那张卡没有数字 ⇒ 用户看到的是"没有用例总数"。
            #   ⇒ 源码层(读常量)必然绿 ⇒ 只有**效果层**能抓住它 ⇒
            #     这正是"三层不能互相顶替"的实证。
            r"[8-S] 渲染层把用例总数吃掉了(常量对, 界面上没有)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "ObservabilityPage.tsx",
            r">\{m\.value\}</div>",
            "></div>",
            ["tests/observabilitySnapshot.test.tsx"],
        ),
        (
            # ⭐⭐ 前端: 面板上多了一条**解析不了**的 PASS 行 ⇒ 覆盖度悄悄少了一条。
            #   背景: 判据是"面板上的 PASS 行数 == 解析出来的条数"。
            #   若解析器的行正则默默漏掉某一行(文件名格式一变就不匹配),
            #   那 T2/T3 只检查了**一部分**行 ⇒ 覆盖度看起来是全的, 实际不是。
            #   ⚠️ 改成 `.spec.tsx` ⇒ 该文件在 frontend/tests 下**不存在**,
            #     所以效果层(渲染出来的文件名必须真实存在)也会红。
            r"[8-S] 面板上多了一条解析不了的 PASS 行(覆盖度悄悄少了一条)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "ObservabilityPage.tsx",
            r"dagCanvas\.test\.tsx",
            "dagCanvas.spec.tsx",
            [
                "tests/test_observability_snapshot_truth.py",
                "tests/observabilitySnapshot.test.tsx",
            ],
        ),
        # ============================================================
        # 2026-10-31 批次 8-T: 「取不到」必须显示成「取不到」

        # ============================================================
        # 2026-10-31 批次 8-T/8-U/8-V/8-W 与 2026-11-01 批次 8-X:
        #   任务/审批/会话/抽屉/降级口径族的专属变异
        #   （本段由 8-X 恢复流程重建: 逐条锚点恰好命中 1 次 + 替换后语法合法）
        # ============================================================
        (
            # ⭐⭐⭐ 后端: trace 账本的降级标志被吞掉。
            #   ⇒ 一次 SQLite 故障被读成「运行数 0 / LLM 调用 0 / ¥0.00」。
            #   ⚠️ 锚点**恰好命中一次**: aggregate_llm_cost 那处是 `"degraded": True}`
            #     (没有逗号) ⇒ 不会误命中。
            #   ⇒ 源码层那条"按函数切段"的判据必须红 ——
            #     (第一版判据只对整个文件断言, 会被另一个分支满足 ⇒ 弱代理, 已修)。
            r"[8-T] trace 账本的降级标志被吞掉(故障期显示运行数 0)",
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            "\"degraded\": True,",
            "\"degraded\": False,",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 共享层: 失败被当成空。
            #   原始形态就是 8-T 修掉的那些视图: `if (employees.length === 0)`。
            #   ⇒ 源码层(优先级/相位)与效果层(渲染出来的话)必须**各自**红。
            #   ⚠️ 替换串用 `//` 而不是 `#` —— TS 里 `#` 不是注释, 会变语法错误(假绿)。
            r"[8-T] 共享判定把失败当成空(界面会把取不到说成没有)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            "^(\\s+)if \\(input\\.error\\) return 'error'$",
            "\\1if (input.error) return 'empty'  // 变异: 失败被当成空",
            ["tests/fetchState.test.tsx", "tests/fetchStateConsumers.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 共享层: 降级被当成空。
            #   ⇒ "算不出来"被说成"没有" —— 一次数据库故障被读成"这人从没干过活"。
            r"[8-T] 共享判定把降级当成空(算不出来会被说成没有)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            "^(\\s+)if \\(input\\.degraded\\) return 'degraded'$",
            "\\1if (input.degraded) return 'empty'  // 变异: 降级被当成空",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 消费点: 逐任务的失败判定被摘掉。
            #   背景 (8-T 收尾实测): 动作账本里, **外层分支先于**表格的空态接管了空数组
            #   ⇒ 表格 locale 里的 FetchNotice **不可达** ⇒ 单个任务的动作明细取不到时,
            #     界面仍然显示「这个任务还没有执行任何动作。」(一句假话)。
            #   ⇒ 这条变异把"逐任务判定"摘掉 ⇒ 效果层必须红。
            r"[8-T] 动作明细取不到仍显示还没有执行任何动作(失败被说成没有)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            "failedTaskIds\\.includes\\(t\\.task_id\\)",
            "false",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            # ⭐⭐ 后端: 大盘的图谱降级标志被吞掉。
            #   ⇒ 图谱 KPI 显示「0 个节点」—— 而真相是 Neo4j 查不出来。
            r"[8-T] 大盘的图谱降级标志被吞掉(KPI 显示 0 个节点)",
            BACKEND_ROOT / "app" / "api" / "dashboard.py",
            "\"graph_degraded\":\\s*bool\\(neo\\.get\\(\"degraded\"\\)\\)",
            "\"graph_degraded\": False",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 消费点: 失败时把相位写死成 empty。
            #   ⇒ 表里显示「还没有配置扩展源。」—— 一句关于现实的断言, 而真相是请求挂了。
            #   ⇒ 只有**效果层**(渲染出来的 DOM)能抓住它; 源码层仍绿。
            r"[8-T] 扩展源在失败时显示空态(还没有配置扩展源是假的)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ExtensionManager.tsx",
            "phase=\\{extensionPhase\\}",
            "phase=\"empty\"  // 变异: 失败也当空",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            # ⭐⭐ 消费点: 接了共享判定, 却**没把失败信号接进去**。
            #   `fetchPhase({ loading, count: n })` —— 接对了函数, 没接对信号。
            #   ⇒ 只查"调用了 fetchPhase("完全看不见它 ⇒ 8-T 专门补了这条判据。
            r"[8-T] 消费点接了判定却没接失败信号(请求挂了照样显示没有)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeesRoster.tsx",
            "^(\\s+)const phase = fetchPhase\\(\\{ loading, error: rosterError, count: employees\\.length \\}\\)$",
            "\\1const phase = fetchPhase({ loading, count: employees.length })  // 变异: 失败信号没接进判定",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 共享层: 消费点**登记表**少登记一个。
            #   背景: 登记表是"谁必须遵守这条规则"的单一真相源; 少登记一个,
            #   那个视图就成了没人管的死角 —— 而登记表看上去还是齐全的。
            #   ⇒ "清单 ≠ 覆盖"这条纪律必须**可红**。
            r"[8-T] 消费点登记表少登记一个(清单会失去覆盖力)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            "\\{ file: 'components/ExtensionManager\\.tsx', label: '[^']*', kind: 'error' \\},",
            "  // 变异: 把扩展源从消费点登记表里摘掉了",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐ 消费点: 自己写了一份判断 (规则又散出去了)。
            #   8-T 的根因之一: 各视图各写一句 `length === 0`。
            #   ⇒ 共享判定的"唯一性"必须有人守 —— 守的是**结构**, 不是某一句文案。
            r"[8-T] 消费点自己写了一份判断(规则又散出去了)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeesRoster.tsx",
            "^(\\s+)const phase = fetchPhase\\(\\{ loading, error: rosterError, count: employees\\.length \\}\\)$",
            "\\1const phase = employees.length === 0 ? 'empty' : 'ready'  // 变异: 自己写了一份判断",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 消费点: 载荷**缺字段**不再算降级。
            #   背景 (8-T 收尾实测): 抽屉正文第一次读 detail.active_tasks 时,
            #   可选链只护住了 detail 没护住数组 ⇒ 载荷残缺时 TypeError
            #   ⇒ 抽屉正文整块白掉(姓名/岗位/三段明细全看不见)。
            #   修法: 缺字段也算「取不到」(降级), 不落回「没有…」。
            #   ⇒ 这条变异把"缺字段→降级"摘掉 ⇒ 效果层必须红。
            r"[8-T] 载荷缺字段仍显示没有(抽屉把取不到说成没有)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeEmployeeDrawer.tsx",
            "^(\\s+)degraded: \\(detail\\?\\.degraded \\?\\? false\\) \\|\\| detailArraysMissing,$",
            "\\1degraded: (detail?.degraded ?? false) || false,  // 变异: 缺字段不再算降级",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 消费点: 降级时数字仍显示 0。
            #   背景: 后端降级时返回全 0 ⇒ 界面照单全收 ⇒ 「运行数 0」。
            #   ⇒ 只有**效果层**(渲染出来的数字)能抓住它; 源码层仍绿。
            #   ⚠️ 锚点用 `[^']*` 而不是写死破折号 —— 免得文案一改就静默失配。
            r"[8-T] 降级时数字仍显示 0(观测页把故障读成了我们没跑过)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "ObservabilityPage.tsx",
            "const num = \\(v: number\\): string => \\(summaryDegraded \\? '[^']*' : String\\(v\\)\\)",
            "const num = (v: number): string => String(v)  // 变异: 降级时仍显示 0",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: FAB 回到旧口径(`status === 'busy'` ⇒ 等审批的人算成在执行)。
            #   ⇒ 与办公室页「等审批」互相打架。
            r"[8-U] FAB 把等审批的人算成在执行(口径分裂)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "MessageDock.tsx",
            "^(\\s+)const runningCount = employees\\.filter\\(\\(e\\) => e\\.work_state === 'running'\\)\\.length$",
            "\\1const runningCount = employees.filter((e) => e.status === 'busy').length  // 变异: 回到旧口径",
            ["tests/numberTruth.test.tsx"],
        ),
        (
            # ⭐⭐ 后端: 判据不可信时落回 **idle** ⇒ "算不出来"被说成"没干活"。
            r"[8-U] 名册判据不可信时落回空闲(算不出来被说成没干活)",
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            "else office_mod\\.WORK_STATE_UNKNOWN",
            "else office_mod.WORK_STATE_IDLE  # 变异: 算不出来就说空闲",
            ["tests/test_number_truth_source.py"],
        ),
        (
            # ⭐⭐⭐ 后端: 名册**自己写了一份**忙闲口径 ⇒ 与办公室分裂。
            #   ⚠️ 替换串仍用 office_mod 的常量 ⇒ 不制造"未用导入"这种噪声。
            r"[8-U] 名册自己写了一份忙闲口径(与办公室分裂)",
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            "\\{emp: office_mod\\.derive_work_state_from_counts\\(c\\)\\[0\\] for emp, c in counts\\.items\\(\\)\\},",
            "{emp: (office_mod.WORK_STATE_RUNNING if sum(c.values()) else office_mod.WORK_STATE_IDLE) for emp, c in counts.items()},  # 变异: 名册自己写了一份口径",
            ["tests/test_number_truth_source.py"],
        ),
        (
            # ⭐⭐⭐ 后端: active_task_count 拿**页长**当总数 ⇒ 被 limit 封顶。
            r"[8-U] 后端 active_task_count 拿页长当总数(被 limit 封顶)",
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            "^([ \\t]+)\\\"active_task_count\\\": sum\\(status_counts\\.values\\(\\)\\),$",
            "\\1\"active_task_count\": len(active_tasks),  # 变异: 拿页长当总数",
            ["tests/test_number_truth_source.py"],
        ),
        (
            # ⭐⭐⭐ 后端: task_total 拿**页长**当总数 ⇒ 抽屉标题「任务 (20)」复活。
            r"[8-U] 后端 task_total 拿页长当总数(抽屉标题说假话)",
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            "^([ \\t]+)task_total = repo\\.count_tasks\\(employee_id=employee_id\\)$",
            "\\1task_total = len(recent_tasks)  # 变异: 拿页长当总数",
            ["tests/test_number_truth_source.py"],
        ),
        (
            # ⭐⭐⭐ 后端: 图谱邻居可见性**不走同一个谓词** ⇒ 抽屉能看到被拉黑的文档。
            r"[8-U] 后端图谱邻居可见性不走同一谓词(抽屉能看到被拉黑的文档)",
            BACKEND_ROOT / "app" / "kg" / "queries.py",
            "^([ \\t]+)where_clause = \\\" AND \\\" \\+ _visibility_clause\\(\\\"m\\\"\\)\\.strip\\(\\)$",
            "\\1where_clause = \"\"  # 变异: 邻居可见性不走同一谓词",
            ["tests/test_number_truth_source.py"],
        ),
        (
            # ⭐⭐⭐ 后端: 图谱邻居总数取成**页长** ⇒ LIMIT 50 的截顶被当成总数。
            r"[8-U] 后端图谱邻居总数取成页长(LIMIT 50 的截顶被当成总数)",
            BACKEND_ROOT / "app" / "kg" / "queries.py",
            "^([ \\t]+)neighbors_total = int\\(total_rec\\[\\\"total\\\"\\] or 0\\) if total_rec else 0$",
            "\\1neighbors_total = len(neighbors) if total_rec else 0  # 变异: 拿页长当总数",
            ["tests/test_number_truth_source.py"],
        ),
        (
            # ⭐⭐ 前端: 图谱关联节点总数被忽略 ⇒ LIMIT 50 的截顶又被当成总数。
            r"[8-U] 图谱关联节点总数被忽略(截顶被当成总数)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "graphNeighborTitle.ts",
            "if \\(total > shown\\) return `共 \\$\\{total\\} 条 · 只显示前 \\$\\{shown\\} 条`",
            "if (total > shown) return String(shown)  // 变异: 截顶被当成总数",
            ["tests/numberTruth.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 抽屉标题拿**页长**当总数(还原 8-U 修掉的那句假话)。
            r"[8-U] 抽屉标题拿页长当总数(任务 (20) 是一句假话)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeEmployeeDrawer.tsx",
            "^(\\s+)\\? `任务 \\(共 \\$\\{taskTotal\\} 条 · 显示最近 \\$\\{shownTaskCount\\} 条\\)`$",
            "\\1? `任务 (${shownTaskCount})`  // 变异: 拿页长当总数",
            ["tests/numberTruth.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 编排页的状态"态数"**写死**。
            r"[8-U] 编排页的状态态数写死(状态机改了界面还在说旧数字)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "OrchestrationPage.tsx",
            "^(\\s+)const taskStatusCount = Object\\.keys\\(STATUS_LABELS\\)\\.length$",
            "\\1const taskStatusCount = 9  // 变异: 态数写死",
            ["tests/numberTruth.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 编排页的节点数**写死**。
            #   ⇒ 拓扑加一个节点, 画布画 23 个, 标题还在说 22 ⇒ 界面自相矛盾。
            # ⚠️ 2026-11-19 批次 UX-v4 (PRD F-04): 节点数改成「真节点」(排除
            #   type==='entry' 的入口标记) ⇒ 锚点随代码**同批迁移**(纪律:
            #   动了被锚定的代码, 锚点必须跟着迁, 否则这条变异会静默失配)。
            #   变异语义不变: 把实时算改成写死 ⇒ 界面与画布对不上。
            r"[8-U] 编排页的节点数写死(拓扑改了界面还在说旧数字)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "OrchestrationPage.tsx",
            "^(\\s+)const dagRealNodeCount = DAG_NODES\\.filter\\(\\(n\\) => n\\.type !== 'entry'\\)\\.length$",
            "\\1const dagRealNodeCount = 22  // 变异: 节点数写死",
            ["tests/numberTruth.test.tsx"],
        ),
        (
            # ⭐⭐ 后端: 聚合计数把**终态**也算进去 ⇒ 已完成的人被算成在忙。
            #   ⚠️ 替换串仍用 placeholders ⇒ 不制造 F841(未用变量)噪声。
            r"[8-U] 聚合计数把终态也算进去(已完成的人被算成在忙)",
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            "^(\\s+)WHERE status NOT IN .*$",
            "\\1WHERE status NOT IN ({placeholders}) OR 1=1  -- 变异: 聚合计数把终态也算进去",
            ["tests/test_number_truth_source.py"],
        ),
        (
            # ⭐⭐⭐ 前端: token 落点改回"**当前选中会话**" ⇒ A 的回答写进 B。
            #   ⭐ 这是 D1 的病根本身: 切会话不终止流 ⇒ 剩下的 token 追加到新会话。
            r"[8-V] token 落点改回当前选中会话(切会话时 A 的回答写进 B)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "chat.ts",
            "^(\\s+)useConversationStore\\.getState\\(\\)\\.appendToMessageOf\\(writeTarget\\(\\), data\\.content\\)$",
            "\\1useConversationStore.getState().appendToLastMessage(data.content)  // 变异: 落点改回当前会话",
            ["tests/conversationLifecycle.test.ts"],
        ),
        (
            # ⭐⭐⭐ 前端: 写回用 **await 之前的旧快照** ⇒ 期间新产生的消息被整个抹掉。
            #   症状 (8-V 浏览器级回归实测抓到): 用户刚发的话在界面上凭空消失,
            #   画布回到空态 (chat-empty-welcome 在渲染), 而 isStreaming 还是 true
            #   —— 用户看到的是"我问的话不见了"。
            #   ⚠️ 这条是 8-V 修掉的那个真缺陷本身 (不是等价变异):
            #   旧快照里没有期间新产生的消息 ⇒ 覆盖即丢失。
            r"[8-V] 写回用 await 前的旧快照(期间新发的消息被整个抹掉)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            # ⚠️ 本文件是 **CRLF** ⇒ 行尾锚点必须带 `\r?`。
            #   ⚠️ 锚点必须**恰好命中 1 次**: 本文件里有 4 处
            #   `conversations: <...>.map((c) => ...)` ⇒ 靠 `c === cur ? nextConv : c`
            #   这一段唯一定位。
            "^([ \\t]+)conversations: get\\(\\)\\.conversations\\.map\\(\\(c\\) => \\(c === cur \\? nextConv : c\\)\\),\\r?$",
            "\\1conversations: state.conversations.map((c) => (c === cur ? nextConv : c)),  // 变异: 写回用旧快照",
            ["tests/conversationLifecycle.test.ts"],
        ),
        (
            # ⭐⭐⭐ 前端: 切会话**不再中止**流 ⇒ 旧流继续跑。
            #   症状: 切到 B 后 B 界面显示"正在生成" (isStreaming 是全局的) ⇒ 说谎;
            #   且 A 的回答继续增长, 用户看到的是"我没点停止它怎么还在写"。
            r"[8-V] 切会话不中止流(新会话显示正在生成, 界面说谎)",
            BACKEND_ROOT.parent / "frontend" / "src" / "shell" / "ConversationRailGroup.tsx",
            "^(\\s+)useChatStore\\.getState\\(\\)\\.abortOnSwitch\\(\\)(?=\\r?\\n\\s+convActions\\.setActive\\(id\\)$)",
            "\\1// 变异: 切会话不中止流",
            ["tests/conversationLifecycle.test.ts"],
        ),
        (
            # ⭐⭐ 前端: 删除会话时**不同步** pending 横幅 ⇒ 已删会话被复活。
            #   症状: 删掉挂起中的会话 ⇒ 横幅还在 ⇒ 点"去补充"把它塞回列表。
            r"[8-V] 删除会话不同步 pending 横幅(已删会话被复活)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            # ⚠️ ⚠️ 本文件是 **CRLF** ⇒ 行尾锚点必须带 `\r?`
            #   (不带 ⇒ 命中 0 次 ⇒ 这条变异**静默失效** —— 症状与"守卫没红"一模一样)。
            #   ⇒ 本仓库约定: CRLF 文件的 `$` 前一律加 `\r?`。
            "^([ \\t]+)const pendingConversations = state\\.pendingConversations\\?\\.filter\\(\\(p\\) => p\\.id !== id\\)\\r?$",
            "\\1const pendingConversations = state.pendingConversations  // 变异: 不同步 pending 横幅",
            ["tests/conversationLifecycle.test.ts"],
        ),
        (
            # ⭐⭐ 前端: 删除后**不收缩**翻页游标 ⇒ 服务端第 50 行永远看不到。
            r"[8-V] 删除会话不收缩翻页游标(中间那一条永远看不到)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            # ⚠️ 同上: 本文件是 CRLF ⇒ `$` 前必须带 `\r?`。
            "^([ \\t]+)serverRowsServed = Math\\.max\\(0, serverRowsServed - 1\\)\\r?$",
            "\\1serverRowsServed = serverRowsServed  // 变异: 游标不收缩",
            ["tests/conversationLifecycle.test.ts"],
        ),
        (
            # ⭐⭐⭐ 后端: 删除会话时**不清 checkpoint** ⇒ 挂起态残留。
            #   症状: 删掉一条挂起中的会话后, 那个 thread 仍挂着旧追问
            #   ⇒ 用户的新问题被当成对旧追问的回复吞掉 (回答的是旧问题);
            #   且完整对话正文继续留在库里 (界面说"已删除", 正文还在)。
            r"[8-V] 删除会话不清 checkpoint(挂起态残留, 新问题被吞)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            "^(\\s+)await saver\\.adelete_thread\\(conversation_id\\)$",
            "\\1pass  # 变异: 不清 checkpoint",
            ["tests/test_conversation_delete_semantics.py"],
        ),
        (
            # ⭐⭐ 后端: 收尾落库改回**直接建行** ⇒ 复活路径回归。
            #   ⚠️ 这是"复活"的**另一条入口** —— 守卫必须能同时挡住两条。
            r"[8-V] 收尾落库改回直接建行(复活路径的另一条入口)",
            BACKEND_ROOT / "app" / "api" / "chat.py",
            # ⚠️ 锚点必须**覆盖整个三行块**并带**前瞻**:
            #   · chat.py 里有三处多行 `await asyncio.to_thread(`(1203 追问落库 /
            #     1309 正常收尾 / 1340 任务失败落账) ⇒ 裸锚点命中 3 次;
            #   · 只锚第一行的话, 替换后会**留下原来的参数行** ⇒ 语法错误
            #     (实测: 'unexpected indent') ⇒ 那是一条**无效变异**。
            #   ⇒ 锚点锁死"下一行是 persist_turn(..., final_answer)"那个块
            #     (另一个 persist_turn 块的末参是 interrupt_question ⇒ 可区分)。
            "^([ \\t]+)await asyncio\\.to_thread\\(\\r?\\n[ \\t]+persist_turn, conversation_id, msg_id, message, final_answer\\r?\\n[ \\t]+\\)$",
            "\\1await asyncio.to_thread(ensure_conversation, conversation_id)  # 变异: 收尾建行(复活)",
            ["tests/test_conversation_delete_semantics.py"],
        ),
        (
            # ⭐⭐⭐ 后端: 落库前的**存在性判据查错了对象** ⇒ 正常会话也不再落库。
            #   症状: 用户正常聊天, 历史却**不再保存** ⇒ 刷新后正文全没了。
            #
            # ⚠️⚠️ 为什么不是"把存在性检查整条去掉":
            #   那样是**等价变异** —— 会话已删时, `messages.conversation_id` 的
            #   **外键约束**照样会拦下写入(实测: INSERT OR IGNORE **不吞**
            #   外键违规 ⇒ 抛 IntegrityError ⇒ 被 except 接住 ⇒ 返回 False)
            #   ⇒ 去掉检查后**行为一模一样** ⇒ 那条变异永远绿, 等于没有。
            #   ⇒ 真正能区分的是"判据用错了对象"这类**真会写错数据**的变异。
            #   (真正的复活路径由下一条"收尾落库改回直接建行"覆盖。)
            r"[8-V] 落库前的存在性判据查错了对象(正常会话也不再落库)",
            BACKEND_ROOT / "app" / "api" / "conversation.py",
            "^([ \\t]+)if not conversation_exists\\(conversation_id\\):$",
            "\\1if not conversation_exists(msg_id):  # 变异: 判据查错了对象",
            ["tests/test_conversation_delete_semantics.py"],
        ),
        (
            # ⭐⭐⭐ 前端: 保存时**静默改写**文档归属。
            #   症状: 用户什么都没选, 保存却把 team_id 写成 'team_default'
            #   ⇒ 文档归属被前端悄悄改了 (后端语义: team_id 缺席 = 不改)。
            r"[8-W] 保存时静默改写文档归属(没选也写 team_default)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPermissionModal.tsx",
            "^([ \\t]+)if \\(team\\) patch\\.team_id = team\\r?$",
            "\\1patch.team_id = team || 'team_default'  // 变异: 静默改写归属",
            ["tests/documentTeams.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 团队列表取不到被**吞成空**。
            #   症状: 非 admin 打开权限弹窗 ⇒ 团队下拉空着,
            #   界面**一句话都不说** ⇒ 用户分不清"没有团队"与"我没权限看团队"。
            r"[8-W] 团队列表取不到被吞成空(失败被说成没有)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPermissionModal.tsx",
            "^([ \\t]+)setTeamsError\\(e\\?\\.message \\|\\| '取不到团队列表'\\)\\r?$",
            "\\1setTeamsError(null)  // 变异: 吞掉失败",
            ["tests/documentTeams.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 抽屉载荷**不带文档 id** ⇒ 抽屉开错文档。
            #   症状: 点对话里的引用来源 ⇒ 抽屉打开的是"文档管理总表"
            #   (或上一份文档), 而不是被引用的**那一份** ⇒ 引用溯源断在最后一步。
            #
            # ⭐⭐ 8-W 实测踩到的一条纪律: 变异**必须落在守卫真的依赖的那段代码上**。
            #   第一版把变异放在 App.tsx 的 `const docId = ...consumePendingDoc()`,
            #   而前端守卫是**直接调** nav store + resolveNavigation 的
            #   ⇒ 守卫压根没经过 App.tsx ⇒ **变异后仍绿** (无效变异)。
            #   ⇒ 改到 `shell/navigation.ts` 的载荷计算上 ——
            #     那里才是"抽屉开哪一份"的**唯一**决定点, 守卫真的依赖它。
            r"[8-W] 引用来源不带文档 id(抽屉开错文档)",
            BACKEND_ROOT.parent / "frontend" / "src" / "shell" / "navigation.ts",
            "^([ \\t]+)drawerPayload: view === 'docs' && pendingDocId \\? \\{ docId: pendingDocId \\} : \\{\\},\\r?$",
            "\\1drawerPayload: {},  // 变异: 不带文档 id",
            ["tests/drawerContent.test.tsx", "tests/moduleDeepLink.test.ts"],
        ),
        (
            # ⭐⭐⭐ 前端: 引用来源跳转**不带文档 id** ⇒ 抽屉不知道开哪一份。
            #   背景 (8-W): 旧版这里守的是"第三个预览参数", 而那条通道
            #   (openPreviewAfterJump) 实测是**只写不读**的 ⇒ 8-W 整条删掉了。
            #   ⇒ 现在真正要守的是"必须带**是哪一份**"。
            #   ⚠️ 锚点只取 onClick 那处(键盘那处逐字相同) ⇒ 必须唯一。
            r"[8-W] 引用来源跳转不带文档 id(点了引用不知道开哪一份)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChatWindow.tsx",
            "onClick=\\{clickable \\? \\(\\) => jumpToDocument\\(s\\.docId!, 'docs'\\) : undefined\\}",
            "onClick={clickable ? () => jumpToDocument(undefined, 'docs') : undefined}",
            ["tests/test_entry_outcome_guard.py"],
        ),
        (
            # ⭐⭐⭐ 前端: 抽屉外壳**去掉遮罩** ⇒ 开着抽屉, 左栏点不动。
            #   症状: "打开文档抽屉 → 想切到虚拟员工模块"这条路被遮罩堵死,
            #   用户必须先关抽屉 ⇒ 双模块 IA 的"让切换变便宜"被一个遮罩撤销。
            r"[8-W] 抽屉外壳去掉遮罩(开着抽屉左栏点不动)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRunDrawer.tsx",
            # ⚠️ 锚点只锚**代码行**, 不锚注释里的 "mask={false}" (那在 AppDrawer
            #   的注释里出现过; 本文件里它只出现一次 ⇒ 恰好命中 1 次)。
            "^([ \\t]+)mask=\\{false\\}\\r?$",
            "\\1mask  // 变异: 抽屉带全屏遮罩",
            ["tests/drawerFamily.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 抽屉宽度**写死像素** ⇒ 窄屏上整个抽屉被推出视口。
            #   症状: 笔记本分屏 / 窄窗口下, 抽屉右边那一截在屏幕外,
            #   关闭按钮点不到、内容看不全。
            r"[8-W] 抽屉宽度写死像素(窄屏上抽屉被推出视口)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRunDrawer.tsx",
            "^([ \\t]+)width=\\\"min\\(720px, 100vw\\)\\\"\\r?$",
            "\\1width={720}  // 变异: 宽度写死像素",
            ["tests/drawerFamily.test.tsx"],
        ),
        (
            # ⭐⭐ 前端: 抽屉**抢焦点** ⇒ 用户的位置被拽走。
            #   rc-drawer 默认 autoFocus=true ⇒ 抽屉一打开, 焦点就进去了;
            #   而它的 Tab 哨兵会让 Tab 在抽屉里打转 ⇒ 用户"出不来"。
            r"[8-W] 抽屉抢焦点(用户的位置被拽走且 Tab 打转)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "GraphView.tsx",
            "^([ \\t]+)autoFocus=\\{false\\}\\r?$",
            "\\1autoFocus  // 变异: 抽屉抢焦点",
            ["tests/drawerFamily.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 摘掉抽屉的 **ESC 兜底** ⇒ ESC 关不掉抽屉。
            #   背景 (8-W 浏览器级回归**当场抓到的回归**):
            #   8-W 给所有外壳加了 `autoFocus={false}`(非模态面板不该抢用户的位置),
            #   而 rc-drawer 的 ESC 处理挂在**面板**的 onKeyDown 上
            #   (rc-drawer/es/DrawerPopup.js 的 `onPanelKeyDown`)
            #   ⇒ 只有 autoFocus 才会把焦点移进面板
            #   ⇒ 焦点不在面板里 ⇒ ESC 的按键到不了面板 ⇒ **ESC 关不掉抽屉**。
            #   ⇒ 修法 = `useDrawerEscape` 在 document 层兜(焦点在抽屉外时)。
            #   ⇒ 这条变异把兜底摘掉 ⇒ ESC 彻底失效。
            r"[8-W] 抽屉的 ESC 兜底被摘掉(ESC 关不掉抽屉)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRunDrawer.tsx",
            "^([ \\t]+)useDrawerEscape\\(open, onClose\\)\\r?$",
            "\\1// 变异: 摘掉 ESC 兜底",
            ["tests/drawerFamily.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 换人**不清**旧详情 ⇒ 抽屉里显示的是**上一个人**。
            #   症状: 抽屉非模态 ⇒ 画布仍可点 ⇒ 点另一个工位时,
            #   抽屉继续显示上一个人的姓名/岗位/状态/动作流水 (连 loading 都没有)
            #   ⇒ 用户看到一份**关于别人**的答案。
            r"[8-W] 换人不清旧详情(抽屉里显示上一个人)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "office.ts",
            "^([ \\t]+)\\.\\.\\.\\(switched \\? \\{ detail: null \\} : \\{\\}\\),\\r?$",
            "\\1...(switched ? {} : {}),  // 变异: 换人不清详情",
            ["tests/drawerContent.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 文档预览**又套回 Modal** ⇒ 框里套框。
            #   症状: 总表本来就住在右抽屉里, 再弹一层 Modal ⇒ 多一层框,
            #   而且 ESC 与遮罩互相抢 (与 DocumentDetailPanel 的内联模式不一致)。
            r"[8-W] 文档预览又套回 Modal(框里套框)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentManager.tsx",
            # ⚠️ 本文件是 **CRLF** ⇒ 行尾锚点必须带 `\r?`。
            "^([ \\t]+)<DocumentPreview doc=\\{previewDoc\\} inline />\\r?$",
            "\\1<DocumentPreview doc={previewDoc} />  // 变异: 预览套回 Modal",
            ["tests/drawerContent.test.tsx"],
        ),
        (
            # ⭐⭐ 前端: 表单**预选**默认团队。
            #   症状: 打开权限弹窗就看到团队已选成 'team_default'
            #   ⇒ 用户以为"它本来就属于这里", 而其实这是前端替他做的决定。
            r"[8-W] 表单预选默认团队(用户没选也改归属)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPermissionModal.tsx",
            "^([ \\t]+)setTeam\\(doc\\.team_id \\|\\| ''\\)\\r?$",
            "\\1setTeam(doc.team_id || 'team_default')  // 变异: 预选默认团队",
            ["tests/documentTeams.test.tsx"],
        ),
        (
            # ⭐⭐ decide 之后的重载同样不带口径。
            r"[8-X] decide 重载不带口径(徽标退化成「—」)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            # ⭐ 同一行在文件里有两处(runTask / decide)⇒ 用**前瞻**区分:
            #   decide 的下一行是 `selectTask(get().selectedTaskId!)` —— 那个**感叹号**
            #   是 decide 独有的(non-null 断言) ⇒ 前瞻不消费内容, 替换只动那一行。
            "await get\\(\\)\\.loadTasks\\(get\\(\\)\\.tasksScope \\?\\? undefined\\)(?=\\r?\\n      if \\(get\\(\\)\\.selectedTaskId\\) await get\\(\\)\\.selectTask\\(get\\(\\)\\.selectedTaskId!\\))",
            "await get().loadTasks()  // 变异: 重载不带口径",
            ["tests/workforceActionScope.test.tsx"],
        ),
        (
            # ⭐⭐ runTask 之后的重载**不带口径** ⇒ 员工工作台的
            #   「共 N 个任务」徽标退化成「—」。
            r"[8-X] runTask 重载不带口径(徽标退化成「—」)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            # ⚠️ 同一行在文件里有两处(runTask / decide)⇒ 用**下一行**消歧:
            #   runTask 的下一行是 loadApprovals(...), decide 的下一行是 selectTask。
            # ⭐ 8-X 复盘: runTask 的 loadApprovals 调用改成了带 force 的版本,
            #   ⇒ 锚点跟着产品改动同步更新(锚点漂移 = 静默失效)。
            "await get\\(\\)\\.loadTasks\\(get\\(\\)\\.tasksScope \\?\\? undefined\\)(?=\\r?\\n      await get\\(\\)\\.loadApprovals\\()",
            "await get().loadTasks()  // 变异: 重载不带口径",
            ["tests/workforceActionScope.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 写操作之后的刷新**仍走去重** ⇒ 它复用了「写之前」那次在飞
            #   请求, 拿到的是**旧数据** ⇒ 已经定案的审批单被写回待办
            #   ⇒ 待办永远消不掉 ⇒ 用户以为没批成功而重复批。
            #   (症状与「审批中心没刷新」完全一样, 但病因在 store 的去重上。)
            r"[8-X] 写后的刷新仍走去重(写之前在飞的请求把刷新吞掉)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            "^([ \\t]+)if \\(inflight && !force\\) return inflight\\r?$",
            "\\1if (inflight) return inflight  // 变异: 写后的刷新仍走去重",
            ["tests/workforceActionScope.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 过期响应**不再丢弃** ⇒ 旧响应晚到时把旧数据写回列表
            #   ⇒ 已经定案的审批单又出现在待办里。
            r"[8-X] 过期响应不再丢弃(旧数据盖掉新数据)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            "^([ \\t]+)const stale = \\(\\) => approvalsRequestSeq\\.get\\(status\\) !== seq\\r?$",
            "\\1const stale = () => false  // 变异: 过期响应不再丢弃",
            ["tests/workforceActionScope.test.tsx"],
        ),
        (
            # ⭐⭐⭐ selectTask 的**落点校验**被摘掉 ⇒ 审计数据串台:
            #   标题写着任务 B, 账本列的是任务 A 的动作。
            r"[8-X] selectTask 的落点校验被摘掉(账本串台)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            # ⚠️ 同一个判断在文件里有两处(try 与 catch)⇒ 用**下一行**消歧:
            #   try 分支后面跟 selectedActions 的写回, catch 分支跟 detailError。
            "if \\(get\\(\\)\\.selectedTaskId !== taskId\\) return\\r?\\n      set\\(\\{ selectedActions: actions, selectedEvents: events, loadingTaskDetail: false \\}\\)",
            "// 变异: 落点校验被摘掉\n      set({ selectedActions: actions, selectedEvents: events, loadingTaskDetail: false })",
            ["tests/workforceActionScope.test.tsx"],
        ),
        (
            # ⭐⭐ 不存在的任务不再返 404 ⇒ 200 + [] ⇒
            #   前端把"任务不存在"演成"这个任务还没有执行任何动作"。
            r"[8-X] 不存在的任务不再返 404(200+[] 被当成没有动作)",
            BACKEND_ROOT / "app" / "api" / "tasks.py",
            "^([ \\t]+)if not actions and repo\\.get_task\\(task_id\\) is None:$",
            "\\1if False:  # 变异: 不再对不存在的任务返 404",
            ["tests/tasks/test_action_family_guard.py"],
        ),
        (
            # ⭐⭐⭐ 任务台的动作账本不再区分「取不到」与「没有」。
            r"[8-X] 任务台账本不再区分取不到与没有",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            "\\{detailPhase === 'ready' \\? \\(",
            "{store.selectedActions.length === 0 ? (",
            ["tests/workforceActionScope.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 元组断言检测器**失明** ⇒ 「空断言」那条守卫变成永远绿。
            #   ⭐ 这条变异打的是**守卫自己**: 因为它守的就是"检测器看得见",
            #     唯一能证明它看得见的方式, 就是让它看不见一次。
            r"[8-X] 元组断言检测器失明(空断言守卫永远绿)",
            BACKEND_ROOT / "tests" / "test_assert_not_vacuous_guard.py",
            "if isinstance\\(node, ast\\.Assert\\) and isinstance\\(node\\.test, ast\\.Tuple\\):",
            "if False:  # 变异: 检测器失明",
            ["tests/test_assert_not_vacuous_guard.py"],
        ),
        (
            # ⭐⭐⭐ 审批定案的 **CAS** 被摘掉 ⇒ 已定案的行可被后到的决定改写。
            #   后果: 审批行写着「已拒绝」, 而动作账本里那一行已经被执行成 EXECUTED
            #   —— 审批闸的审计语义整个反了。
            r"[8-X] 审批定案的 CAS 被摘掉(已定案的行可被改写)",
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            # ⚠️ 多行锚点必须**覆盖整个块**: SQL 那一行与参数元组那一行相邻,
            #   一起换才能让占位符与参数个数保持一致
            #   (否则那是运行错误, 不是行为变化 ⇒ 红因指错方向)。
            "^([ \\t]+)\\\"decided_at = \\? WHERE id = \\? AND status = \\?\\\",\\r?\\n[ \\t]+\\(to_status, decided_by, note, _now\\(\\), approval_id, from_status\\),$",
            "\\1\"decided_at = ? WHERE id = ?\",  # 变异: 审批定案的 CAS 被摘掉\n            (to_status, decided_by, note, _now(), approval_id),",
            ["tests/tasks/test_action_family_guard.py"],
        ),
        (
            # ⭐⭐ 并发护栏被摘掉 ⇒ 同一个任务并发跑两次会**两次进图**
            #   (两次 graph.ainvoke 写同一个 thread_id 的 checkpoint)。
            r"[8-X] 并发运行护栏被摘掉(同一个任务两次进图)",
            BACKEND_ROOT / "app" / "tasks" / "runner.py",
            "^([ \\t]+)if task_id in _INFLIGHT_TASKS:$",
            "\\1if False:  # 变异: 并发护栏被摘掉",
            ["tests/tasks/test_action_family_guard.py"],
        ),
        (
            # ⭐⭐ 「待批」这个集合不再排除已过期的单。
            #   ⇒ 「待我审批 N」把**谁都批不了**的单算进去。
            r"[8-X] 待批集合不再排除已过期的单",
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            # ⚠️ WHERE 与 params 两行一起换: 少了 params 那一行,
            #   占位符与参数个数就对不上 ⇒ 那是运行错误, 不是行为变化。
            "where \\+= \\\" AND \\(a\\.expires_at IS NULL OR a\\.expires_at >= \\?\\)\\\"\\r?\\n        params = \\(\\*params, _now\\(\\)\\)",
            "where += \"\"  # 变异: 待批集合不再排除已过期的单\n        params = params",
            ["tests/tasks/test_action_family_guard.py"],
        ),
        (
            # ⭐⭐⭐ 批准后的**无条件许诺**复活 ⇒ 恢复失败时界面仍在说
            #   「已批准, 任务将自动继续执行」(界面许诺做不到的事)。
            r"[8-X] 批准后的无条件许诺复活(不读 resume.error)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            # ⭐ 同一行在文件里有两处(批准 / 拒绝)⇒ 用**前瞻**看下一行说的是
            #   「已批准」还是「已拒绝」⇒ 唯一。
            "const resumeError = row\\.resume\\?\\.error(?=\\r?\\n                    if \\(resumeError\\) \\{\\r?\\n                      message\\.warning\\(`已批准)",
            "const resumeError = undefined  // 变异: 不读 resume.error",
            ["tests/workforceActionScope.test.tsx"],
        ),
        (
            # ⭐⭐ 明细**在飞**标志被摘掉 ⇒ 界面在还没取到的时候
            #   就断言「这个任务还没有执行任何动作」。
            r"[8-X] 明细在飞标志被摘掉(还没取到就说没有动作)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            "^([ \\t]+)loadingTaskDetail: !!taskId,$",
            "\\1loadingTaskDetail: false,  // 变异: 明细在飞标志被摘掉",
            ["tests/workforceActionScope.test.tsx"],
        ),
        (
            # ⭐⭐ 明细失败写回**执行失败**那个槽位 ⇒ 账本面板读不到它,
            #   而执行失败又会被当成"明细取不到"。
            r"[8-X] 明细失败写回了执行失败那个槽位(两个失败不分家)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            "set\\(\\{ detailError: e\\.message, loadingTaskDetail: false \\}\\)",
            "set({ actionError: e.message, loadingTaskDetail: false })  // 变异: 明细失败写回执行失败那个槽位",
            ["tests/workforceActionScope.test.tsx"],
        ),
        (
            # ⭐⭐ 终态集又硬编码了一份 ⇒ 同一份规则有两个真相源。
            #   状态机一旦新增终态(如 TIMEOUT), 它会把它当成"进行中",
            #   而名册/办公室(走真源)判成 idle。
            r"[8-X] 终态集又硬编码了一份(第二份真相源)",
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            # ⭐ 用 **前瞻** 消歧: 同一行在文件里有 5 处,
            #   而"下一行是 count_active_tasks 独有的 where.append"才是判据。
            #   ⇒ 前瞻不消费换行 ⇒ 替换只动那一行, 不会吃掉后面的内容。
            "^([ \\t]+)terminals = tuple\\(sorted\\(s\\.value for s in _sm\\.TERMINAL_STATES\\)\\)\\r?\\n(?=[ \\t]+where\\.append\\(f\\\"status NOT IN)",
            "\\1terminals = (\"DONE\", \"FAILED\", \"CANCELLED\")  # 变异: 终态集又硬编码了一份",
            ["tests/tasks/test_action_family_guard.py"],
        ),
        (
            # ⭐⭐ 过期请求的**失败**不再校验落点 ⇒ 上一个任务的失败
            #   顶着下一个任务的面板显示。
            r"[8-X] 过期请求的失败不再校验落点(错误串台)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            "if \\(get\\(\\)\\.selectedTaskId !== taskId\\) return\\r?\\n      set\\(\\{ detailError: e\\.message, loadingTaskDetail: false \\}\\)",
            "// 变异: 过期请求的失败不再校验落点\n      set({ detailError: e.message, loadingTaskDetail: false })",
            ["tests/workforceActionScope.test.tsx"],
        ),
        # ============================================================
        # # 8-X 覆盖矩阵: 用例级覆盖矩阵治理的专属变异 (58 条用例 完全化)
        #   （2026-11-01 批次 8-X: 覆盖矩阵补齐 —— 58 条用例的专属变异）
        # ============================================================
        (
            r"[8-W] 扫描器对 GraphView.tsx 失明(自证用例永远绿)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "drawerFamily.test.tsx",
            r"^([ \t]+)for \(const file of allFiles\(SRC, \['\.tsx'\]\)\) \{",
            "\\1for (const file of allFiles(SRC, ['.tsx']).filter((f) => !f.includes('GraphView'))) {",
            ["tests/drawerFamily.test.tsx"],
        ),
        (
            r"[8-W] 扫描结果少一个外壳(数量闸门被整段删掉骗过)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "drawerFamily.test.tsx",
            r"^const SHELLS = scanDrawerShells\(\)\r?$",
            "const SHELLS = scanDrawerShells().slice(0, -1)  // 变异: 有一个抽屉外壳被整段删掉了",
            ["tests/drawerFamily.test.tsx"],
        ),
        (
            r"[8-W] DRAWER_WIDTHS 里写死像素(窄屏抽屉出屏)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "drawer.ts",
            r"^([ \t]+)'retrieval-config': 'min\(320px, 100vw\)',\r?$",
            "\\1'retrieval-config': '320px',  // 变异: 宽度写死像素",
            ["tests/drawerFamily.test.tsx"],
        ),
        (
            r"[8-W] 抽屉正文里又铺了一层全屏遮罩(页面上真的有遮罩)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "TraceRunDrawer.tsx",
            r"^([ \t]+)\{loading \? \(\r?$",
            "\\1{open && <div className=\"ant-drawer-mask\" />}{loading ? (",
            ["tests/drawerFamily.test.tsx"],
        ),
        (
            r"[8-W] ESC 兜底接到一个空回调(按 ESC 关不掉抽屉)",
            BACKEND_ROOT.parent / "frontend" / "src" / "hooks" / "useDrawerEscape.ts",
            r"^([ \t]+)onClose\(\)\r?$",
            "\\1// 变异: ESC 兜底不触发",
            ["tests/drawerFamily.test.tsx"],
        ),
        (
            r"[8-W] 点同一个人反而把详情清掉(骨架闪一下)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "office.ts",
            r"^([ \t]+)set\(\{ detail, loadingDetail: false \}\)\r?$",
            "\\1set(switched ? { detail, loadingDetail: false } : { detail: null, loadingDetail: false })",
            ["tests/drawerContent.test.tsx"],
        ),
        (
            r"[8-W] 抽屉正文只给员工 id 不给姓名(认不出当前选中的人)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeEmployeeDrawer.tsx",
            r"^([ \t]+)\{detail\.display_name\}\r?$",
            "\\1{detail.employee_id}",
            ["tests/drawerContent.test.tsx"],
        ),
        (
            r"[8-W] 预览区把文件名换成类型(看完认不出是哪份)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentManager.tsx",
            r"^([ \t]+)<span className=\"knowledge-doc-list-name\">\{previewDoc\.name\}</span>\r?$",
            "\\1<span className=\"knowledge-doc-list-name\">{previewDoc.type}</span>",
            ["tests/drawerContent.test.tsx"],
        ),
        (
            r"[8-W] 「关闭预览」按钮点了没反应(预览收不回去)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentManager.tsx",
            r"^([ \t]+)<Button size=\"small\" onClick=\{\(\) => setPreviewDoc\(null\)\}>\r?$",
            "\\1<Button size=\"small\" onClick={() => undefined}>",
            ["tests/drawerContent.test.tsx"],
        ),
        (
            r"[8-W] 文档详情只显示 id 不显示文件名(认不出是哪一份)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentDetailPanel.tsx",
            r"^([ \t]+)\{doc\.name\}\r?$",
            "\\1{doc.id}",
            ["tests/drawerContent.test.tsx"],
        ),
        (
            r"[8-W] 只进不出的通道又写回来了(openPreviewAfterJump 复活)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "navigation.ts",
            r"^([ \t]+)jumpToDocument: \(docId, view = 'docs'\) => set\(\{ pendingView: view, pendingDocId: docId \}\),\r?$",
            "\\1jumpToDocument: (docId, view = 'docs') => set({ pendingView: view, pendingDocId: docId, openPreviewAfterJump: true } as any),",
            ["tests/drawerContent.test.tsx"],
        ),
        (
            r"[8-X] 取不到团队时把提示说成「没有团队」(403 被读成没有)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPermissionModal.tsx",
            r"^([ \t]+)取不到团队列表（\{teamsError\}）—— 暂不能改团队归属；保存时\*\*不会\*\*动它。$",
            "\\1暂无团队（{teamsError}）—— 暂不能改团队归属；保存时**不会**动它。",
            ["tests/documentTeams.test.tsx"],
        ),
        (
            r"[8-X] loading 标志不复位(列表正常时下拉永远禁用)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPermissionModal.tsx",
            r"^([ \t]+)if \(!cancelled\) setTeamsLoading\(false\)\r?$",
            "\\1if (!cancelled) setTeamsLoading(true)  // 变异: loading 标志不复位",
            ["tests/documentTeams.test.tsx"],
        ),
        (
            r"[8-X] 已有归属被写回默认团队(保存请求不带真归属)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPermissionModal.tsx",
            r"^([ \t]+)if \(team\) patch\.team_id = team\r?$",
            "\\1if (team) patch.team_id = 'team_default'  // 变异: 已有归属被写回默认团队",
            ["tests/documentTeams.test.tsx"],
        ),
        (
            r"[8-X] 取不到团队列表时擅自写默认归属(失败时也不传 team_id)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DocumentPermissionModal.tsx",
            r"^([ \t]+)if \(team\) patch\.team_id = team\r?$",
            "\\1if (team || teamsError) patch.team_id = team || 'team_default'  // 变异: 取不到团队列表时擅自写默认归属",
            ["tests/documentTeams.test.tsx"],
        ),
        (
            r"[8-X] 自证时找不到 e2e-allow 标记(扫描器被判定为失明)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "e2eRaceHygiene.test.ts",
            r"^([ \t]+)readFileSync\(s\.abs, 'utf-8'\)\.includes\(ALLOW_MARK\),\r?$",
            "\\1readFileSync(s.abs, 'utf-8').includes(ALLOW_MARK + 'X'),  // 变异: 自证时找不到 e2e-allow 标记",
            ["tests/e2eRaceHygiene.test.ts"],
        ),
        (
            r"[8-X] 扫描器不认 e2e-allow 标注(合法放行被判成违规)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "e2eRaceHygiene.test.ts",
            r"^([ \t]+)const hasAllow = line\.includes\(ALLOW_MARK\)\r?$",
            "\\1const hasAllow = false  // 变异: 扫描器不认 e2e-allow 标注",
            ["tests/e2eRaceHygiene.test.ts"],
        ),
        (
            r"[8-X] poll 调用数不计入(数量闸门数不出会重试的断言)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "e2eRaceHygiene.test.ts",
            r"^([ \t]+)pollCalls\+\+\r?$",
            "\\1pollCalls += 0  // 变异: poll 调用数不计入",
            ["tests/e2eRaceHygiene.test.ts"],
        ),
        (
            r"[8-T] 失败文案不再否定「没有」(用户会把取不到读成没有)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            r"^(\s+)hint: '不是「没有」—— 是没取到。',\r?$",
            "\\1hint: '这是空列表。',  // 变异: 文案不再否定「没有」",
            ["tests/fetchState.test.tsx"],
        ),
        (
            r"[8-T] 消费点登记表指向不存在的文件(那个视图脱离管辖)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            r"\{ file: 'components/OfficeEmployeeDrawer\.tsx', label: '[^']*', kind: 'degraded' \},",
            "  { file: 'components/OfficeEmployeeDrawerMissing.tsx', label: '办公室 · 员工详情抽屉', kind: 'degraded' },  // 变异: 登记表指向了不存在的文件",
            ["tests/fetchState.test.tsx"],
        ),
        (
            r"[8-T] 豁免理由被清空(等于没登记)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            r"\{ file: 'components/CitationQualityPanel\.tsx', reason: '[^']*' \},",
            "  { file: 'components/CitationQualityPanel.tsx', reason: '' },  // 变异: 豁免理由被清空",
            ["tests/fetchState.test.tsx"],
        ),
        (
            r"[8-T] 成本面板的表不接管空态(落回 antd 的「暂无数据」)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "LlmCostPanel.tsx",
            r"^(\s+)locale=\{\{ emptyText: '暂无 LLM 调用记录' \}\}\r?$",
            "\\1locale={{ /* 变异: 忘了接管空态 */ }}",
            ["tests/fetchState.test.tsx"],
        ),
        (
            r"[8-T] 任务域的错误字段不再能清空(上一次失败清不掉)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^(\s+)tasksError: string \| null\r?$",
            "\\1tasksError: string  // 变异: 任务域的错误字段不再能清空",
            ["tests/fetchState.test.tsx"],
        ),
        (
            r"[8-T] 明细失败又并回共用的 error 字段(错误会串台且没人读)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^(\s+)detailError: string \| null\r?$",
            "\\1error: string | null",
            ["tests/fetchState.test.tsx"],
        ),
        (
            r"[8-T] 判据报不出违规文件的名字(反向自检当场咬住)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "fetchState.test.tsx",
            r"(?<=\.test\(text\)\) )out\.push\(c\.file\)",
            "out.push('')  // 变异: 判据报不出违规文件的名字",
            ["tests/fetchState.test.tsx"],
        ),
        (
            r"[8-T] 失败信号判据报不出违规文件的名字(反向自检当场咬住)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "fetchState.test.tsx",
            r"(?<=if \(!wired\) )out\.push\(c\.file\)",
            "out.push('')  // 变异: 判据报不出违规文件的名字",
            ["tests/fetchState.test.tsx"],
        ),
        (
            r"[8-T] 判定里的 degraded 分支被删掉(降级又被说成没有)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            r"^(\s+)if \(input\.degraded\) return 'degraded'\r?$",
            "\\1// 变异: degraded 分支被删掉了",
            ["tests/fetchState.test.tsx"],
        ),
        (
            r"[8-T] 判据认不出运行时数据的表(偷懒的表溜过去了)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "fetchState.test.tsx",
            r"^(\s+)return !trimmed\.startsWith\('\['\)\r?$",
            "\\1return false  // 变异: 判据不再认得出运行时数据的表",
            ["tests/fetchState.test.tsx"],
        ),
        (
            r"[8-T] 错误详情被吞掉(只剩一句「取不到」)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "FetchNotice.tsx",
            r"^(\s+)\{error\}\r?$",
            "\\1{''}  // 变异: 错误详情被吞掉",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            r"[8-T] 降级态说成「取不到」(降级与失败同形)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "FetchNotice.tsx",
            r"^(\s+)<div className=\"fe-fetch-title\">\{FETCH_NOTICE\.degraded\.title\}</div>\r?$",
            "\\1<div className=\"fe-fetch-title\">{FETCH_NOTICE.error.title}</div>  // 变异: 降级被说成取不到",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            r"[8-T] 空态被说成「取不到」(真的没有也说成失败)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "FetchNotice.tsx",
            r"^(\s+)\{emptyText\}\r?$",
            "\\1{FETCH_NOTICE.error.title}  // 变异: 空态被说成了「取不到」",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            r"[8-T] ready 相位也渲染东西(消费点与判定抢表现)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "FetchNotice.tsx",
            r"^(\s+)if \(phase === 'ready'\) return null\r?$",
            "\\1if (phase === 'ready') return <div data-testid=\"fetch-notice\" data-phase=\"ready\" />  // 变异: ready 相位也渲染东西",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            r"[8-T] 角色表没接失败信号(取不到也显示「还没有角色」)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "RoleManager.tsx",
            r"^(\s+)const rolePhase = fetchPhase\(\{ loading, error: loadError, count: roles\.length \}\)\r?$",
            "\\1const rolePhase = fetchPhase({ loading, count: roles.length })  // 变异: 失败信号没接进判定",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            r"[8-T] 扩展源空态措辞被换成「暂无数据」(真的没配也认不出来)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ExtensionManager.tsx",
            r"^(\s+)emptyText=\"还没有配置扩展源。\"\r?$",
            "\\1emptyText=\"暂无数据\"  // 变异: 真的没配也说成了 antd 的默认空态",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            r"[8-T] 运行数那一格被写死成「—」(正常账本也显示成取不到)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "ObservabilityPage.tsx",
            r"value: num\(summary\.runs\)",
            "/* 变异: 正常账本也显示成取不到 */ value: '—'",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            r"[8-T] 完整载荷也被当成降级(正常情况说成了「算不出来」)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "OfficeEmployeeDrawer.tsx",
            r"^(\s+)const taskDetailDegraded = taskDetailPhase === 'degraded'\r?$",
            "\\1const taskDetailDegraded = true  // 变异: 正常载荷也被当成降级",
            ["tests/fetchStateConsumers.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 8-X: 宽度提取器**只认带引号的键** ⇒ 判据失明。
            #   ⇒ DRAWER_WIDTHS 的 5 个键里只检查了 1 个 ⇒
            #     「每个值都是 min(x, 100vw)」这句判据实际只看着 retrieval-config。
            #   ⇒ 别的键写死像素也会全绿 ⇒ 守卫在假装自己看得见。
            # ⚠️ 这条变异打的是**守卫自己**(提取器) ⇒ 唯一能证明它看得见的
            #   方式, 就是让它看不见一次。
            r"[8-W] 宽度提取器只认带引号的键(判据失明 ⇒ 5 个键只查 1 个)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "drawerFamily.test.tsx",
            "^([ \\t]+)const re = /.*$",
            "\\1const re = /'([^']+)'\\s*:\\s*'([^']*)'/g  // 变异: 提取器只认带引号的键(5 个键只查 1 个 ⇒ 判据失明)",
            ["tests/drawerFamily.test.tsx"],
        ),
        # ============================================================
        # # 8-Y 主管 · 首页 + 员工名册 (21 条)
        #   (2026-11-01 批次 8-Y: 「取不到 ≠ 没有」在主管首页的漏网 +
        #    反隐式空态判据 + 覆盖矩阵把 chiefHome 接进来)
        # ============================================================
        (
            # ⭐⭐⭐ 团队速览又改回「没有就不渲染」⇒ 名册接口一挂, 整块**消失**,
            #   页面上既没有「取不到」也没有「没有」⇒ **沉默的失败**。
            r"[8-Y] 团队速览又改回没有就不渲染(沉默的失败)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"\{\(rosterPhase === 'error' \|\| employees\.length > 0\) && \(",
            "{employees.length > 0 && (",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 取不到时**也渲染成员卡** ⇒ 用户以为"团队是空的"。
            #   ⚠️ 用 `&& false` 而不是 `{false ? …}` —— 后者虽然 esbuild 能过,
            #   但读起来像"故意写死"; 这里保持**同一个条件形状**。
            r"[8-Y] 取不到时也渲染成员卡(团队被说成是空的)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"\{rosterPhase === 'error' \? \(",
            "{rosterPhase === 'error' && false ? (",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐ 真的为空时**也渲染团队区** ⇒ "没有团队"被演成了"有团队(空的)"。
            r"[8-Y] 真的为空时也渲染团队区",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"\{\(rosterPhase === 'error' \|\| employees\.length > 0\) && \(",
            "{(rosterPhase === 'error' || employees.length >= 0) && (",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐ 名册正常时也挂失败提示 ⇒ 成功被说成失败。
            r"[8-Y] 名册正常时也挂失败提示",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"\{rosterPhase === 'error' \? \(",
            "{rosterPhase === 'error' || rosterPhase === 'ready' ? (",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐ 重试按钮不再重新拉名册 ⇒ 用户只能干等。
            r"[8-Y] 重试不再重新拉名册",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"onRetry=\{\(\) => void loadRoster\(\)\}",
            "onRetry={() => undefined}",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 标题又用**本地兜底领域话术** ⇒ 违反 D6
            #   (stores/profile.ts: 「不回退任何本地文案」)。
            r"[8-Y] 标题又本地兜底领域话术",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"\{welcome\?\.title \?\? '主管'\}",
            "{welcome?.title ?? '您好，我是主管'}",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐ 标题**不再读后端** ⇒ 换了域还在说旧的话。
            r"[8-Y] 标题不再读后端文案",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"\{welcome\?\.title \?\? '主管'\}",
            "{'主管'}",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐⭐ description 又本地兜底**能力宣称** ⇒ 接口挂了还在说能派单/咨询/
            #   综合作答 ⇒ 「界面不许许诺做不到的事」; 而且能力条已经列了同样三条。
            r"[8-Y] description 又本地兜底能力宣称",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"\{welcome\.description\}",
            "{'团队的主管：把您的问题派给最合适的专业 Agent 或虚拟员工，必要时发起咨询并综合作答。'}",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐ 「开始对话」不再去 chat。
            r"[8-Y] 开始对话不再去 chat",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"onClick=\{\(\) => jumpToView\('chat'\)\}",
            "onClick={() => jumpToView('office')}",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 常见问题点击**不再带上问题** ⇒ "点了常见问题却什么都没发生"。
            r"[8-Y] 常见问题点击不再带上问题",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"onClick=\{\(\) => jumpToChatWithQuestion\(s\.label\)\}",
            "onClick={() => jumpToView('chat')}",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐ 建议词区不再门控 ⇒ 空壳常驻(建议词没到也摆一节标题)。
            r"[8-Y] 建议词区不再门控",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"\{suggestions\.length > 0 && \(",
            "{suggestions.length >= 0 && (",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐ 成员卡点击不再跳转工作台。
            r"[8-Y] 成员卡点击不再跳转工作台",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"onClick=\{\(\) => jumpToEmployee\(e\.employee_id\)\}",
            "onClick={() => undefined}",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐ 快捷入口「任务台」指向了别的视图 ⇒ 深链失效。
            r"[8-Y] 快捷入口任务台指向别的视图",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ChiefHome.tsx",
            r"view: 'tasks'",
            "view: 'approvals'",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐⭐ consumeQuestion 不再清空 ⇒ 每次重挂都重发同一问。
            r"[8-Y] consumeQuestion 不再清空",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "navigation.ts",
            r"if \(q\) set\(\{ pendingQuestion: null \}\)",
            "if (q) { /* 变异: 取走不再清空 */ }",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐ consumeQuestion 空态返回空串而不是 null。
            r"[8-Y] consumeQuestion 空态返回空串",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "navigation.ts",
            r"return q$",
            "return q ?? ''",
            ["tests/chiefHome.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 长度门控登记表里 ChiefHome 的条目被**删掉** ⇒
            #   那一处隐式空态"没人认领" ⇒ 反向守卫对它失明。
            r"[8-Y] 长度门控登记表少登记一个",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            "  \\{\\n    file: 'components/ChiefHome\\.tsx',\\n    occurrences: 1,\\n    reason: '[^']*',\\n  \\},\\n",
            "",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 登记的**处数**与实际不符 ⇒ 同一文件里又长出一处隐式空态
            #   (或者旧的被改掉了) ⇒ 没人知道。
            r"[8-Y] 长度门控的处数与实际不符",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            "    file: 'components/ChiefHome\\.tsx',\\n    occurrences: 1,",
            "    file: 'components/ChiefHome.tsx',\n    occurrences: 2,  // 变异: 登记的处数与实际不符",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐ 登记**理由**被清空 ⇒ 等于没登记(与豁免表同款纪律)。
            r"[8-Y] 长度门控的登记理由被清空",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            "    reason: '引用来源子集[^\\n]*',",
            "    reason: '',  // 变异: 登记理由被清空",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 判据不再抓隐式空态 ⇒ 整个「反隐式空态」规则失明。
            #   ⚠️ 这条打的是**判据自己**: 唯一能证明它看得见的办法, 就是让它看不见一次。
            r"[8-Y] 隐式空态判据失明(抓不到长度门控)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "fetchState.test.tsx",
            r"  return \[\.\.\.lengthGatedCounts\(files\)\.keys\(\)\]\.filter\(\(f\) => !registered\.has\(f\)\)\.sort\(\)",
            "  return [...lengthGatedCounts(files).keys()].filter((f) => !registered.has(f) && false).sort()  // 变异: 判据不再抓隐式空态",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 处数判据不再报出不一致 ⇒ 同一文件里新长出一处也没人知道。
            r"[8-Y] 处数判据不再报出不一致",
            BACKEND_ROOT.parent / "frontend" / "tests" / "fetchState.test.tsx",
            r"    if \(actual !== g\.occurrences\) out\.push\(\{ file: g\.file, expected: g\.occurrences, actual \}\)",
            "    if (actual !== g.occurrences) { /* 变异: 处数判据不再报出不一致 */ }",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 提取器不再剥注释 ⇒ 注释里的代码样例被当成真代码 ⇒ 假红。
            r"[8-Y] 提取器不再剥注释(注释里的样例被当成真代码)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "fetchState.test.tsx",
            r"    const n = \(stripComments\(text\)\.match\(LENGTH_GATE_PATTERN\) \?\? \[\]\)\.length",
            "    const n = (text.match(LENGTH_GATE_PATTERN) ?? []).length  // 变异: 不剥注释",
            ["tests/fetchState.test.tsx"],
        ),
        # ================================================================
        # 批次 8-Z: 管理台 —— 独立的数据源不许绑成一个失败单元
        # ================================================================
        (
            # ⭐⭐⭐ 角色清单与权限清单又绑成一个失败单元 ⇒ 权限清单一挂,
            #   **角色清单虽然取到了却被整个丢弃** ⇒ 表里显示「取不到」+ 错误详情
            #   写着「权限清单端点 500」⇒ ① 管理员以为系统里一个角色都没有
            #   (后端永远有 admin/editor/viewer) ② 排查被引到 /admin/roles。
            #   ⚠️ 落点必须落在守卫**真的依赖**的那段代码上 (allSettled ⇒ all),
            #     换成「判据自己」那种落点会让守卫照样绿 (8-W 教训)。
            r"[8-Z] 角色清单与权限清单又绑成一个失败单元",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "RoleManager.tsx",
            r"const \[rolesRes, permsRes\] = await Promise\.allSettled\(\[\s*listRoles\(\), listPermissions\(\)\]\)\r?$",
            "const [rolesRes, permsRes] = await Promise.all([listRoles(), listPermissions()])  // 变异: 又绑成一个失败单元",
            ["tests/adminIndependentSources.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 权限矩阵不再说明「权限清单取不到」⇒ 矩阵静默地变成一个
            #   **空的勾选组** ⇒ 用户以为"这个类别没有权限" (而真相是取不到)。
            r"[8-Z] 权限矩阵不再说明取不到",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "RoleManager.tsx",
            r"\{permissionsError \? \(",
            "{false ? (  // 变异: 权限矩阵不再说明取不到",
            ["tests/adminIndependentSources.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 用户清单与角色/团队清单又绑成一个失败单元 ⇒ 角色清单一挂,
            #   **用户清单虽然取到了却被整个丢弃** ⇒ 管理员以为系统里一个用户都没有
            #   (后端永远有 admin) ⇒ 还会去重建用户/重置密码。
            r"[8-Z] 用户清单与角色团队清单又绑成一个失败单元",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "UserManager.tsx",
            r"const \[usersRes, rolesRes, teamsRes\] = await Promise\.allSettled\(\[\r?$",
            "const [usersRes, rolesRes, teamsRes] = await Promise.all([  // 变异: 又绑成一个失败单元",
            ["tests/adminIndependentSources.test.tsx"],
        ),
        (
            # ⭐⭐ 局部说明不再渲染 ⇒ 角色/团队清单取不到这件事**静默**了
            #   ⇒ 界面上既没有数据, 也没有「取不到」⇒ 又是**沉默的失败**。
            r"[8-Z] 局部说明不再渲染",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "UserManager.tsx",
            r"\{rolesError \|\| teamsError \? \(",
            "{false ? (  // 变异: 局部说明不再渲染",
            ["tests/adminIndependentSources.test.tsx"],
        ),
        # ================================================================
        # 批次 8-AA: 「待批 N」—— 「取不到」不许被渲染成「0」
        # ================================================================
        (
            # ⭐⭐⭐ 「待批 N」只判口径、**不判失败** ⇒ loadApprovals 失败时,
            #   store 把 approvalsTotal 清零却**仍然记着** approvalsScope
            #   ⇒ 这个纯函数返回 **0** ⇒ 「审批端点挂了」被渲染成「没有待批」
            #   ⇒ 通知 FAB 是**常驻**表面 ⇒ 徽标整枚消失 ⇒ 审批被静默跳过。
            #   (探针实测: {"approvalsTotal":0,"approvalsScope":{"status":"pending"},
            #     "approvalsLoadError":"E2E 注入的故障","pendingApprovalCount":0})
            r"[8-AA] 「待批 N」不认失败(取不到被算成了 0)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)if \(pendingApprovalUnavailable\(state\)\) return null\r?$",
            r"\1// 变异: 取不到时也返回一个数(把「算不出来」算成了 0)",
            ["tests/approvalCountUnknown.test.tsx"],
        ),
        (
            # ⭐⭐ 通知 FAB 在「取不到」时**不显示问号徽标** ⇒ 徽标空着
            #   = 与「真的是 0」完全一样 ⇒ 用户读成"没有待批" ⇒ 审批被静默跳过。
            r"[8-AA] 通知 FAB 取不到时不显示问号徽标",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "MessageDock.tsx",
            r"^([ \t]+)\{approvalsUnavailable \? \(\r?$",
            r"\1{false ? (  // 变异: 取不到时不显示问号徽标",
            ["tests/approvalCountUnknown.test.tsx"],
        ),
        (
            # ⭐⭐ 把「真的是 0」也显示成问号 ⇒ 「正常」被误读成「不知道」。
            r"[8-AA] 通知 FAB 把真的是 0 也显示成问号",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "MessageDock.tsx",
            r"^([ \t]+)\{approvalsUnavailable \? \(\r?$",
            r"\1{(approvalsUnavailable || badgeCount === 0) ? (  // 变异: 真的是 0 也显示问号",
            ["tests/approvalCountUnknown.test.tsx"],
        ),
        (
            # ⭐⭐ 「没取过」也显示问号 ⇒ 首屏永远挂着一个问号 ⇒ 噪音,
            #   而且用户无从下手(根本没试过 ⇒ 无话可说)。
            r"[8-AA] 通知 FAB 把没取过也显示成问号",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "MessageDock.tsx",
            r"^([ \t]+)\{approvalsUnavailable \? \(\r?$",
            r"\1{(approvalsUnavailable || badgeCount === null) ? (  // 变异: 没取过也显示问号",
            ["tests/approvalCountUnknown.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 通知抽屉的「待我审批」区段取不到时不显示问号。
            r"[8-AA] 通知抽屉取不到时不显示问号徽标",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "NotificationDrawer.tsx",
            r"^([ \t]+)\{unknown \? \(\r?$",
            r"\1{false ? (  // 变异: 取不到时不显示问号徽标",
            ["tests/approvalCountUnknown.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 审批中心页签取不到时不显示问号。
            r"[8-AA] 审批中心页签取不到时不显示问号徽标",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)\{approvalsUnavailable \? \(\r?$",
            r"\1{false ? (  // 变异: 取不到时不显示问号徽标",
            ["tests/approvalCountUnknown.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 名册取不到时抽屉不再说「取不到」⇒「没有员工在推进任务」
            #   回到抽屉里 ⇒ 把一次数据库故障演成了日常。
            r"[8-AA] 名册取不到时抽屉不再说取不到",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "NotificationDrawer.tsx",
            r"^([ \t]+)\{rosterPhase === 'error' \? \(\r?$",
            r"\1{false ? (  // 变异: 名册取不到时不显示「取不到」",
            ["tests/approvalCountUnknown.test.tsx"],
        ),
        # ================================================================
        # 批次 8-AB: 计数的三态 —— 「取不到 / 还没取过 / 真值」必须可区分
        # ================================================================
        # ⭐⭐⭐ 8-AB 的两个实测缺陷 (静态扫 + 浏览器级探针取证, 不是推演):
        #   ① 员工工作台「任务 (0)」与**同一块面板**的正文「取不到这份数据」打架
        #      ⇒ 用户读成"这个员工没有任务" ⇒ 于是**再派一单**
        #      (8-T 修的正是这个后果 —— 修了正文, 漏了页签标签)。
        #   ② 任务台页签: **加载中**显示 store 初始值 0 ⇒ "还没取过"被渲染成
        #      "真的是 0"; **取不到**显示 '—' ⇒ 而 '—' 是"还没取到"的语言
        #      ⇒ 两个状态被压成一个 (AGENTS §172)。
        # ⭐ 修法: 规则收成**一处** —— fetchState.ts 的 countLabel() 纯函数,
        #   两个页签都调它 ⇒ 以后新增消费点不会再各写一份判断。
        # ── ① ~ ⑥: 纯函数层 (fetchState.ts) ──────────────────────────
        (
            # ⭐⭐⭐ 「取不到」写成「还没取到」⇒ 两个状态又压成一个 (§172)。
            #   专属打红: fetchState.test.tsx 的「取不到 ⇒ 显示「?」」那一条。
            r"[8-AB] countLabel 把「取不到」写成「还没取到」",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            r"^([ \t]+)if \(input\.phase === 'error'\) return UNKNOWN_COUNT_LABEL\r?$",
            r"\1if (input.phase === 'error') return NOT_FETCHED_COUNT_LABEL  // 变异: 取不到也写成「还没取到」",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐ 「还在取」写成数字 ⇒ "还没取过"被渲染成"真的是 0"。
            #   专属打红: 「还在取 ⇒ 显示「—」」那一条。
            r"[8-AB] countLabel 把「还在取」写成数字",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            r"^([ \t]+)if \(input\.phase === 'loading'\) return NOT_FETCHED_COUNT_LABEL\r?$",
            r"\1if (input.phase === 'loading') return String(input.count ?? 0)  // 变异: 还在取也渲染成数字",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐ 「算不出来」(degraded) 写成问号 ⇒ 变成"取挂了"(它还在跑)。
            #   专属打红: 「算不出来(degraded) ⇒ 显示「—」」那一条。
            r"[8-AB] countLabel 把「算不出来」写成问号",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            r"^([ \t]+)if \(input\.phase === 'degraded'\) return NOT_FETCHED_COUNT_LABEL\r?$",
            r"\1if (input.phase === 'degraded') return UNKNOWN_COUNT_LABEL  // 变异: 算不出来也写成问号",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 「还没取过」(count=null) 写成 0 ⇒ 口径不匹配时显示别人的 0。
            #   专属打红: 「还没取过(count=null) ⇒ 显示「—」」那一条。
            r"[8-AB] countLabel 把「还没取过」写成 0",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            r"^([ \t]+)if \(input\.count === null\) return NOT_FETCHED_COUNT_LABEL\r?$",
            r"\1if (input.count === null) return '0'  // 变异: 还没取过也渲染成 0",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 把**真的是 0** 也抹成占位 ⇒ "确实没有"被说成"不知道"
            #   ⇒ 用户宁可再派一单 (与缺陷 ① 同一个后果, 反向踩坑)。
            #   专属打红: 「真的有 0 ⇒ 显示「0」」那一条(正对照)。
            r"[8-AB] countLabel 把真的是 0 也写成占位",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            r"^([ \t]+)return String\(input\.count\)\r?$",
            r"\1return input.count === 0 ? NOT_FETCHED_COUNT_LABEL : String(input.count)  // 变异: 真的是 0 也抹成占位",
            ["tests/fetchState.test.tsx"],
        ),
        (
            # ⭐⭐ 把真值**改写**(乘 2) ⇒ 页签上的数与表格里的数对不上。
            #   专属打红: 「真的有 5 ⇒ 显示「5」」那一条。
            r"[8-AB] countLabel 把真值改写",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "fetchState.ts",
            r"^([ \t]+)return String\(input\.count\)\r?$",
            r"\1return String(input.count * 2)  // 变异: 真值被改写",
            ["tests/fetchState.test.tsx"],
        ),
        # ── ⑦ ~ ⑪: 消费点层 (两个页签标签) ───────────────────────────
        (
            # ⭐⭐⭐ 员工工作台的页签标签**退回老写法** ⇒ 取不到时显示「任务 (0)」
            #   ⇒ 与正文「取不到这份数据」**同屏打架** ⇒ 用户**再派一单**。
            #   专属打红: countThreeState.test.tsx 的 E1 那一条。
            r"[8-AB] 员工工作台页签退回「总数为 0 就写 0」",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"^([ \t]+)label: `任务 \(\$\{countLabel\(\{ count: myTaskTotal, phase: taskPhase \}\)\}\)`,\r?$",
            r"\1label: `任务 (${myTaskTotal ?? '—'})`,  // 变异: 退回「总数为 0 就写 0」的老写法",
            ["tests/countThreeState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 员工工作台的页签标签把**相位写死成 error** ⇒ 真的是 0 时
            #   也显示「任务 (?)」⇒ "确实没有"被说成"取不到"。
            #   专属打红: countThreeState.test.tsx 的 E2 那一条(正对照)。
            r"[8-AB] 员工工作台页签把相位写死成 error",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"^([ \t]+)label: `任务 \(\$\{countLabel\(\{ count: myTaskTotal, phase: taskPhase \}\)\}\)`,\r?$",
            r"\1label: `任务 (${countLabel({ count: myTaskTotal, phase: 'error' as never })})`,  // 变异: 相位写死成 error",
            ["tests/countThreeState.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 任务台页签**不认失败** ⇒ 取不到时走 count 分支 ⇒ 显示「任务台 (0)」。
            #   专属打红: countThreeState.test.tsx 的 W1 那一条。
            r"[8-AB] 任务台页签不认失败",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)error: tasksErrorIsMine,\r?$",
            r"\1error: null,  // 变异: 不认失败(取不到被算成了 0)",
            ["tests/countThreeState.test.tsx"],
        ),
        (
            # ⭐⭐ 任务台页签**不认还在取** ⇒ 加载中显示 store 初始值 0
            #   ⇒ "还没取过"被渲染成"真的是 0"。
            #   专属打红: countThreeState.test.tsx 的 W2 那一条。
            r"[8-AB] 任务台页签不认还在取",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)loading: store\.loadingTasks,\r?$",
            r"\1loading: false,  // 变异: 不认还在取(加载中显示成了 0)",
            ["tests/countThreeState.test.tsx"],
        ),
        (
            # ⭐⭐ 任务台页签**把总数丢掉**(传 null) ⇒ 真的是 0 时显示「任务台 (—)」
            #   ⇒ "确实没有"被说成"还没取到"。
            #   ⚠️ 锚点必须匹配**整行** —— `count: store.tasksTotal` 是**嵌在**
            #   `label: \`任务台 (${countLabel({ … })})\`` 里的, 不是独立一行
            #   ⇒ 按独立行写锚点会命中 0 次(实测踩到, 被 --check-anchors 抓出来)。
            #   专属打红: countThreeState.test.tsx 的 W3 那一条(正对照)。
            r"[8-AB] 任务台页签把总数丢掉",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)label: `任务台 \(\$\{countLabel\(\{ count: store\.tasksTotal, phase: taskPhase \}\)\}\)`,\r?$",
            r"\1label: `任务台 (${countLabel({ count: null, phase: taskPhase })})`,  // 变异: 把总数丢掉(真的是 0 也显示成占位)",
            ["tests/countThreeState.test.tsx"],
        ),
        # ============================================================
        # 2026-11-02 批次 8-AC: 覆盖矩阵**存量治理**(分批补齐 · 第一批)
        # ============================================================
        # ⭐ 本批**不改产品**: 下面这些用例断言的性质, 产品**已经**满足;
        #   本批做的是把「这些性质有人证明过」这件事**变成账**(注册表 + 用例级矩阵)。
        #   ⇒ 8-AC 的主题是**覆盖**, 不是**修复**。
        # ⭐⭐ 背景: 「清单 ≠ 覆盖」—— 矩阵只登记 26/89 个前端守卫文件
        #   ⇒ 另 63 个文件 / 551 条用例**一条都没被证明过**。本批接进 6 个文件 / 14 条用例。
        # ⭐ 锚点约定: 目标是 CRLF 文件时一律用 **(?=\r?$)**(不消费 \r)
        #   ⇒ 变异期间该行仍以 CRLF 收尾 ⇒ 不制造孤立 LF(混合行尾)。
        #   ⚠️ 既有条目不改(8-P 那条仍用 \r?$ ⇒ 本批不动它)。
        (
            # ⭐⭐ API 层: 刷新拿到新 token 后**不重发原请求** ⇒ 换到的 token 没人用。
            #   专属打红: documentsAuthRefresh.test.ts 的「401 → 自动 refresh → 重发成功」。
            r"[8-AC] refresh 成功后不重发原请求(换到的新 token 没人用)",
            BACKEND_ROOT.parent / "frontend" / "src" / "api" / "client.ts",
            r"^([ \t]+)res = await doFetch\(\)(?=\r?$)",
            r"\1// 变异: 刷新成功后不重发原请求(换到的新 token 没人用)",
            ["tests/documentsAuthRefresh.test.ts"],
        ),
        (
            # ⭐⭐ API 层: 401 的统一中文文案被后端英文 detail 顶替 ⇒ 界面上冒出英文错误。
            #   专属打红: documentsAuthRefresh.test.ts 的「refresh 也失败时抛中文统一文案」。
            r"[8-AC] 401 的统一中文文案退回后端英文 detail",
            BACKEND_ROOT.parent / "frontend" / "src" / "api" / "client.ts",
            r"^([ \t]+)throw new ApiError\('未登录或登录已过期', 401\)(?=\r?$)",
            r"\1throw new ApiError('Invalid or expired token', 401)  // 变异: 统一中文文案退回后端英文 detail",
            ["tests/documentsAuthRefresh.test.ts"],
        ),
        (
            # ⭐⭐ API 层: 上传体被 JSON 序列化 ⇒ 客户端补上 JSON Content-Type,
            #   后端收不到 multipart ⇒ 文件解析失败。
            #   专属打红: documentsAuthRefresh.test.ts 的「uploadDocument … 不带 JSON Content-Type」。
            r"[8-AC] 上传体被 JSON 序列化(FormData 因此被打上 JSON Content-Type)",
            BACKEND_ROOT.parent / "frontend" / "src" / "api" / "documents.ts",
            r"^([ \t]+)body: formData,(?=\r?$)",
            r"\1body: JSON.stringify(formData),  // 变异: FormData 被序列化成字符串(客户端就会补 JSON Content-Type)",
            ["tests/documentsAuthRefresh.test.ts"],
        ),
        (
            # ⭐⭐⭐ store: decide 把后端返回的 status='expired' 改写成 'approved'
            #   ⇒ 界面对着一条**过期**的单子说「已批准」(谎报)。
            #   专属打红: approvalDecideFeedback.test.ts 的「A4 原样返回」。
            r"[8-AC] decide 把过期单改写成已批准(界面会说谎)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)return row\r?$",
            r"\1row.status = 'approved'; return row  // 变异: 过期单被改写成已批准(界面会说谎)",
            ["tests/approvalDecideFeedback.test.ts"],
        ),
        (
            # ⭐⭐⭐ store: decide 把异常吞掉并返回 void ⇒ 403(自审批拦截)被演成「成功」。
            #   专属打红: approvalDecideFeedback.test.ts 的「403 必须抛出」。
            r"[8-AC] decide 吞掉异常并返回 void(403 被演成成功)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)throw e(?=\r?\n[ \t]*\} finally \{\r?\n[ \t]+set\(\{ deciding: null \}\))",
            r"\1return undefined as unknown as ApprovalItem  // 变异: 吞掉异常并返回 void(403 被演成成功)",
            ["tests/approvalDecideFeedback.test.ts"],
        ),
        (
            # ⭐⭐ store: 批准成功后**不刷新任务列表** ⇒ 任务状态永远停在旧值。
            #   专属打红: approvalDecideFeedback.test.ts 的「刷新审批与任务列表」。
            r"[8-AC] decide 批完不刷任务列表(任务状态永远停在旧值)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)await get\(\)\.loadTasks\(get\(\)\.tasksScope \?\? undefined\)(?=\r?\n[ \t]+if \(get\(\)\.selectedTaskId\))",
            r"\1// 变异: 批完不刷任务列表(任务状态永远停在旧值)",
            ["tests/approvalDecideFeedback.test.ts"],
        ),
        (
            # ⭐⭐⭐ 守卫**自己**: CSS 扫描器只检查每份文件的**第一条**规则
            #   ⇒ 后面所有规则里的死类名都不再被报出来(守卫静默半失明)。
            #   ⭐ 硬事实: 被测的扫描逻辑就**定义在本守卫文件内部**(喂的是硬编码字符串)
            #     ⇒ 任何产品源码改动都打不红它 ⇒ 只能打**判据自己**(8-W/8-X/8-Y 同款)。
            #   专属打红: deadCssClassGuard.test.ts 的「扫描器本身有效」。
            r"[8-AC] 扫描器只看每份 CSS 的第一条规则(后面所有规则都不再检查)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "deadCssClassGuard.test.ts",
            r"^([ \t]+)while \(\(m = re\.exec\(stripped\)\) !== null\) \{\r?$",
            r"\1if ((m = re.exec(stripped)) !== null) {  // 变异: 扫描器只看每份 CSS 的第一条规则 ⇒ 后面所有规则都不再检查",
            ["tests/deadCssClassGuard.test.ts"],
        ),
        (
            # ⭐⭐ 守卫**自己**: 剥注释只认跨行块注释 ⇒ 单行 `//` 注释里提到的类名
            #   被算成死规则 ⇒ 守卫开始**误报**(误判比漏判更坏)。
            #   专属打红: deadCssClassGuard.test.ts 的「剥注释有效」。
            r"[8-AC] 剥注释只认跨行块注释(单行注释里的类名被算成死规则)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "deadCssClassGuard.test.ts",
            r"^([ \t]+)return css\.replace\(/\\/\\\*\[\\s\\S\]\*\?\\\*\\//g, ''\)\r?$",
            r"\1return css.replace(/\/\*[\s\S]*?\n[\s\S]*?\*\//g, '')  // 变异: 只剥跨行块注释 ⇒ 单行注释里的类名被算成死规则",
            ["tests/deadCssClassGuard.test.ts"],
        ),
        (
            # ⭐⭐ 观测页: 查不到 span 时**不给**空态说明 ⇒ 又变回一片空白
            #   (「算不出来」被演成「没有」—— 本项目反复禁止的那一类)。
            #   专属打红: observabilityRunEmpty.test.tsx 的「必须给出说明」。
            r"[8-AC] 观测页查不到 run 时不给空态说明(又变回一片空白)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "pages" / "ObservabilityPage.tsx",
            r"^([ \t]+)\{spans && spans\.length === 0 && \(\r?$",
            r"\1{spans && spans.length !== 0 && (  // 变异: 空态说明只在「有 span」时出现 ⇒ 查不到 run 时又变回一片空白",
            ["tests/observabilityRunEmpty.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 前端: 审批「批准」按钮的 aria-label 被删 ⇒ 变成**无名图标按钮**
            #   (读屏器只会念「按钮」; 自动化定位不到)。
            #   ⚠️ 这正是 iconButtonNames 守卫文件头里记的历史缺陷 ⇒ 复原它。
            #   专属打红: iconButtonNames.test.ts 的「没有任何无名图标按钮」。
            r"[8-AC] 审批「批准」按钮的无障碍名被删了(变成无名图标按钮)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r'^([ \t]+)aria-label="批准"(?=\r?$)',
            r"\1// 变异: 批准按钮的 aria-label 被删了(变成无名图标按钮)",
            ["tests/iconButtonNames.test.ts"],
        ),
        (
            # ⭐⭐⭐ 前端: 扩展源「检测」按钮的 aria-label 被删 ⇒ 扫描器自检那条用例变红。
            #   ⚠️ **会连带**打红同文件的「没有任何无名图标按钮」(全局扫描含本文件)
            #   ⇒ 宽是诚实的(注册表已有同款先例: 「必然连带打红…⇒ 宽是诚实的」)。
            #   专属打红: iconButtonNames.test.ts 的「扫描器本身能认出带名字的图标按钮」。
            r"[8-AC] 扩展源「检测」按钮的无障碍名被删了(扫描器自检变红)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "ExtensionManager.tsx",
            r'^([ \t]+)type="text" size="small" aria-label=\{`检测 \$\{r\.name\}`\}(?=\r?$)',
            r'\1type="text" size="small"  // 变异: 检测按钮的 aria-label 被删了(变成无名图标按钮)',
            ["tests/iconButtonNames.test.ts"],
        ),
        (
            # ⭐⭐ 前端: 演示档角标的 data-testid 被改 ⇒ 上层断言找不到角标
            #   (演示/真实在 UI 上再也分不开)。
            #   专属打红: demoBadgeGuard.test.tsx 的「渲染出可断言的角标」。
            r"[8-AC] DemoBadge 角标的 data-testid 被改(上层断言找不到角标)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "DemoBadge.tsx",
            r'^([ \t]+)data-testid="demo-badge"(?=\r?$)',
            r'\1data-testid="demo-badge-v2"  // 变异: 角标的 testid 改了(上层断言找不到角标)',
            ["tests/demoBadgeGuard.test.tsx"],
        ),
        (
            # ⭐⭐ 守卫**自己**: 演示页清单少了一项 ⇒ 清单变短 ⇒ 少掉的页面**不再**被扫。
            #   ⭐ 硬事实: 这条用例断言的是测试文件**内部**的字面量数组
            #     ⇒ 产品侧零杠杆 ⇒ 只能打**判据自己**(8-W/8-X/8-Y 同款)。
            #   专属打红: demoBadgeGuard.test.tsx 的「演示页清单本身没有变成空列表」。
            r"[8-AC] 演示页清单少了一个(手滑删行 ⇒ 守卫清单变短)",
            BACKEND_ROOT.parent / "frontend" / "tests" / "demoBadgeGuard.test.tsx",
            r"^([ \t]+)'components/DocumentManager\.tsx',[ \t]*//.*$",
            r"\1// 变异: 演示页清单少了一个(手滑删行)",
            ["tests/demoBadgeGuard.test.tsx"],
        ),
        # ============================================================
        # 2026-11-02 批次 8-AD: 覆盖矩阵**存量治理**(第二批)
        # ============================================================
        # ⭐ 本批的主题仍是**覆盖**: 把「这些性质有人证明过」变成**账**。
        #   ⭐⭐ 本批的**核心手法 = 复用既有变异**:
        #     实测发现 20 个未受管的守卫文件**已经**挂着 93 条既有变异,
        #     而它们**一条都没被认领** ⇒ 它们实际打红的那条用例**无人认领**
        #     (静默缺口)。本批把它们接进矩阵 ⇒ 38 条既有变异**零新增注册**
        #     就变成了「有人证明过」。
        #   ⇒ 新增注册只发生在**既有没有任何变异能打红的用例**上。
        # ⭐⭐⭐ **1:1 在结构上可能不成立**: 若两条既有变异**只**打红同一条用例,
        #     它们就争抢同一个「认领名额」 ⇒ 该文件**进不了矩阵**。
        #     实测: dagCanvasIntegrity / permissionVisibility / promiseHonesty
        #     三处 ⇒ 本批**排除**它们并如实记账(不是漏做, 是有据的排除)。
        # ⭐ 锚点约定: 目标是 CRLF 文件时一律用 **(?=\r?$)**(不消费 \r)
        #   ⇒ 变异期间该行仍以 CRLF 收尾 ⇒ 不制造孤立 LF(混合行尾)。
        (
            # ⭐ 空态 CTA 撤掉「交办任务」这几个字 ⇒ 有权限的用户看不到下一步该做什么。
            #   专属打红: entryOutcome.test.tsx 的「有 task:create 时, 空态**必须**提到那个按钮」。
            #   (与另一条「没有 task:create 时, 空态文案不许提到那个按钮」是**互补的两个口径**, 不互相顶替。)
            r"[8-AD] 空态不再点名「交办任务」入口(有权限的人也看不到下一步)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"^([ \t]+)点右上角「交办任务」派第一个活给他 —— 派单是员工系统里最高频的动作。$",
            r"\1{/* 变异: 空态不再点名「交办任务」入口(有权限的人也看不到下一步该做什么) */}",
            ["tests/entryOutcome.test.tsx"],
        ),
        (
            # ⭐⭐⭐ 表单校验失败时**不早退** ⇒ 也会弹「交办失败」的 toast。
            #   背景: antd 已经在字段上标红了, 再弹一个 toast 就是双重报错,
            #     而且会把「你没填完」说成「系统出错了」。
            #   专属打红: entryOutcome.test.tsx 的「表单没填完不许弹错误提示」。
            #   ⚠️ 这条当初**首轮 GREEN** ⇒ 探针查出是**用例自身的假阴性漏洞**
            #     (断言跑在 toast 挂载之前) ⇒ 已加固用例 ⇒ 复验 5 轮全 RED(AGENTS.md §195)。
            r"[8-AD] 表单校验失败也弹「交办失败」(把没填完说成系统错了)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"^([ \t]+)if \(e\?\.errorFields\) return //[^\r\n]*$",
            r'\1// 变异: 表单校验失败也弹「交办失败」(把"你没填完"说成"系统出错了")',
            ["tests/entryOutcome.test.tsx"],
        ),
        (
            # loadFromServer 把 store 的 searchQuery 取成 query 再交给 getConversations(limit, offset, q), 而这条用例断言的正是第三个实参。变异让空搜索时也带上一个非空 q('__never__') ⇒ 请求不再是『不带 q』⇒ 第一次断言 expect(calls.at(-1)![2]).toBe('') 失败 ⇒ 打红。专属性: 搜索词非空时 query 原样不变 ⇒ 本文件其余 10 条用例(带词请求/防抖/翻页/竞态/草稿存活/界面四条)仍绿。锚点与 8-K 已有的 getConversations 那行不同行 ⇒ 不重叠。
            r"[8-AD] 空搜索时请求仍带 q(后端拿它当过滤条件 ⇒ 没搜也被过滤)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)const query = state\.searchQuery\.trim\(\)(?=\r?$)",
            r"\1const query = state.searchQuery.trim() || '__never__'  // 变异: 空搜索也带上 q",
            ["tests/conversationSearch.test.tsx"],
        ),
        (
            # 翻页入口 loadMore 在置 loadingMore 时顺手把 store 的 searchQuery 清了 ⇒ 随后的 loadFromServer(true) 读到空搜索词 ⇒ 翻页请求的第三个实参是 '' 而不是 '报销' ⇒ 用例断言 expect(last[2]).toBe('报销') 失败 ⇒ 打红;同一用例里的 offset 断言(50)仍成立(游标走 serverRowsServed,不受影响)。专属性: 本文件只有这一条用例调 loadMore,其余用例不碰翻页。
            r"[8-AD] 翻页时把当前搜索词丢了(翻页拉回未过滤的行)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)set\(\{ loadingMore: true \}\)(?=\r?$)",
            r"\1set({ loadingMore: true, searchQuery: '' })  // 变异: 翻页时把搜索词丢了",
            ["tests/conversationSearch.test.tsx"],
        ),
        (
            # 草稿还没落库 ⇒ 后端不知道它 ⇒ 只能靠侧栏对本地草稿做客户端过滤。变异把侧栏的过滤词 q 写死成空串 ⇒ if (!q) return conversations 直接返回全部 ⇒ 『不匹配的草稿』不再被滤掉 ⇒ 用例的 not.toContain('不匹配的草稿') 失败 ⇒ 打红(同用例的 toContain('报销匹配的草稿') 仍成立)。专属性: 服务端行本来就不该被前端再过滤(另有一条用例钉它),关掉客户端过滤对它无影响;命中数来自后端 mine_count 也不受影响。锚点避开已被 8-K 占用的过滤谓词那一行 ⇒ 不重叠。
            r"[8-AD] 客户端过滤被撤销(本地草稿不再被过滤)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            r"^([ \t]+)const q = searchQuery\.trim\(\)\.toLowerCase\(\)(?=\r?$)",
            r"\1const q = ''  // 变异: 客户端过滤被撤销(本地草稿不再被过滤)",
            ["tests/conversationSearch.test.tsx"],
        ),
        (
            # 用例断言 store 里的 approvalsTotal 必须是后端给的 137、且不等于已加载行数(1)。这条变异让 loadApprovals 不采用后端返回的 total,改用 store 里前端自己留着的旧数 ⇒ 前端自己那个数进了『总数』槽位 ⇒ expect(s.approvalsTotal).toBe(137) 失败 ⇒ 打红。锚点刻意避开 'approvalsTotal: res.total,'(8-L 已占用,同一处只允许一条变异)。专属性: 通知抽屉那条用例先把 approvalsTotal 直接设成 137 再挂载,抽屉挂载时那次 loadApprovals 仍读到 137 ⇒ 抽屉仍显示 137 ⇒ 不误伤;角标那条直接 setState、不走 loadApprovals ⇒ 不受影响;失败路径不用 res ⇒ 不影响『失败时归零』那条。
            r"[8-AD] 审批总数不采用后端给的值(store 里留着前端自己的旧数)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)const res = await listApprovals\(status\)$",
            r"\1const res = { ...(await listApprovals(status)), total: get().approvalsTotal }  // 变异: total 不采用后端给的值",
            ["tests/countSemantics.test.tsx"],
        ),
        (
            # loadApprovals 的通用失败分支(非 403)原本把 approvalsTotal 清零。变异改成沿用失败前的旧值(get().approvalsTotal)⇒ 用例预置的 137 被保留 ⇒ expect(store.approvalsTotal).toBe(0) 失败 ⇒ 打红。锚点用 10 空格缩进锁定通用失败分支(403 分支是 12 空格、初始态那行是 2 空格)⇒ 恰好命中 1 次。专属性: 只改失败分支 ⇒ 成功路径与本文件其余用例无关。
            r"[8-AD] 加载失败时 total 不归零(留着上一次的旧值)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]{10})approvalsTotal: 0,$",
            r"\1approvalsTotal: get().approvalsTotal,  // 变异: 加载失败时 total 不归零",
            ["tests/countSemantics.test.tsx"],
        ),
        (
            # 用例断言 loadTasks({employee_id}) 之后 tasksScope 必须**恰好**是这次请求带来的 {status: undefined, employee_id: 'hr_assistant'}。变异让 scope 的 status 段被前端兜底成 'pending'(这次请求并没有按 status 过滤)⇒ 归属标记不再与这次请求同源 ⇒ toEqual 失败 ⇒ 打红。锚点用后视断言(下一行必须是 loadingTasks: false)把成功分支与失败分支(下一行是 tasks: [])区分开 ⇒ 恰好命中 1 次。专属性: 员工工作台只校验 scope.employee_id、employee_id 段没动 ⇒ 工作台那两条用例不红;任务台那条只读 tasksTotal ⇒ 不受影响。
            r"[8-AD] scope 的口径不是这次请求带来的(归属标记被前端兜底)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)tasksScope: \{ status: filter\?\.status, employee_id: filter\?\.employee_id \},(?=\n[ \t]+loadingTasks: false,$)",
            r"\1tasksScope: { status: filter?.status ?? 'pending', employee_id: filter?.employee_id },  // 变异: scope 的口径不是这次请求带来的",
            ["tests/countSemantics.test.tsx"],
        ),
        (
            # 用例断言右下角 FAB 角标上的文字是后端给的 137(不是已加载的 1 行)。变异把 MessageDock 传给 CountBadge 的 count 改成『已加载行数』(useWorkforceStore((s) => s.approvals.length))⇒ 角标显示 1 ⇒ badgeText(fab) === '137' 失败 ⇒ 打红。锚点避开已被 8-L 占用的 'const badgeCount = useWorkforceStore(pendingApprovalCount)' 那一行 ⇒ 不重叠。专属性: 通知抽屉有自己的订阅点(pendingTotal)⇒ 抽屉那条不红。注: 替换位置在 JSX 属性表达式里, 行尾没有可容下 // 的位置(会吃掉后面的 }), 故按父规则的 {/* 变异: ... */} 形态改用块注释。
            r"[8-AD] 右下角角标改数已加载行(不是后端总数)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "MessageDock.tsx",
            r"^([ \t]+)<CountBadge count=\{badgeCount \?\? 0\}",
            r"\1<CountBadge count={useWorkforceStore((s) => s.approvals.length) /* 变异: 角标改回数已加载行 */}",
            ["tests/countSemantics.test.tsx"],
        ),
        (
            # 通知抽屉「待我审批」的计数来自 pendingApprovalCount(= 后端给的 total)。变异改成读 store 里已加载的 approvals.length ⇒ 抽屉显示 1 而不是 137 ⇒ getByText('137') 找不到 ⇒ 打红。专属性: MessageDock 用的是另一个订阅点 ⇒ 角标那条不红;store 的写路径没动 ⇒ store 那三条不红。
            r"[8-AD] 通知抽屉的待批计数改数已加载行(不是后端总数)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "NotificationDrawer.tsx",
            r"^([ \t]+)const pendingTotal = useWorkforceStore\(pendingApprovalCount\)$",
            r"\1const pendingTotal = useWorkforceStore((s) => s.approvals.length)  // 变异: 抽屉计数改数已加载行",
            ["tests/countSemantics.test.tsx"],
        ),
        (
            # 用例断言任务页签正文那句『共 137 个任务，其中 9 个进行中』里的 N 必须是后端总数。变异把正文里的 N 改成『已加载行数』(myTasks.length)⇒ 显示『共 1 个任务，其中 9 个进行中。』⇒ getByText(/共 137 个任务，其中 9 个进行中/) 失败 ⇒ 打红。专属性: 同文件那条『进行中数不许由前端在已加载行里数』只断言 M(=9)与页签 137、不看正文里的 N ⇒ 它仍绿;页签标签读 myTaskTotal(没动)⇒ 仍是 137。注: 替换位置在 JSX 表达式容器里且行尾带 }, // 会吃掉它, 故按父规则的 {/* 变异: ... */} 形态改用块注释。
            r"[8-AD] 「共 N 个任务」的 N 改数已加载行(不是后端总数)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"^([ \t]+)`共 \$\{myTaskTotal\} 个任务，其中 \$\{myActiveTotal \?\? 0\} 个进行中。`\}$",
            r"\1`共 ${myTasks.length} 个任务，其中 ${myActiveTotal ?? 0} 个进行中。` /* 变异: 共 N 个任务改数已加载行 */}",
            ["tests/countSemantics.test.tsx"],
        ),
        (
            # 夹具里 50 行全是 PENDING、后端说 active_total=9 ⇒ 前端在已加载行里数会得到 50。变异让 store 的 tasksActiveTotal 取 max(后端值, 已加载行数)⇒ 已加载行数更大时用前端自己数出来的数顶替 ⇒ 正文显示『其中 50 个进行中』⇒ getByText(/其中 9 个进行中/) 找不到 ⇒ 打红。max 的写法是刻意的: 同文件那条『scope 匹配时显示后端总数与后端给的进行中数』只有 1 行 ⇒ max(9,1)=9 ⇒ 不误伤它;任务台徽标读 tasksTotal(没动)⇒ 不受影响。
            r"[8-AD] 进行中数在前端按已加载行数顶替后端值",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "workforce.ts",
            r"^([ \t]+)tasksActiveTotal: res\.active_total,$",
            r"\1tasksActiveTotal: Math.max(res.active_total, res.tasks.length),  // 变异: 已加载行数更大时顶替后端的进行中数",
            ["tests/countSemantics.test.tsx"],
        ),
        (
            # 改产品源码 Sidebar.tsx:163 的『已加载页里的挂起会话』来源(本地过滤恒为空)⇒ 后端没给 pending_count 时旧口径 pendingConversations.length=0 且没有本地挂起目标 ⇒ 横幅整个不渲染 ⇒ 该用例第一句 expect(el).not.toBeNull() 失败。不打红同文件其他用例: 其余夹具要么后端给了 pending_count/摘要(走 serverPendingCount/serverPendingConversations), 要么根本不渲染 Sidebar(补行后的『已加载 X/Y』用例只断言分页提示)。
            r"[8-AD] 前端不再数已加载的那一页挂起(后端没给 pending_count 时旧口径没了)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            r"^([ \t]+)\(\) => conversations\.filter\(\(c\) => c\.pending_interrupt\),",
            r"\1() => [] as Conversation[],  // 变异: 前端不再数已加载的那一页 => 旧口径没了",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # 改产品源码 Sidebar.tsx:159-160 读后端挂起真值的两行: 后端给的 0 条被当成 1 条(计数侧), 后端没给摘要时拿列表第一行当挂起目标(目标侧)⇒ pendingFirst 有值且 pendingTotal=1 ⇒ 什么都没有挂起时横幅照样渲染 ⇒ expect(el).toBeNull() 失败。必须同时改计数侧与目标侧, 因为该夹具既无本地挂起行也无后端摘要, 单改任一侧都打不红。兜底取 s.conversations(store 里的同一数组引用)而不是新建数组, 避免 zustand selector 每次返回新引用引发重渲染循环。pattern 跨两行但 replacement 写成一行(两个 const 合并成一个逗号声明), 这样替换串里不含真实 CRLF, 父代理可直接用 Python 原始字符串落库(原始串里 \r?\n 只被正则消费, 行尾 CRLF 结构不变, 不制造孤立 LF)。其余用例后端都给了 pending_count/摘要 ⇒ 不受影响。
            r"[8-AD] 没有挂起时也凭空挂一条横幅(后端说 0 条 + 拿列表第一行当挂起目标)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "Sidebar.tsx",
            r"^([ \t]+)const serverPendingCount = useConversationStore\(\(s\) => s\.pendingCount\)(?=\r?$)\r?\n[ \t]+const serverPendingConversations = useConversationStore\(\(s\) => s\.pendingConversations\)(?=\r?$)",
            r"\1const serverPendingCount = useConversationStore((s) => s.pendingCount || 1), serverPendingConversations = useConversationStore((s) => s.pendingConversations ?? s.conversations)  // 变异: 后端说 0 条也当 1 条 + 没有挂起时拿列表第一行当挂起目标",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # 改产品源码 conversation.ts:557 的 setActive: 命中『这行已在列表里』时也把它再补一遍 ⇒ conversations.length 由 3 变 4 ⇒ 该用例 expect(conversations.length).toBe(before) 失败。不打红同文件其他用例: 其余用例切的都是列表外的 pending_beyond_page1(known=false ⇒ 走补行分支, 行为不变), 且 setActive 之前只有本用例调用过已存在的会话 id。
            r"[8-AD] 已在列表里的会话被重复补一行",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)if \(known\) return \{ activeConversationId: id \}(?=\r?$)",
            r"\1if (known) return { activeConversationId: id, conversations: [...state.conversations, ...state.conversations.filter((c) => c.id === id)] }  // 变异: 已在列表里的会话被重复补了一行",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # 改产品源码 conversation.ts:578 的 setActive 返回值: 补行时把 serverRowsServed 也 +1 ⇒ 补行后游标从 50 变 51 ⇒ 该用例 expect(serverRowsServed).toBe(50) 失败(带消息『补进去的那行不是列表接口给的 ⇒ 游标不能跟着涨』)。⚠ 连带影响(如实登记): 同文件『补行之后翻页不能跳过任何一条』也会红, 因为它的翻页 offset 取的就是同一个 serverRowsServed(断言 toHaveBeenLastCalledWith(50, 50, ''))—— 两者是同一条性质(游标涨 ⇒ 翻页跳过), 8-I 已有的『翻页 offset 又用数组长度』那条负责 offset 那一面; 本条专打『补行时游标被改』这一面。
            r"[8-AD] 补行时服务器行数游标也跟着涨",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)activeConversationId: id,(?=\r?$)",
            r"\1activeConversationId: id, serverRowsServed: (state.serverRowsServed ?? 0) + 1,  // 变异: 补行时游标也跟着涨",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # 改产品源码 conversation.ts:729 的落库处: 后端没给 pending_count 时不再存 undefined, 而是拿已加载页自己数一个(该夹具 0 条挂起 ⇒ 存 0)⇒ 该用例 expect(s.pendingCount).toBeUndefined() 失败(pendingConversations 仍是 undefined ⇒ 失败在第一条断言上, 正好打在本条性质上)。不打红同文件其他用例: 别的夹具要么后端给了 pending_count(直接透传), 要么页里有 1 条挂起(此时自编出 1 ⇒ 横幅仍显示 1 ⇒ 『后端没给 pending_count 时退回旧口径』那条仍绿), 要么走的是空列表分支。锚点用 10 空格缩进以与 append 分支的 12 空格 pendingCount, 区分开。
            r"[8-AD] 后端没给 pending_count 时自己编一个数(不存 undefined)",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]{10})pendingCount,(?=\r?$)",
            r"\1pendingCount: pendingCount ?? incoming.filter((c) => c.pending_interrupt).length,  // 变异: 后端没给 pending_count 时自己编一个数",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # 改产品源码 conversation.ts:749 的空列表分支: 不再把 pendingCount 清成 undefined, 而是原样存下后端这次给的 4 ⇒ 该用例 expect(s.pendingCount).toBeUndefined() 失败 ⇒ 横幅会留着一条『有 4 个对话在等你补充信息』而列表是空的。不打红同文件其他用例: 只有空列表夹具会走这个 else 分支(其余用例的列表非空 ⇒ 走 incoming.length 分支), 且空列表分支里 pendingConversations 仍被清成 undefined ⇒ 失败点精确落在 pendingCount 这一条性质上。
            r"[8-AD] 空列表时不再清掉 pendingCount",
            BACKEND_ROOT.parent / "frontend" / "src" / "stores" / "conversation.ts",
            r"^([ \t]+)pendingCount: undefined,(?=\r?$)",
            r"\1pendingCount,  // 变异: 空列表时不再清掉挂起数",
            ["tests/pendingBanner.test.tsx"],
        ),
        (
            # 审批中心「发起人」列的 render 靠 `if (!name) return raw || '—'` 在后端解析不出人名时回落到裸 user_id。把这条回落分支改成返回空串 ⇒ 那一格变空白 ⇒ 用例的 `getByText(RAW_USER_ID)` 找不到 ⇒ 变红(变的是「回落成原始值」这条性质本身)。同文件「发起人显示人名」用例走的是 name 非空的分支, 照旧绿。锚点在第 290 行, 与已有 [8-N]「审批发起人不再用人名」(锚在上一行的 const name = a?.requested_by_name)不重叠。
            r"[8-AD] 审批发起人解析不出来时不再回落原始 id(界面显示空白)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)if \(!name\) return raw \|\| '—'(?=\r?$)",
            r"\1if (!name) return '' // 变异: 后端没解析出人名时不再回落原始 id(显示空白)",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # 动作账本「审批人」列靠 `row?.approved_by_name` 取后端解析出的人名。改成 `row?.approved_by` ⇒ name 变成裸 approved_by 且 `name === v` 成立 ⇒ 该列直接把裸 id 渲染出来 ⇒ 界面出现 RAW_ACTION_ID, 'lisi' 也不再出现 ⇒ 该用例变红。锚点在第 493 行, 与已有 [8-N] 发起人锚点(第 289 行)不是同一处; 审批中心其它列走的是 requested_by/decided_by, 不受影响。
            r"[8-AD] 动作账本的审批人列不再用后端解析出的人名(裸 id 摊给读者)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)const name = row\?\.approved_by_name(?=\r?$)",
            r"\1const name = row?.approved_by // 变异: 审批人列不再用后端解析出的人名",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # 员工工作台**任务页签**里那张动作账本的「结果」列靠 ACTION_LABELS 翻中文。改成 `{s}` ⇒ 结果列原样显示 EXECUTED ⇒ 该用例的 `not.toContain('EXECUTED')` 变红。锚点用**写死的 24 格缩进**定位任务页签那一张表(28 格那一张是跨任务流水, 已被已有 [8-N] 占)⇒ 两处不会混淆; 同文件「跨任务的动作流水页签」用例点的是第三个页签、照旧绿。替换位置在 JSX 里 ⇒ 注释用 `{/* ... */}` 形式。
            r"[8-AD] 员工工作台任务页签的动作结果列不再翻中文(英文枚举原样漏到界面)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"^([ ]{24})\{ACTION_LABELS\[s\] \?\? s\}(?=\r?$)",
            r"\1{s}{/* 变异: 员工工作台任务页签的动作结果列不再翻中文 */}",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # 任务台「状态流转」时间线的 from_status 靠 STATUS_LABELS 翻中文。改成裸 `{ev.from_status}` ⇒ 时间线摊出 EXECUTING ⇒ 该用例的 `not.toContain(RAW_FROM_STATUS)` 与 `toContain('执行中')` 两条断言同时变红(to_status 仍查表 ⇒ 「验收中」还在, 所以红的是「裸枚举」这条性质本身)。锚点在第 542 行, 与已有 [8-O] 任务台 actor 锚点(第 549 行)不重叠; 同文件其它用例渲染 WorkforceView 时 selectedEvents 为空 ⇒ 时间线无条目 ⇒ 照旧绿。
            r"[8-AD] 任务台的状态流转不再查状态标签表(裸英文状态摊给读者)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "WorkforceView.tsx",
            r"^([ \t]+)\{STATUS_LABELS\[ev\.from_status as TaskStatus\] \?\? ev\.from_status\} →\{' '\}(?=\r?$)",
            r"\1{ev.from_status} →{' '}{/* 变异: 任务台的状态流转不再查状态标签表 */}",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # 员工工作台「状态流转」时间线只渲染 to_status, 靠 STATUS_LABELS 翻中文。改成裸 `{ev.to_status as TaskStatus}` ⇒ 摊出 VERIFYING ⇒ 该用例的 `not.toContain(RAW_TO_STATUS)` 变红, 且等待「验收中」的 waitFor 也落空 ⇒ 变红。与任务台那条是**同族缺陷的两个渲染点**, 但锚点分处两个文件(本条在 EmployeeWorkspace.tsx:503, 任务台那条在 WorkforceView.tsx:542)⇒ 不重叠。同文件「时间线显示人名」用例只断言 actor、不看状态标签 ⇒ 照旧绿。替换位置在 JSX 里 ⇒ 注释用 `{/* ... */}` 形式。
            r"[8-AD] 员工工作台的状态流转不再查状态标签表(裸英文状态摊给读者)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "EmployeeWorkspace.tsx",
            r"^([ \t]+)\{STATUS_LABELS\[ev\.to_status as TaskStatus\] \?\? ev\.to_status\}(?=\r?$)",
            r"\1{ev.to_status as TaskStatus}{/* 变异: 员工工作台的状态流转不再查状态标签表 */}",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # buildGraphStatsTitle 在 total 为 null/undefined 时走「节点总数未知」那条分支。把守卫收窄成 `total === undefined` ⇒ total_node_count=null(算不出来)时不再走未知分支, 直接落到最后的「全量 ${total}」⇒ 文案变成「全量 null 个节点 · 512 条关系」⇒ 「未知」消失且「全量」出现 ⇒ 该用例两条断言都变红。另两条 G-19 用例(truncated=true、total=200)都不落在这条分支上 ⇒ 照旧绿。锚点在第 48 行, 与已有 [8-N]「用加载数冒充全量」(锚在第 43 行 const total)不重叠。
            r"[8-AD] 图谱总数算不出来时不走「未知」分支(直接编一个「全量」)",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "graphStatsTitle.ts",
            r"^([ \t]+)if \(total === null \|\| total === undefined\) \{(?=\r?$)",
            r"\1if (total === undefined) { // 变异: 总数算不出来时不走「未知」分支, 直接编一个「全量」",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # buildGraphStatsTitle 最后一个分支把 total(total_node_count, 真实总数)写进「全量 N 个节点」。改成 loaded(截断后的加载数)⇒ total=200 / node_count=195 时文案变成「全量 195 个节点 · 42 条关系」⇒ 该用例的 `toContain('200')` 与 `not.toContain('195')` 两条断言同时变红。truncated=true 与 total=null 两条分支都在它之前 return ⇒ 另两条 G-19 用例照旧绿。锚点在第 51 行, 与已有 [8-N]「用加载数冒充全量」(锚在第 43 行)不重叠。
            r"[8-AD] 图谱 title 用截断后的加载数冒充真实总数",
            BACKEND_ROOT.parent / "frontend" / "src" / "components" / "graphStatsTitle.ts",
            r"^([ \t]+)return `全量 \$\{total\} 个节点 · \$\{edges\} 条关系`(?=\r?$)",
            r"\1return `全量 ${loaded} 个节点 · ${edges} 条关系` // 变异: title 用截断后的加载数冒充真实总数",
            ["tests/displayNames.test.tsx"],
        ),
        (
            # 改判定层: 把「这条变异根本没有实测记录」的声明也当成「已背书」⇒ 未背书的用例在清单上看着有背书、实际上没人证明 ⇒ 盲区重新被藏起来。锚点唯一(全文只有一处 return UNMEASURED)。本条会让新守卫的「未背书必须显式登记」与「真矩阵健康」两条变红。
            r"[8-AE] 判定层把未背书的声明也当成已背书(盲区重新被藏起来)",
            BACKEND_ROOT / "scripts" / "dev" / "frontend_case_measurement.py",
            r"^([ \t]+)return UNMEASURED$",
            r"\1return BACKED  # 变异: 未背书的声明也当成已背书",
            ["tests/test_frontend_measurement_backing_guard.py"],
        ),
        (
            # 改判定层: 把「实测证据已对本文件过期(用例改名/迁移)」当成「声明与实测冲突」⇒ 守卫会对**三条诚实的声明**报红 ⇒ 守卫一旦对诚实的东西报错, 就会被调低权重, 最后谁都不看它。锚点唯一(全文只有一处 return STALE)。本条会让新守卫的「改名不判谎报」与「真矩阵健康」两条变红。
            r"[8-AE] 判定层把过期证据当成谎报(改名即报红)",
            BACKEND_ROOT / "scripts" / "dev" / "frontend_case_measurement.py",
            r"^([ \t]+)return STALE$",
            r"\1return CONTRADICTED  # 变异: 过期证据被当成谎报",
            ["tests/test_frontend_measurement_backing_guard.py"],
        ),
        (
            # 改判定层: 占位符检查恒为假 ⇒ 「显式登记必须有真理由」这条规则形同虚设 ⇒ 清单里可以写「待补」三个字就把一条盲区糊过去。锚点唯一。本条会让新守卫的「占位符理由必须被报出来」变红。
            r"[8-AE] 占位符理由被当成真理由",
            BACKEND_ROOT / "scripts" / "dev" / "frontend_case_measurement.py",
            r"^([ \t]+)return \(not r\) or r\.lower\(\) in _PLACEHOLDER_REASONS$",
            r"\1return False  # 变异: 占位符理由被当成真理由",
            ["tests/test_frontend_measurement_backing_guard.py"],
        ),
        (
            # 改**实测制品**: 把 8E 里一条「打红记录」的用例名换成同文件的另一个真实用例名
            # ⇒ 那条声明就变成「实测打红的是**别的**用例」⇒ **R6'-a(谎报)硬红**
            # ⇒ 本条专门守住「谎报」这一档在**真数据**上有人管:
            #   本批把 360 条全部实测背书之后, 「谎报」在真数据上**无从触发** ⇒ 只能靠它来验。
            # ⭐⭐ 被改的用例名必须是「该标签**自己声称**的那条」——
            #   改同文件里**另一条标签**的用例名 ⇒ 那条声明根本不吃这份证据 ⇒ 守卫不红是**正确**行为
            #   ⇒ 「改证据」之前先问: 这条声明吃的证据**确实来自这份证据**吗? 它声称的用例名是它吗?
            # ⚠️ 替换串用**单引号**包裹: _mutate 是**字面**写入(只把 \1 换成缩进)
            # ⇒ 若写成 \"tests/... 就会把反斜杠也写进 JSON ⇒ JSON 坏掉
            # ⇒ 那是「文件被改坏」的假红, 不是「守卫抓到了变异」。
            # ⚠️ 只改字符串内容 ⇒ JSON 仍然合法 ⇒ 守卫是**断言失败**。
            r"[8-AE] 实测制品里一条打红记录被改成别的用例(谎报这一档没人守)",
            BACKEND_ROOT.parent / "deliverables" / "engineering-assurance" / "8E-frontend-mutation-measurements.json",
            r'^( +)"tests/countSemantics\.test\.tsx > ⭐ scope 匹配时显示后端总数与后端给的进行中数"$',
            r'\1"tests/countSemantics.test.tsx > ⭐ listApprovals 的 total 必须落到 store"',
            ["tests/test_frontend_measurement_backing_guard.py"],
        ),
        # ── 批次 8-AF: 后端覆盖矩阵的「覆盖范围 + 待补测账目」 ──────────────────
        (
            # 改**清单**: 把一个受管文件的键改名 ⇒ 该文件从「受管集合」里消失
            # ⇒ 而它**仍被注册表挂载** ⇒ R8「受管范围不许有缺口」必须报出来。
            # ⚠️ 只改键名 ⇒ JSON 仍然合法 ⇒ 守卫是**断言失败**(不是文件读不动)。
            r"[8-AF] 矩阵里少收一个受管文件(覆盖缺口被静默)",
            BACKEND_ROOT / "tests" / "data" / "backend_case_coverage.json",
            r'^  "tests/actions/test_bypass_guard\.py": \{$',
            '  "tests/actions/test_bypass_guard__GONE.py": {',
            ["tests/test_backend_matrix_scope_guard.py"],
        ),
        (
            # 改**口径**: 认不出后端用例文件(.py) ⇒ 「注册表挂了哪些后端守卫文件」变成空集
            # ⇒ R8 的缺口检查永远看不见缺口, R8' 的两个独立来源对不上 ⇒ 两条都红。
            r"[8-AF] 「挂了哪些后端文件」的口径被架空(缺口永远看不见)",
            BACKEND_ROOT / "scripts" / "dev" / "backend_matrix_expand.py",
            r'^(\s*)if s\.endswith\("\.py"\):$',
            r'\1if s.endswith(".pyz"):  # 变异: 认不出后端用例文件',
            ["tests/test_backend_matrix_scope_guard.py"],
        ),
        (
            # 改**判据**: 占位符判定恒为假 ⇒ 「显式登记必须有真理由」形同虚设
            # ⇒ 清单里写「待补」三个字就能把一条盲区糊过去。
            r"[8-AF] 占位符判定被架空(「待补」又被当成真理由)",
            BACKEND_ROOT / "scripts" / "dev" / "backend_matrix_expand.py",
            r"^(\s*)return \(not r\) or r\.lower\(\) in _PLACEHOLDER_REASONS$",
            r"\1return False  # 变异: 占位符一律不算占位符",
            ["tests/test_backend_matrix_scope_guard.py"],
        ),
        (
            # 改**派生**: 待补测条目的豁免 kind 被写成 impossible
            # ⇒ 「豁免清单」与「待补测清单」两份账目对不上 ⇒ R12 硬红。
            r"[8-AF] 豁免与待补测清单对不上(两份账目各说各话)",
            BACKEND_ROOT / "scripts" / "dev" / "backend_matrix_expand.py",
            r'^(\s*)exempt_out\.append\(\{"file": rel, "case": case, "kind": KIND_PENDING, "reason": reason\}\)$',
            r'\1exempt_out.append({"file": rel, "case": case, "kind": KIND_IMPOSSIBLE, "reason": reason})  # 变异: 豁免与清单对不上',
            ["tests/test_backend_matrix_scope_guard.py"],
        ),
        (
            # 改**装载层**: 缺一份实测快照时被静默跳过 ⇒ `load_evidence` 不再 fail-closed
            # ⇒ 证据读不到也照放行 ⇒ 「声明是否为真」无从核对 ⇒ 守卫给的是**假绿**。
            r"[8-AF] 缺一份实测快照不再 fail-closed(证据读不到也照放行)",
            BACKEND_ROOT / "scripts" / "dev" / "backend_case_evidence.py",
            r'^(\s*)raise FileNotFoundError\(f"实测快照读不到.*\)$',
            r'\1return {"mapping": {}, "_merged_from": [str(p) for p in use]}  # 变异: 缺快照不再 fail-closed',
            ["tests/test_backend_matrix_scope_guard.py"],
        ),
        (
            # 改**合并口径**: 同一标签取**并集**而不是「最后一轮」
            # ⇒ 旧名与新名混在一起 ⇒ 刚测过的声明会被误判成「过期」。
            r"[8-AF] 合并视图取并集而不是最后一轮(旧名与新名混在一起)",
            BACKEND_ROOT / "scripts" / "dev" / "backend_case_evidence.py",
            r'^(\s*)"cases": list\(v\.get\("cases"\) or \[\]\),$',
            r'\1"cases": sorted(set(out.get(label, {}).get("cases", [])) | set(v.get("cases") or [])),  # 变异: 改成并集',
            ["tests/test_backend_matrix_scope_guard.py"],
        ),
        # ── 8-AT 待补测第九批: trace 窗口 / 用户名解析 4 条一对一变异 ──
        (
            "trace 窗口 clamp 的 min 被改成 max（请求天数被放大成保留期）",
            # 冲着 TestTraceWindowHonesty::test_window_never_exceeds_request
            #   (effective_trace_window_days(3) <= 3)。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"^    return max\(1, min\(requested, int\(settings\.TRACE_RETENTION_DAYS\)\)\)$",
            r"    return max(1, max(requested, int(settings.TRACE_RETENTION_DAYS)))  # 变异: min 改 max",
            ["tests/test_count_semantics.py"],
        ),
        (
            "trace 窗口的保留期开关分支摘除（关闭保留期仍硬砍窗口）",
            # 冲着 TestTraceWindowHonesty::test_window_equals_request_when_retention_disabled
            #   (TRACE_RETENTION_ENABLED=False ⇒ 窗口 == 请求值)。
            BACKEND_ROOT / "app" / "observability" / "tracer.py",
            r"^    if not settings\.TRACE_RETENTION_ENABLED:$",
            r"    if False and not settings.TRACE_RETENTION_ENABLED:  # 变异: 开关分支摘除",
            ["tests/test_count_semantics.py"],
        ),
        (
            "用户名解析只认 username 口径（user_id 引用解析不出来）",
            # 冲着 TestUserDisplayNameResolution::test_n1_resolves_by_user_id。
            # ⚠️ 替换后占位符组数不变(仍是 ph OR ph) ⇒ (*batch, *batch) 参数
            #    个数不变 ⇒ 纯语义变异, 不带绑定崩溃。
            BACKEND_ROOT / "app" / "auth" / "user_repo.py",
            r'^                f"WHERE id IN \(\{ph\}\) OR username IN \(\{ph\}\)",$',
            r'                f"WHERE username IN ({ph}) OR username IN ({ph})",  # 变异: id 口径摘除',
            ["tests/tasks/test_display_names.py"],
        ),
        (
            "用户名解析的空输入给占位符（认不出的引用也进映射）",
            # 冲着 TestUserDisplayNameResolution::test_n2_empty_input_returns_empty_map
            #   ([] 与 ["",""] 都必须回 {})。docstring 明令"不是占位符" ⇒
            #   变异 = 有人好心地填占位符(该文件警告过的真实回归类)。
            # ⚠️ §206: 替换串含换行 ⇒ 必须用**非 raw** 字符串(raw 的 \n 是
            #   字面反斜杠+n, 会把替换写成一行注释吞掉下一行)。
            BACKEND_ROOT / "app" / "auth" / "user_repo.py",
            r"^    if not wanted:\n        return \{\}$",
            "    if not wanted:\n        return {'': '未知用户'}  # 变异: 空输入也给占位符",
            ["tests/tasks/test_display_names.py"],
        ),
        # ============================================================
        # 2026-11-19 批次 B0 (后端批: 巡检可观测 / 跨任务幂等 / 投机交付占位)
        #   ⚠️ 名字里都带 "super_agent" ⇒ `python -m scripts.dev.
        #   verify_e2e_catches_regressions --only=super_agent` 能单独选中本组。
        # ============================================================
        (
            "[B0-1] super_agent 巡检心跳: 开关全关也落心跳(零写入纪律失效)",
            BACKEND_ROOT / "app" / "tasks" / "patrol.py",
            r"^(\s+)if not any_switch_enabled\(\):",
            r"\1if False and not any_switch_enabled():  # 变异: 开关全关也落心跳",
            ["tests/tasks/test_superagent_patrol_observability_guard.py"],
        ),
        (
            "[B0-1] super_agent 巡检快照: 上次巡检时间恒为 None",
            BACKEND_ROOT / "app" / "tasks" / "patrol.py",
            r'^(\s+)"last_patrol_at": heartbeat\.get\("at"\) or None,$',
            r'\1"last_patrol_at": None,  # 变异: 读不到上次巡检时间',
            ["tests/tasks/test_superagent_patrol_observability_guard.py"],
        ),
        (
            "[B0-1] super_agent 巡检产出: 一律报没产出",
            BACKEND_ROOT / "app" / "tasks" / "runner.py",
            r"^(\s+)produced = _produced_count\(result\) > 0$",
            r"\1produced = False  # 变异: 一律报没产出",
            ["tests/tasks/test_superagent_patrol_observability_guard.py"],
        ),
        (
            "[B0-1] super_agent 巡检是否在跑: 只看协程不看调度器开关",
            BACKEND_ROOT / "app" / "tasks" / "patrol.py",
            r"^(\s+)running = scheduler_enabled and alive$",
            r"\1running = alive  # 变异: 只看协程, 不看调度器开关",
            ["tests/tasks/test_superagent_patrol_observability_guard.py"],
        ),
        (
            "[B0-1] super_agent 巡检前置: 前置未满足也不报阻塞原因",
            BACKEND_ROOT / "app" / "tasks" / "patrol.py",
            r"^(\s+)if switches_on and not running:$",
            r"\1if False and switches_on and not running:  # 变异: 前置未满足也不报",
            ["tests/tasks/test_superagent_patrol_observability_guard.py"],
        ),
        (
            "[B0-2] super_agent 跨任务幂等: 开关关闭也换幂等命名空间",
            BACKEND_ROOT / "app" / "actions" / "bus.py",
            r'^(\s+)if not settings_store\.is_switch_enabled\("super_agent\.watchdog"\):$',
            r"\1if False and not settings_store.is_switch_enabled("
            r'"super_agent.watchdog"):  # 变异: 开关关闭也换命名空间',
            ["tests/tasks/test_watchdog_retry_idempotency_guard.py"],
        ),
        (
            "[B0-2] super_agent 跨任务幂等: 不认血缘(重试子任务重复执行)",
            BACKEND_ROOT / "app" / "actions" / "bus.py",
            r"^(\s+)root = repo\.lineage_root_task_id\(task_id\)$",
            r"\1root = None  # 变异: 不认血缘, 子任务重复执行",
            ["tests/tasks/test_watchdog_retry_idempotency_guard.py"],
        ),
        (
            "[B0-2] super_agent 跨任务幂等: READ 也跨血缘去重",
            BACKEND_ROOT / "app" / "actions" / "bus.py",
            r'^(\s+)if level == "READ" or not task_id:$',
            r"\1if not task_id:  # 变异: READ 也跨血缘去重",
            ["tests/tasks/test_watchdog_retry_idempotency_guard.py"],
        ),
        (
            "[B0-2] super_agent 跨任务幂等: 血缘只认直接父任务",
            BACKEND_ROOT / "app" / "tasks" / "repo.py",
            r"^(\s+)current = parent$",
            r"\1return parent  # 变异: 只认直接父任务, 不沿链上溯",
            ["tests/tasks/test_watchdog_retry_idempotency_guard.py"],
        ),
        (
            "[B0-2] super_agent 跨任务幂等: 无血缘任务的命名空间被改掉",
            BACKEND_ROOT / "app" / "actions" / "bus.py",
            r"^(\s+)return root or task_id$",
            r'\1return root or ""  # 变异: 无血缘任务也换命名空间',
            ["tests/tasks/test_watchdog_retry_idempotency_guard.py"],
        ),
        (
            "[B0-3] super_agent 投机观测: 未知命中率说成 0%",
            BACKEND_ROOT / "app" / "api" / "autonomy.py",
            r'^(\s+)"judge_hit_rate": \(hit / judged\) if judged else None,$',
            r'\1"judge_hit_rate": (hit / judged) if judged else 0.0,  # 变异: 未知说成 0%',
            ["tests/tasks/test_speculative_delivery_observability_guard.py"],
        ),
        (
            "[B0-3] super_agent 投机观测: 判据未命中不计数",
            BACKEND_ROOT / "app" / "agents" / "speculative.py",
            r'^(\s+)_bump_counter\("judge_miss"\)$',
            r"\1pass  # 变异: 不记未命中",
            ["tests/tasks/test_speculative_delivery_observability_guard.py"],
        ),
        (
            "[B0-3] super_agent 投机观测: 建了多少恒 0",
            BACKEND_ROOT / "app" / "api" / "autonomy.py",
            r'^(\s+)"created_total": repo\.count_tasks\(source="speculative"\),$',
            r'\1"created_total": 0,  # 变异: 建了多少恒 0',
            ["tests/tasks/test_speculative_delivery_observability_guard.py"],
        ),
        (
            "[B0-3] super_agent 投机观测: 交付占位把未知说成 0",
            BACKEND_ROOT / "app" / "api" / "autonomy.py",
            r'^(\s+)"referenced_count": None,$',
            r'\1"referenced_count": 0,  # 变异: 未知说成 0',
            ["tests/tasks/test_speculative_delivery_observability_guard.py"],
        ),
        (
            "[B0-3] super_agent 投机观测: 开关关闭也往下走(判据被调用)",
            BACKEND_ROOT / "app" / "agents" / "speculative.py",
            '    if not settings_store\\.is_switch_enabled\\("super_agent\\.speculative"\\):\n'
            "        return None\n"
            r"    employee_id = employee_for_intent\(intent\)",
            '    if not settings_store.is_switch_enabled("super_agent.speculative") and False:'
            "  # 变异: 开关关着也往下走\n"
            "        return None\n"
            "    employee_id = employee_for_intent(intent)",
            ["tests/tasks/test_speculative_delivery_observability_guard.py"],
        ),
        # ============================================================
        # 2026-11-23 HITL 三守卫登记（检索证据态 / 诊断预算 / 可观测性）
        # ------------------------------------------------------------
        # 为什么现在登记（AGENTS.md · 守卫纪律）:
        #   明文约定是「新守卫必须登记进 BEHAVIOR_MUTATIONS」——
        #   不登记 ⇒ 这三个守卫的「能红」只由各自的探针脚本在**本地**证明,
        #   CI 的变异有效性流水线**覆盖不到它们**
        #   ⇒ 在拿到流水线证据前, 不许宣称它们「被 CI 兜住」。
        # ⭐ 三条都**锚在产品代码**上（不是守卫文件自己）——
        #   守卫是检测器, 变异必须动**被检测的东西**,
        #   否则测的是「检测器的一部分可不可删」(见 main() 顶部的说明)。
        # ⭐ 变异动作与各自的探针脚本**逐字一致**（不另写一套）:
        #   probe_hitl_retrieval_truth_guard_red.py（M1）
        #   probe_hitl_fallback_budget_guard_red.py（M1）
        #   probe_hitl_observability_guard_red.py（M1）
        #   ⇒ 探针已实跑: 三个 M1 均「基线绿 → 变异红」且红因在效果断言上。
        # ============================================================
        (
            "[HITL] 检索证据态守卫: 直答判据退回旧版(有关键词命中就直答)",
            # 退化: 判据从「证据是否可信」退回「有没有高风险命中」。
            #   语义向量路故障时只剩 BM25 **词面**命中 ⇒ 旧判据把它当成命中
            #   ⇒ 拿弱证据冒充答案, 且不再改走取证 ⇒ diagnostic_gate 收不到
            #   interrupt ⇒ 前端 180 秒空等(2026-11-23「180 秒无追问」的原始形态)。
            # 为什么守卫会红: 判据换掉后, 「弱证据不得直答」与「健康态必须直答」
            #   两个方向同时反了 ⇒ test_unreliable_evidence_does_not_answer_directly
            #   / test_followup_question_carries_the_degradation_truth 断言失败。
            BACKEND_ROOT / "app" / "agents" / "troubleshoot.py",
            r"^(\s+)if evidence == EVIDENCE_HEALTHY:",
            r'\1if not retrieval["is_high_risk"]:  # 变异: 退回旧判据(有关键词命中就直答)',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[HITL] 诊断预算守卫: 图里跑的不是带闸的工具(工具挂死那一轮照样吊死)",
            # 退化: create_react_agent 拿回**原始**工具, 不再经过 build_budgeted_tool。
            #   只给模型加闸不够 —— 工具（Milvus/Neo4j 不可达）挂死时, 那一轮
            #   照样吊住整个诊断, 前端 180 秒等待窗口被吃光。
            # 为什么守卫会红: test_graph_runs_the_budgeted_tools 断言图里必须
            #   出现 tools=self._budgeted_tools ⇒ 变异后该正则不再命中。
            #   （那条守卫刻意用正则而不是 in: 构造期的 self._budgeted_tools = [...]
            #   会骗过 in —— 那样就漏掉了「图里跑的是原始工具」这个最关键的退化。）
            BACKEND_ROOT / "app" / "agents" / "diagnostic.py",
            r"^(\s+)tools=self\._budgeted_tools,",
            r"\1tools=self.tools,  # 变异: 图里跑的不是带闸的工具",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[HITL] 可观测性守卫: 证据不可信时不再打那行 warning",
            # 退化: 判据照旧（仍然改走取证）, 但**不吭声** —— 生产日志里看不见
            #   「这次为什么没直答」, 运维只能靠猜; 与「预算超限」混在一起看。
            # 为什么守卫会红: test_unreliable_evidence_logs_one_warning_with_key_fields
            #   断言那行 [retrieval-evidence] warning 一定被打出来 ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "troubleshoot.py",
            r"^(\s+)log_evidence_unreliable\(logger, retrieval\)",
            r"\1pass  # 变异: 证据不可信时不再打那行 warning",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[RT-01] 检索证据态守卫: 降级说明不再点明「语义检索不可用」",
            # 退化: 降级说明文案里不再点明"语义检索不可用" ⇒ 用户把 BM25 词面命中
            #   当成正常结论(说真话这条线断掉)。
            # 为什么守卫会红: test_notice_says_the_evidence_is_weak 断言说明必须点明检索
            #   能力受限; 同一份文案也是三个答题 agent 的标注出口 ⇒
            #   test_answer_carries_notice_when_unreliable 与
            #   test_append_helper_only_appends_when_unreliable 一并变红
            #   (文案只有一份, 改它必然连带动到那几条 —— 不是重复登记)。
            BACKEND_ROOT / "app" / "agents" / "retrieval_truth.py",
            r'^(\s+)"（提示：本次语义检索不可用，以上内容仅来自关键词匹配，"',
            r'\1"（提示：本次检索能力受限，以上内容仅来自关键词匹配，"  # 变异: 降级说明不再点明「语义检索不可用」',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-02] 检索证据态守卫: 直答判据取反(只有非健康才算能直答)",
            # 退化: evidence_can_answer_directly 的判据从"健康才能直答"取反成
            #   "不健康才能直答" ⇒ 健康检索不许直答、弱证据与无证据反而放行。
            # 为什么守卫会红: 三条判据用例各断言一个输入的直答判据 ⇒ 取反后
            #   test_healthy_when_nothing_failed /
            #   test_keyword_only_hit_with_vector_down_is_unreliable / test_no_evidence
            #   同时变红(同一个判据取反, 三条断言一起反)。
            BACKEND_ROOT / "app" / "agents" / "retrieval_truth.py",
            r'^(\s+)return classify_retrieval_evidence\(retrieval\) == EVIDENCE_HEALTHY$',
            r'\1return classify_retrieval_evidence(retrieval) != EVIDENCE_HEALTHY  # 变异: 直答判据取反',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-03] 检索证据态守卫: 只有一条命中都没有才算健康",
            # 退化: "语义路没故障 ⇒ 健康"这条捷径被改成"必须没有命中才算健康"
            #   ⇒ 语义路活着但只有关键词命中(错误码/工单号全靠它)被误判成不可信。
            # 为什么守卫会红: test_bm25_only_hit_while_vector_alive_is_healthy 断言
            #   语义路活着时 BM25 命中仍是健康 ⇒ 变异后判成 unreliable ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "retrieval_truth.py",
            r'^(\s+)if SEMANTIC_PATH not in failed:$',
            r'\1if SEMANTIC_PATH not in failed and not _merged_items(retrieval):  # 变异: BM25 命中被误判成不可信',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-04] 检索证据态守卫: 图谱命中被当成弱路径",
            # 退化: 弱路径集合里塞进"graph" ⇒ 图谱路的实体邻居(结构相关)被降级成
            #   "相关性没被校验过"。
            # 为什么守卫会红: test_graph_hit_is_not_downgraded_to_unreliable 断言图谱
            #   命中不得降级 ⇒ 变异后判成 unreliable ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "retrieval_truth.py",
            r'^(\s*)WEAK_PATHS = frozenset\(\{\"bm25\"\}\)$',
            r'\1WEAK_PATHS = frozenset({"bm25", "graph"})  # 变异: 图谱命中被降级',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-05] 检索证据态守卫: 缺 failed_paths 键按没有证据处理",
            # 退化: failed_paths 键缺失(老替身/老数据)不再按"没降级"处理, 而是当成
            #   没有证据 ⇒ 老数据一进排障路径就被判成无据可依。
            # 为什么守卫会红: test_missing_failed_paths_key_means_healthy 断言缺键 ⇒
            #   健康 ⇒ 变异后判成 none ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "retrieval_truth.py",
            r'^(\s+)if retrieval\.get\("is_high_risk"\):$',
            r'\1if retrieval.get("is_high_risk") or "failed_paths" not in retrieval:  # 变异: 老数据缺 failed_paths 键',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-06] 检索证据态守卫: 检索结果缺失也当成健康",
            # 退化: classify_retrieval_evidence(None) 不再判"没有证据", 改成"健康"
            #   ⇒ 检索结果根本没拿到时也按健康作答(空结果硬答)。
            # 为什么守卫会红: test_none_retrieval_is_no_evidence 断言 None ⇒ none
            #   ⇒ 变异后判成 healthy ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "retrieval_truth.py",
            r'^(\s+)return EVIDENCE_NONE(?=\n\s+if retrieval\.get\(\"is_high_risk\"\):)',
            r'\1return EVIDENCE_HEALTHY  # 变异: 检索结果缺失也当成健康',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-07] 检索证据态守卫: 健康态的答案也挂降级说明",
            # 退化: 健康检索的直答后面也挂一段"语义检索不可用" ⇒ 在所有答案上撒怀疑,
            #   真降级被淹没(同族纪律见 app/agents/answer_prompt.py)。
            # 为什么守卫会红: test_healthy_answer_has_no_degradation_notice 断言健康
            #   答案里不许出现降级说明 ⇒ 变异后出现 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "troubleshoot.py",
            r'^(\s+)\"agent_outputs\": \{self\.output_key: response\.content\},$',
            r'\1"agent_outputs": {self.output_key: response.content + "\n\n" + retrieval_unreliable_notice(["vector"])},  # 变异: 健康态也加降级说明',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-08] 检索证据态守卫: 健康态的直答正文被吞掉",
            # 退化: 健康检索的直答正文被截空 ⇒ 用户拿到一条空答案(该直答时没直答)。
            # 为什么守卫会红: test_healthy_evidence_still_answers_directly 断言健康
            #   命中必须直答 ⇒ 变异后正文为空 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "troubleshoot.py",
            r'^(\s+)\"agent_outputs\": \{self\.output_key: response\.content\},$',
            r'\1"agent_outputs": {self.output_key: response.content[:0]},  # 变异: 直答正文被吞掉',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-09] 检索证据态守卫: 没有证据也当健康(直接答)",
            # 退化: 排障路径把"没有证据"也映射成健康 ⇒ 不进诊断门、不挂起 ⇒
            #   前端又变成"180 秒无追问"(无命中也被当成可直答)。
            # 为什么守卫会红: test_no_evidence_still_goes_to_diagnosis 断言无证据 ⇒
            #   诊断取证 ⇒ 变异后直接作答 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "troubleshoot.py",
            r'^(\s+)evidence = classify_retrieval_evidence\(retrieval\)$',
            r'\1evidence = EVIDENCE_HEALTHY if classify_retrieval_evidence(retrieval) == EVIDENCE_NONE else classify_retrieval_evidence(retrieval)  # 变异: 没有证据也直接答',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-10] 检索证据态守卫: 答题 agent 无条件把检索当成弱证据",
            # 退化: 业务答题 agent 无条件把检索当成"只有关键词命中" ⇒ 健康检索的
            #   答案后面也被挂上降级说明。
            # 为什么守卫会红: test_clean_answer_has_no_notice 断言健康答案必须原样输出
            #   ⇒ 变异后多了降级说明 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "business.py",
            r'^(\s+)\"business\": append_unreliable_notice\(response\.content, retrieval\)$',
            r'\1"business": append_unreliable_notice(response.content, {**(retrieval or {}), "failed_paths": ["vector"], "merged": [{"source": "bm25"}]})  # 变异: 健康检索也被标成弱证据',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-11] 检索证据态守卫: 弱证据标记写成了 KB 无匹配",
            # 退化: KB 检索的弱证据标记从 [KB_UNRELIABLE] 写成 [KB_EMPTY] ⇒ 上层以为
            #   知识库没匹配, 弱证据那份"说真话"的说明也没上屏。
            # 为什么守卫会红: test_kb_search_marks_unreliable_hits 断言弱证据命中必须
            #   带 [KB_UNRELIABLE] 标记 ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_tools.py",
            r'^(\s+)"\[KB_UNRELIABLE\] 语义检索不可用，以下命中仅来自关键词匹配、"',
            r'\1"[KB_EMPTY] 语义检索不可用，以下命中仅来自关键词匹配、"  # 变异: 弱证据标记写错',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-12] 检索证据态守卫: 弱证据命中不再跳过快通道",
            # 退化: 诊断 Agent 的 KB 快通道不再认 [KB_UNRELIABLE] ⇒ 弱证据命中被当成
            #   历史方案直接结案 ⇒ waiting_for_user 恒 False ⇒ 图挂不起来。
            # 为什么守卫会红: test_unreliable_kb_hit_does_not_take_the_fast_path 断言
            #   弱证据命中必须继续走取证循环 ⇒ 变异后直接返回 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic.py",
            r'^(\s+)if kb_result and "\[KB_EMPTY\]" not in kb_result and "\[KB_UNRELIABLE\]" not in kb_result:$',
            r'\1if kb_result and "[KB_EMPTY]" not in kb_result:  # 变异: 弱证据命中被当成历史方案直接结案',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-13] 检索证据态守卫: KB 快通道的检索结果被丢弃",
            # 退化: 诊断 Agent 把快通道的检索结果丢掉 ⇒ 健康命中也不再走快通道
            #   (省一次 LLM 往返的优化被回退, 每次排障都得多跑一轮取证)。
            # 为什么守卫会红: test_healthy_kb_hit_keeps_the_fast_path 断言健康命中
            #   必须照旧走快通道 ⇒ 变异后进了取证循环 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic.py",
            r'^(\s+)kb_result = self\._search_kb_first\(user_message\)$',
            r'\1kb_result = ""  # 变异: 快通道的检索结果被丢弃',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-14] 检索证据态守卫: 答题 agent 自己抄了一份弱证据标注",
            # 退化: 知识答题 agent 不再走共享出口 append_unreliable_notice, 自己抄了
            #   一份判据 ⇒ 三个答题 agent 各写一份(抄第二份就会漂, 且漂了没人报错)。
            # 为什么守卫会红: test_answer_agents_import_the_shared_helper 断言三个答题
            #   agent 必须用同一个出口 ⇒ 变异后 knowledge.py 里没有那个名字 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "knowledge.py",
            r'(?s)^from app\.agents\.retrieval_truth import append_unreliable_notice\n(.*?)^            \"knowledge\": append_unreliable_notice\(response\.content, retrieval\),$',
            r"""def _local_append_notice(text, retrieval):  # 变异: 自己抄一份弱证据标注的判据(第二份真相源)
    # 不该存在的第二份判据: 抄 app/agents/retrieval_truth.py 的出口
    from app.agents.retrieval_truth import (
        EVIDENCE_UNRELIABLE,
        classify_retrieval_evidence,
        retrieval_unreliable_notice,
    )
    if classify_retrieval_evidence(retrieval) != EVIDENCE_UNRELIABLE:
        return text
    notice = retrieval_unreliable_notice((retrieval or {}).get("failed_paths"))
    return f"{text}\n\n{notice}" if notice else text
\1            "knowledge": _local_append_notice(response.content, retrieval),""",
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-15] 检索证据态守卫: 证据状态字面量被抄了第二份",
            # 退化: 排障路径把证据状态写成字面量 "none" 而不是共享常量 ⇒ 判据不再是
            #   单一真相源(常量一改, 这里就悄悄漂)。
            # 为什么守卫会红: test_evidence_states_are_defined_only_once 断言六个 agent
            #   文件里不许出现证据状态字面量 ⇒ 变异后命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "troubleshoot.py",
            r'^(\s+)if evidence == EVIDENCE_NONE:$',
            r'\1if evidence == "none":  # 变异: 字面量被抄了第二份',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-16] 检索证据态守卫: troubleshoot 自己抄了一份判据",
            # 退化: 排障路径不再用共享判据 classify_retrieval_evidence, 自己抄了一份
            #   ⇒ 判据有两份, 漂了没有任何报错。
            # 为什么守卫会红: test_troubleshoot_uses_the_shared_classifier 断言
            #   troubleshoot.py 必须用共享判据 ⇒ 变异后文件里没有那个名字 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "troubleshoot.py",
            r'(?s)^from app\.agents\.retrieval_truth import \(\n.*?\n\)\n(.*?)^        evidence = classify_retrieval_evidence\(retrieval\)$',
            r"""from app.agents.retrieval_truth import (
    EVIDENCE_HEALTHY,
    EVIDENCE_NONE,
    EVIDENCE_UNRELIABLE,
    log_evidence_unreliable,
    retrieval_unreliable_notice,
)


def _local_classify(retrieval):  # 变异: 判据被抄了第二份(第二份真相源)
    # 不该存在的第二份判据: 抄 app/agents/retrieval_truth.py 的判据
    from collections.abc import Mapping

    if not isinstance(retrieval, Mapping):
        return EVIDENCE_NONE
    if retrieval.get("is_high_risk"):
        return EVIDENCE_NONE
    failed = {str(p) for p in (retrieval.get("failed_paths") or []) if p}
    if "vector" not in failed:
        return EVIDENCE_HEALTHY
    sources = {str(i.get("source") or "") for i in (retrieval.get("merged") or [])}
    if sources and sources <= {"bm25"}:
        return EVIDENCE_UNRELIABLE
    return EVIDENCE_HEALTHY


\1        evidence = _local_classify(retrieval)""",
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-17] 检索证据态守卫: 降级说明里混进了转人工关键词",
            # 退化: 降级说明里出现 safety 的转人工关键词"无法解决" ⇒ 这条"如实告知
            #   检索状态"的说明会把对话悄悄推向转人工。
            # 为什么守卫会红: test_notice_does_not_trigger_safety_transfer_keywords 断言
            #   说明里不许含 TRANSFER_KEYWORDS ⇒ 变异后命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "retrieval_truth.py",
            r'^(\s+)"如需准确结论，请补充现场的报错信息与日志。）"$',
            r'\1"如无法解决，请补充现场的报错信息与日志。）"  # 变异: 降级说明里混进了转人工关键词',
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        (
            "[RT-18] 检索证据态守卫: 没有登记失败路径也当降级",
            # 退化: 没有登记失败路径时也照样给降级说明 ⇒ 在所有答案上撒怀疑, 真降级
            #   被淹没。
            # 为什么守卫会红: test_notice_is_empty_without_degradation 断言没有降级时
            #   说明必须是空串 ⇒ 变异后有说明 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "retrieval_truth.py",
            r'^(\s+)if not failed_paths:\n\s+return \"\"$',
            r"""\1if not failed_paths:  # 变异: 没有登记失败路径也当降级(在所有答案上撒怀疑)
\1    failed_paths = ["vector"]""",
            ["tests/agents/test_retrieval_truth_guard.py"],
        ),
        # ============================================================
        # 批次 B3（2026-11-24 · AI 应用工程师）: 诊断预算守卫 + HITL 可观测性守卫
        #   —— 54 条待补测用例（各 27 条）逐条配上「冲着它去」的专属变异。
        # ============================================================
        # ⭐ 三条纪律:
        #   ① 锚点全部落在**产品代码**上（守卫是检测器, 变异必须动被检测的东西）;
        #   ② 一个退化 ⇒ 一组断言 ⇒ **一条**变异（文案/判据只有一份, 改它必然连带）;
        #      只有当一个测试里有**两条独立断言**时, 才拆成两条变异（各打各的断言）;
        #   ③ 同族已有条目**不重复登记**: [HITL] 诊断预算守卫(图里跑的不是带闸的工具)
        #      与 [HITL] 可观测性守卫(证据不可信时不再打那行 warning) 已经分别钉住了
        #      test_graph_runs_the_budgeted_tools 与
        #      test_unreliable_evidence_logs_one_warning_with_key_fields ⇒ 本批不再写。
        (
            "[DB-01] 诊断预算守卫: 前端等待窗口从 180s 被改成 120s",
            # 退化: 前端 e2e 规格里的等待窗口常量被调小 ⇒ 后端预算(总预算 75s)仍按
            #   「前端等 180 秒」的口径估算 ⇒ 跨仓口径漂了, 而这条守卫盯的就是它。
            # 为什么守卫会红: test_frontend_wait_window_is_still_180s 读
            #   frontend/e2e/chat.spec.ts 的 timeoutMs 常量并断言它等于 180
            #   ⇒ 变异后是 120 ⇒ 红。
            # ⚠️ 本条锚点在**前端 e2e 规格**里（该常量只存在于那一处）⇒ 变异是
            #   「临时改、跑完即还原」, 跑批后 git status 必须为空（零残留）。
            BACKEND_ROOT.parent / "frontend" / "e2e" / "chat.spec.ts",
            r"^(async function askAndWaitForAnswer\(page: Page, question: string, )timeoutMs = 180_000(\): Promise<void> \{)$",
            r"\1timeoutMs = 120_000): Promise<void> {  // 变异: 前端等待窗口从 180s 改成 120s",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-02] 诊断预算守卫: 总预算被顶到 120s（贴着前端窗口）",
            # 退化: 整场诊断的墙钟上限从 75s 抬到 120s ⇒ 兜底比前端等待窗口只差
            #   60s（实测最坏一轮 LLM 61.5s）⇒ 前端又会空等到超时。
            # 为什么守卫会红: test_total_budget_is_clearly_below_the_frontend_window
            #   断言总预算 <= 90 ⇒ 变异后 120 ⇒ 红。
            BACKEND_ROOT / "app" / "config.py",
            r"^(\s+)DIAGNOSTIC_TOTAL_TIMEOUT: float = 75\.0$",
            r"\1DIAGNOSTIC_TOTAL_TIMEOUT: float = 120.0  # 变异: 总预算顶到前端等待窗口",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-03] 诊断预算守卫: 单轮上限反超总预算（总预算永远轮不到）",
            # 退化: 单轮上限从 30s 抬到 90s, 而总预算只有 75s ⇒ 总预算那一道闸
            #   在单轮闸之后永远轮不到生效 ⇒ 「整场兜底」形同虚设。
            # 为什么守卫会红: test_round_budget_is_below_total_budget 断言
            #   ROUND < TOTAL ⇒ 变异后 90 > 75 ⇒ 红。
            BACKEND_ROOT / "app" / "config.py",
            r"^(\s+)DIAGNOSTIC_ROUND_TIMEOUT: float = 30\.0$",
            r"\1DIAGNOSTIC_ROUND_TIMEOUT: float = 90.0  # 变异: 单轮上限反超总预算",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-04] 诊断预算守卫: 轮数上限被调到 2（N×T 塌到总预算之下）",
            # 退化: 取证轮数上限从 8 调到 2 ⇒ N×T = 2×30 = 60s < 总预算 75s
            #   ⇒ 总预算这一道闸**永远不会响**（反例正是守卫文档里写的那条）。
            # 为什么守卫会红: test_total_budget_is_load_bearing 断言 N×T > 总预算
            #   ⇒ 变异后 60 < 75 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic.py",
            r"^(\s+)MAX_ROUNDS_DEFAULT = 8$",
            r"\1MAX_ROUNDS_DEFAULT = 2  # 变异: 轮数上限被调小(总预算这一道闸形同虚设)",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-05] 诊断预算守卫: 单轮上限砍到 10s（砍掉合法的慢轮）",
            # 退化: 单轮上限从 30s 砍到 10s ⇒ 合法最坏的一轮（冷启检索 15.16s
            #   + 一次真实 LLM 往返 p99 13.5s）被腰斩 ⇒ 正常故障被误判成超预算。
            # 为什么守卫会红: test_round_budget_covers_the_legitimate_slow_round
            #   断言单轮上限 >= 20s ⇒ 变异后 10 ⇒ 红。
            BACKEND_ROOT / "app" / "config.py",
            r"^(\s+)DIAGNOSTIC_ROUND_TIMEOUT: float = 30\.0$",
            r"\1DIAGNOSTIC_ROUND_TIMEOUT: float = 10.0  # 变异: 单轮上限砍到合法慢轮以下",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-06] 诊断预算守卫: 终态标题不再说「本轮没有定位到根因」",
            # 退化: 终态标题从「诊断未完成（本轮没有定位到根因）」改成「诊断结束」
            #   ⇒ 用户先看到的是标题 ⇒ 标题不再说没定位到 ⇒ 撒谎。
            # 为什么守卫会红: test_says_the_root_cause_was_not_located 的**标题**断言
            #   "## 诊断未完成（本轮没有定位到根因）" ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'^(\s+)"## 诊断未完成（本轮没有定位到根因）\\n\\n"$',
            r'\1"## 诊断结束（本轮没有定位到根因）\n\n"  # 变异: 终态标题不再说没定位到根因',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-07] 诊断预算守卫: 终态正文不再说「本轮没有定位到根因」",
            # 退化: 终态**正文**里的加粗结论被改写 ⇒ 标题还说着、正文却不说
            #   ⇒ 两处口径不一致（守卫刻意把标题与正文**分别**断言）。
            # 为什么守卫会红: test_says_the_root_cause_was_not_located 的**正文**断言
            #   "**本轮没有定位到根因**" ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'^(\s+)"\*\*本轮没有定位到根因\*\*，因此不给出定位结论。\\n\\n"$',
            r'\1"**本轮没有查出根因**，因此不给出定位结论。\n\n"  # 变异: 终态正文不再说没定位到根因',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-08] 诊断预算守卫: 终态文案谎称「诊断完成」",
            # 退化: 终态标题被改成「诊断完成」⇒ 把「没定位到」说成「已完成」是撒谎
            #   （用户会以为结论已经有了，直接按不存在的结论去操作）。
            # 为什么守卫会红: test_does_not_claim_success 断言终态里不许出现
            #   「诊断完成/定位成功/已解决…」等误导措辞 ⇒ 变异后命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'^(\s+)"## 诊断未完成（本轮没有定位到根因）\\n\\n"$',
            r'\1"## 诊断完成（本轮没有定位到根因）\n\n"  # 变异: 终态文案谎称诊断完成',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-09] 诊断预算守卫: 终态文案混进转人工关键词「未找到」",
            # 退化: 终态里出现 safety 的转人工关键词「未找到」⇒ 这条「如实告知取证
            #   进度」的终态会把对话悄悄推向转人工（用户刚补完信息又被踢走）。
            # 为什么守卫会红: test_does_not_trigger_safety_transfer_keywords 断言
            #   终态里不许含 TRANSFER_KEYWORDS ⇒ 变异后命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'^(\s+)"补充后我会重新进入取证循环。"$',
            r'\1"补充后仍未找到相关证据，我再继续定位。"  # 变异: 终态文案混进转人工关键词',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-10] 诊断预算守卫: 终态不再告诉用户「请补充」",
            # 退化: 终态把「请补充下面的现场信息」改成「请提供」⇒ 用户拿到的是一句
            #   客气话，却不知道该补什么 ⇒ 只能干瞪眼。
            # 为什么守卫会红: test_gives_the_next_step 的第一句断言 "请补充" in text
            #   ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'^(\s+)"请补充下面的现场信息，我再继续定位:\\n"$',
            r'\1"请提供下面的现场信息，我再继续定位:\n"  # 变异: 终态不再说「请补充」',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-11] 诊断预算守卫: 现场信息清单里不再点名要「日志」",
            # 退化: 清单第 3 条从「相关日志片段」改成「相关事件片段」⇒ 用户不知道该
            #   贴什么 ⇒ 下一轮还是补不齐 ⇒ 取证循环白跑。
            # 为什么守卫会红: test_gives_the_next_step 的第二句断言 "日志" in text
            #   ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'^(\s+)"3\. 相关日志片段（含时间、级别、trace id）\\n"$',
            r'\1"3. 相关事件片段（含时间、级别、trace id）\n"  # 变异: 清单里不再点名要日志',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-12] 诊断预算守卫: 轮数用满的终态理由被改写",
            # 退化: KIND_ROUNDS 的终态理由从「取证轮数用满」改成「取证轮数到顶」
            #   ⇒ 用户/运维看不到「到底是因为轮数用满才停的」⇒ 自证不了为什么停。
            # 为什么守卫会红: test_states_the_budget_that_was_hit 断言轮数用满时
            #   终态里必须有「取证轮数用满」⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'f"取证轮数用满（上限 \{max_rounds\} 轮）",',
            r'f"取证轮数到顶（上限 {max_rounds} 轮）",  # 变异: 轮数用满的终态理由被改写',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-13] 诊断预算守卫: 单轮超时的终态理由被改写",
            # 退化: KIND_ROUND 的终态理由从「单轮取证耗时超过」改成「单轮取证超出」
            #   ⇒ 终态不再自证「是单轮超时才停的」⇒ 运维分不清慢与挂死。
            # 为什么守卫会红: test_states_the_budget_that_was_hit 断言单轮超时时
            #   终态里必须有「单轮取证耗时超过」⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'f"单轮取证耗时超过 \{_fmt_seconds\(round_limit\)\} 秒",',
            r'f"单轮取证超出 {_fmt_seconds(round_limit)} 秒",  # 变异: 单轮超时的终态理由被改写',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-14] 诊断预算守卫: 整场超时的终态理由被改写",
            # 退化: KIND_TOTAL 的终态理由从「整场取证耗时超过」改成「整场取证超出」
            #   ⇒ 终态不再自证「是整场预算用尽」⇒ 该拆任务的场景看不出来。
            # 为什么守卫会红: test_states_the_budget_that_was_hit 断言整场超时时
            #   终态里必须有「整场取证耗时超过」⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'f"整场取证耗时超过 \{_fmt_seconds\(total_limit\)\} 秒",',
            r'f"整场取证超出 {_fmt_seconds(total_limit)} 秒",  # 变异: 整场超时的终态理由被改写',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-15] 诊断预算守卫: 轮数记账从模型 Runnable 上被摘掉",
            # 退化: BudgetedRunnable 不再登记取证轮数 ⇒ 账本恒为 0 ⇒ 轮数上限靠
            #   recursion_limit 撞出来（撞出来的终态在账本上是 0 轮）⇒ 生产里
            #   轮数上限形同虚设, 而守卫却照样绿。
            # 为什么守卫会红: test_round_cap_returns_the_terminal_state 的**第三条**
            #   断言 agent._budget.rounds_started == 2 ⇒ 变异后是 0 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'^(\s+)if getattr\(response, "tool_calls", None\):\n\s+self\.budget\.note_tool_round\(\)$',
            r'\1pass  # 变异: 轮数记账被摘掉(账本停在 0 ⇒ 轮数上限形同虚设)',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-16] 诊断预算守卫: 超时后不再提前放弃（等被测调用跑完才报错）",
            # 退化: 墙钟闸到点后不放弃被放弃的线程, 而是**等它跑完**再报错 ⇒
            #   单次 LLM 调用最坏 60s×3 = 180s 会被完整等完 ⇒ 前端 180 秒空等
            #   （正是这条守卫要防的原始故障）。
            # 为什么守卫会红: test_single_round_timeout_does_not_hang 的**第三条**
            #   断言 elapsed < 5.0 ⇒ 变异后等了 5s+ ⇒ 红；
            #   同一条退化也让 test_tool_timeout_does_not_hang 的时限断言变红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r"^(\s+)worker\.join\(timeout\)\n\s+if worker\.is_alive\(\):$",
            r"""\1worker.join(timeout)  # 变异: 超时后不再提前放弃(等被测调用跑完才报错)
\1if worker.is_alive():
\1    worker.join()""",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-17] 诊断预算守卫: 工具超限被登记成「整场预算用尽」",
            # 退化: 工具侧登记的违约被换成了 KIND_TOTAL ⇒ 终态与日志都说「整场超时」
            #   ⇒ 运维的处置动作错（该拆任务 vs 该看上游慢），而用户看到的也是错的。
            # 为什么守卫会红: test_tool_timeout_does_not_hang 断言工具超时时终态里
            #   必须是「单轮取证耗时超过」⇒ 变异后是「整场取证耗时超过」⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r"^(\s+)budget\.record_breach\(exc\)$",
            r'\1budget.record_breach(DiagnosticBudgetExceeded(KIND_TOTAL, limit=budget.total_limit, detail=exc.detail))  # 变异: 工具超限被登记成整场超限',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-18] 诊断预算守卫: 总预算到点时 kind 被写成「轮数用满」",
            # 退化: _remaining() 在总预算到点时返回的 kind 是 KIND_ROUNDS ⇒ 终态与
            #   日志都说「轮数用满」⇒ 运维会以为该让用户补信息，而不是该拆任务。
            # 为什么守卫会红: test_total_budget_returns_the_terminal_state 断言
            #   终态里必须有「整场取证耗时超过」⇒ 变异后是「取证轮数用满」⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r"^(        )return \(total_left, KIND_TOTAL\)$",
            r"\1return (total_left, KIND_ROUNDS)  # 变异: 总预算到点的 kind 被写成轮数用满",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-19] 诊断预算守卫: 没有超限也返回兜底终态（把成功改写成未完成）",
            # 退化: _diagnose_loop 的安全网从「只在真超限时兜底」变成「一律兜底」
            #   ⇒ 取证成功的场景也被改写成「本轮没有定位到根因」⇒ 产品变成一个
            #   永远说没定位到的机器人（守卫文档里点名要防的那种退化）。
            # 为什么守卫会红: test_normal_path_is_untouched（**反向断言**）断言正常
            #   路径必须出现「故障定位报告」且不许出现「没有定位到根因」⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic.py",
            r"^(\s+)if self\._budget\.breach is not None:\n\s+return self\._handle_budget_exceeded\(self\._budget\.breach\)$",
            r"""\1if True:  # 变异: 没有超限也返回兜底终态(取证成功被改写成"未完成")
\1    return self._handle_budget_exceeded(
\1        self._budget.breach
\1        or DiagnosticBudgetExceeded(
\1            KIND_ROUNDS, limit=float(self.max_rounds), detail="无条件兜底"
\1        )
\1    )""",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-20] 诊断预算守卫: 单轮超限的 kind 被写死成「整场」",
            # 退化: budget.call 把超限种类一律写成 KIND_TOTAL ⇒ 单轮超时被报成整场
            #   超时 ⇒ 终态与日志都指向错误的处置动作。
            # 为什么守卫会红: test_call_raises_when_the_round_budget_is_exhausted
            #   断言 exc.value.kind == KIND_ROUND ⇒ 变异后是 KIND_TOTAL ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r"^(\s+)timeout, kind = self\._remaining\(\)$",
            r"""\1timeout, kind = self._remaining()  # 变异: 超限种类被写死成整场超时
\1kind = KIND_TOTAL""",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-21] 诊断预算守卫: 总预算已耗尽也放行一点点时间",
            # 退化: 总预算耗尽时不再立刻抛超限, 而是按「至少再等 1 秒」处理 ⇒
            #   整场预算这一道闸不再报错 ⇒ 超时在账上消失。
            # 为什么守卫会红: test_call_raises_when_the_total_budget_is_exhausted
            #   断言总预算耗尽时必须抛 DiagnosticBudgetExceeded ⇒ 变异后不抛 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r"^(\s+)if self\._round_deadline is None:\n\s+return \(total_left, KIND_TOTAL\)$",
            r"""\1if self._round_deadline is None:  # 变异: 总预算已耗尽也放行一点点时间
\1    return (max(total_left, 1.0), KIND_TOTAL)""",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-22] 诊断预算守卫: 轮数改成按工具调用数记（一轮查三个文件算三轮）",
            # 退化: note_tool_round 不再按「轮」去重 ⇒ 模型一轮里并行发三个工具就被
            #   算成三轮 ⇒ 轮数上限被虚耗 ⇒ 取证被提前掐死。
            # 为什么守卫会红: test_round_cap_counts_rounds_not_tool_calls 断言同一轮
            #   里第二个工具**不**加轮数 ⇒ 变异后 rounds_started == 2 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r"^(\s+)if self\._round_counted:\n\s+return$",
            r"\1pass  # 变异: 轮数改成按工具调用数记(同一轮查三个文件算三轮)",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-23] 诊断预算守卫: 工具侧登记的违约被吞掉（下一轮不抛）",
            # 退化: record_breach 不再登记 ⇒ 工具超限后 ToolNode 照常吞异常、模型
            #   接着调下一个工具 ⇒ 循环跑到轮数上限才停 ⇒ 用户等的是「N 轮」而不是
            #   「一轮超时」，报出来的原因也是错的。
            # 为什么守卫会红: test_breach_is_raised_by_the_next_round 断言登记过的
            #   违约必须由下一次 begin_round 抛出 ⇒ 变异后不抛 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r"^(\s+)if self\._breach is None:\n\s+self\._breach = exc$",
            r"""\1if False:  # 变异: 工具侧登记的违约被吞掉(下一轮不会抛)
\1    self._breach = exc""",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-24] 诊断预算守卫: 预算壳不再继承计量壳（平行再写一份）",
            # 退化: BudgetedRunnable 不再继承 MeteredRunnable, 而是平行实现一份 ⇒
            #   两份计量逻辑（chat_invoke 出口 / llm span / 熔断 / 限流）⇒ 迟早漂,
            #   且极易出现「同一行 span 写两次」⇒ 大盘调用次数与耗时翻倍。
            # 为什么守卫会红: test_budget_shell_inherits_the_metered_shell 断言
            #   issubclass(BudgetedRunnable, MeteredRunnable) ⇒ 变异后为 False ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r"^class BudgetedRunnable\(MeteredRunnable\):$",
            'class _ParallelMeteredRunnable:  # 变异: 平行再写一份计量壳(不再继承计量壳)\n'
            "    def __init__(self, inner: Any, node: str = \"\"):\n"
            "        self.inner = inner\n"
            "        self.node = node\n"
            "\n"
            "    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:\n"
            "        return self.inner.invoke(input, config, **kwargs)\n"
            "\n"
            "\n"
            "class BudgetedRunnable(_ParallelMeteredRunnable):",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-25] 诊断预算守卫: 计量壳里多发一次 chat_invoke（span 双计）",
            # 退化: 计量壳在一次模型调用里调了**两次** chat_invoke ⇒ 同一次逻辑调用
            #   落两条 llm span ⇒ 大盘上的调用次数与耗时翻倍（数字看着正常，含义全错）。
            # 为什么守卫会红: test_budget_shell_calls_chat_invoke_exactly_once_per_model_call
            #   断言一次模型调用只调一次 chat_invoke ⇒ 变异后是 2 ⇒ 红。
            BACKEND_ROOT / "app" / "utils" / "llm.py",
            r"^(\s+)response = chat_invoke\(\n\s+self\.inner, messages, node=self\.node, stop=stop, \*\*kwargs\n\s+\)$",
            r"""\1response = chat_invoke(  # 变异: 计量壳里多发一次 chat_invoke(span 双计)
\1    self.inner, messages, node=self.node, stop=stop, **kwargs
\1)
\1response = chat_invoke(
\1    self.inner, messages, node=self.node, stop=stop, **kwargs
\1)""",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-26] 诊断预算守卫: 图里跑的不是带闸的模型",
            # 退化: create_react_agent 拿回**原始**模型, 不再经过 build_budgeted_model
            #   ⇒ 只给工具加闸不够 —— 单次 LLM 挂死时（60s×3=180s）整场诊断照样
            #   吊住, 前端 180 秒等待窗口被吃光。
            # 为什么守卫会红: test_graph_runs_the_budgeted_model 断言图里必须出现
            #   model=<带闸模型> 与 build_budgeted_model ⇒ 变异后 model=llm ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic.py",
            r"^(\s+)model=budgeted,$",
            r"\1model=llm,  # 变异: 图里跑的不是带闸的模型",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-27] 诊断预算守卫: 诊断终态正文被吞掉（用户看不到终态）",
            # 退化: 排障路径把诊断结论（终态正文）丢成空串 ⇒ 前端零改动的 answer
            #   通道收到一条空回复 ⇒ 用户既看不到「没定位到根因」，也看不到下一步。
            # 为什么守卫会红: test_budget_is_reported_to_the_user_not_swallowed 断言
            #   agent_outputs["troubleshoot"] 逐字等于终态正文 ⇒ 变异后是空串 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "troubleshoot.py",
            r'^(\s+)"agent_outputs": \{self\.output_key: diagnosis_report\},$',
            r'\1"agent_outputs": {self.output_key: ""},  # 变异: 诊断终态正文被吞掉',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-28] 诊断预算守卫: 员工路径把故障路径清空了才交给共享出口",
            # 退化: 员工（产品门面）路径交给 append_unreliable_notice 之前先把
            #   failed_paths 清空 ⇒ 弱证据说明永远不触发 ⇒ 员工路径拿词面命中冒充
            #   语义检索的结论（知识/业务/工单三个 agent 都接了，唯独它没接）。
            # 为什么守卫会红: test_unreliable_evidence_carries_the_notice 断言降级档
            #   必须带「语义检索不可用」说明 ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^(\s+)answer = append_unreliable_notice\(answer, retrieval\)$",
            r'\1answer = append_unreliable_notice(answer, {**(retrieval or {}), "failed_paths": []})  # 变异: 员工路径把故障路径清空了(弱证据标注永远不触发)',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-29] 诊断预算守卫: 员工路径把健康检索当成弱证据（在所有答案上撒怀疑）",
            # 退化: 员工路径无条件把检索说成「只有关键词命中」⇒ 健康检索的答案后面
            #   也被挂上降级说明 ⇒ 真降级被淹没（同族纪律）。
            # 为什么守卫会红: test_healthy_evidence_has_no_notice（**反向断言**）断言
            #   健康证据时答案必须逐字等于答复正文 ⇒ 变异后多了一段说明 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^(\s+)answer = append_unreliable_notice\(answer, retrieval\)$",
            r'\1answer = append_unreliable_notice(answer, {**(retrieval or {}), "failed_paths": ["vector"], "merged": [{"source": "bm25"}]})  # 变异: 健康检索也被标成弱证据',
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-30] 诊断预算守卫: 员工路径自己抄了一份弱证据标注",
            # 退化: employees.py 不再走共享出口 append_unreliable_notice, 自己抄了
            #   一份判据 ⇒ 判据有两份, 漂了没有任何报错。
            # 为什么守卫会红: test_employee_path_uses_the_shared_retrieval_helper 断言
            #   employees.py 里必须有那个共享出口的名字 ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"(?s)^from app\.agents\.retrieval_truth import append_unreliable_notice\n(.*?)^        answer = append_unreliable_notice\(answer, retrieval\)$",
            'from app.agents.retrieval_truth import (  # 变异: 员工路径自己抄了一份弱证据标注(第二份真相源)\n'
            "    EVIDENCE_UNRELIABLE,\n"
            "    classify_retrieval_evidence,\n"
            "    retrieval_unreliable_notice,\n"
            ")\n"
            "\n"
            "\n"
            "def _local_append_notice(text, retrieval):\n"
            "    if classify_retrieval_evidence(retrieval) != EVIDENCE_UNRELIABLE:\n"
            "        return text\n"
            "    notice = retrieval_unreliable_notice((retrieval or {}).get(\"failed_paths\"))\n"
            "    return f\"{text}\\n\\n{notice}\" if notice else text\n"
            "\n"
            "\n"
            r"\1        answer = _local_append_notice(answer, retrieval)",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-31] 诊断预算守卫: 终态文案在排障模块里被抄了第二份",
            # 退化: troubleshoot.py 里另存了一份终态标题字面量 ⇒ 文案有两份 ⇒ 改一处
            #   不改另一处, 漂了没有任何报错。
            # 为什么守卫会红: test_terminal_notice_lives_only_in_the_budget_module 断言
            #   终态标题只许住在 diagnostic_budget.py ⇒ 变异后 troubleshoot.py 命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "troubleshoot.py",
            r"^(\s*)logger = logging\.getLogger\(__name__\)$",
            r"""\1logger = logging.getLogger(__name__)

# 变异: 排障模块里抄了第二份终态文案(两份真相源 ⇒ 迟早漂)
_FALLBACK_TERMINAL_NOTICE = "## 诊断未完成（本轮没有定位到根因）"
""",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        (
            "[DB-32] 诊断预算守卫: 单轮上限在诊断模块里被抄了第二份",
            # 退化: diagnostic.py 里另写了一份 DIAGNOSTIC_ROUND_TIMEOUT ⇒ 预算口径
            #   有两份 ⇒ 改一处不改另一处, 漂了没有任何报错。
            # 为什么守卫会红: test_budget_limits_are_configured_in_one_place 断言 T 与
            #   总预算只在 app/config.py 里定义 ⇒ 变异后 diagnostic.py 命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic.py",
            r"^(\s*)logger = logging\.getLogger\(__name__\)$",
            r"""\1logger = logging.getLogger(__name__)

# 变异: 诊断模块里抄了第二份单轮上限(两份真相源)
DIAGNOSTIC_ROUND_TIMEOUT = 30.0
""",
            ["tests/agents/test_diagnostic_budget_guard.py"],
        ),
        # ------------------------------------------------------------
        # 批次 B3 · 第二半: HITL 可观测性守卫
        #   （tests/agents/test_hitl_observability_guard.py 的 27 条待补测用例）
        # ------------------------------------------------------------
        (
            "[OB-01] 可观测性守卫: 证据日志行带上了检索上下文（第二个用户数据出口）",
            # 退化: 「证据不可信而改走取证」那行 warning 把检索上下文也写进去 ⇒
            #   日志会被采集进监控系统并长期留存 ⇒ 带文档内容的日志等于开了第二个
            #   用户数据出口（PII 一旦进日志就很难真清干净）。
            # 为什么守卫会红: test_log_line_contains_no_user_content 断言日志里不许
            #   出现用户输入/文档内容哨兵 ⇒ 变异后命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "retrieval_truth.py",
            r'^(\s+)failed = ","\.join\(sorted\(_failed_paths\(retrieval\)\)\) or "none"$',
            r'\1failed = (retrieval or {}).get("context_text") or ",".join(sorted(_failed_paths(retrieval))) or "none"  # 变异: 日志行带上了检索上下文',
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-02] 可观测性守卫: 证据日志行混进转人工关键词「未找到」",
            # 退化: 那行 warning 里出现 safety 的转人工关键词「未找到」⇒ 运维在日志里
            #   搜「未找到」会看到一堆假转人工信号 ⇒ 真信号被淹。
            # 为什么守卫会红: test_log_line_has_no_safety_transfer_keywords 断言日志里
            #   不许含 TRANSFER_KEYWORDS ⇒ 变异后命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "retrieval_truth.py",
            r'^(\s+)"\[retrieval-evidence\] evidence=%s failed_paths=%s 改走取证",$',
            r'\1"[retrieval-evidence] evidence=%s failed_paths=%s 未找到相关证据，改走取证",  # 变异: 证据日志里混进转人工关键词',
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-03] 可观测性守卫: 检索健康时也打那行降级 warning",
            # 退化: 直答（健康）分支也打「证据不可信」的 warning ⇒ 往所有正常请求上
            #   撒怀疑 ⇒ 真降级被淹没（同族纪律）。
            # 为什么守卫会红: test_healthy_evidence_does_not_log_the_warning（**反向
            #   断言**）断言健康证据时日志里不许出现 evidence=unreliable ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "troubleshoot.py",
            r'^(\s+)return self\.with_producer\(state, \{\n\s+"agent_outputs": \{self\.output_key: response\.content\},\n\s+"retrieval_results": retrieval,\n\s+\}\)$',
            r"""\1log_evidence_unreliable(logger, retrieval)  # 变异: 健康态也打降级 warning
\1return self.with_producer(state, {
\1    "agent_outputs": {self.output_key: response.content},
\1    "retrieval_results": retrieval,
\1})""",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-04] 可观测性守卫: 证据日志文案在诊断模块里被抄了第二份",
            # 退化: diagnostic.py 里另存了一份「evidence=unreliable」日志文案 ⇒ 文案
            #   有两份 ⇒ 改一处不改另一处, 漂了没有任何报错。
            # 为什么守卫会红: test_log_text_lives_only_in_the_truth_module 断言那行
            #   文案只许住在 retrieval_truth.py ⇒ 变异后 diagnostic.py 命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic.py",
            r"^(\s*)logger = logging\.getLogger\(__name__\)$",
            r"""\1logger = logging.getLogger(__name__)

# 变异: 诊断模块里抄了第二份证据日志文案(两份真相源)
_EVIDENCE_LOG_TEXT = "[retrieval-evidence] evidence=unreliable failed_paths=%s 改走取证"
""",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-05] 可观测性守卫: 预算超限日志里没有限额值",
            # 退化: 「预算超限」那行 warning 不再写限额值 ⇒ 运维只看到"超了"却不知道
            #   超的是哪一档额度 ⇒ 分不清是慢还是挂死。
            # 为什么守卫会红: test_budget_warning_has_kind_and_limit 断言那行里必须
            #   有 limit=30 ⇒ 变异后是 limit=? ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r"^(\s+)f\"\{exc\.limit:g\}\",$",
            r'\1"?",  # 变异: 预算超限日志里没有限额值',
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-06] 可观测性守卫: 三种 kind 在日志里被写成同一个值",
            # 退化: 预算超限日志里的 kind 恒为 "budget" ⇒ rounds/round/total 三种
            #   完全不同的处置（轮数用尽 / 上游慢 / 该拆任务）在日志里长得一样。
            # 为什么守卫会红: test_three_kinds_are_distinguishable 断言每种 kind 的
            #   文案里都要出现 kind=<该 kind> ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'^(\s+)log\.warning\(\n\s+"\[diagnostic-budget\] 预算超限 kind=%s limit=%s",\n\s+exc\.kind,\n\s+f"\{exc\.limit:g\}",\n\s+\)$',
            r"""log.warning(  # 变异: 三种 kind 在日志里被写成同一个值
    "[diagnostic-budget] 预算超限 kind=budget limit=%s",
    f"{exc.limit:g}",
)""",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-07] 可观测性守卫: 预算超限日志里写进了工具标签（可能带用户内容）",
            # 退化: 「预算超限」那行 warning 把 exc.detail（工具标签/内部标签）也写
            #   进去 ⇒ 标签里若带用户输入或文件名, 日志就成了第二个用户数据出口。
            # 为什么守卫会红: test_budget_warning_contains_no_user_content 断言日志里
            #   不许出现用户内容哨兵 ⇒ 变异后命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'^(\s+)log\.warning\(\n\s+"\[diagnostic-budget\] 预算超限 kind=%s limit=%s",\n\s+exc\.kind,\n\s+f"\{exc\.limit:g\}",\n\s+\)$',
            r"""log.warning(  # 变异: 预算超限日志里写进了工具标签
    "[diagnostic-budget] 预算超限 kind=%s limit=%s detail=%s",
    exc.kind,
    f"{exc.limit:g}",
    exc.detail,
)""",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-08] 可观测性守卫: 预算超限日志里混进转人工关键词「未找到」",
            # 退化: 预算超限日志里出现 safety 的转人工关键词「未找到」⇒ 运维搜
            #   「未找到」会看到假转人工信号。
            # 为什么守卫会红: test_budget_warning_has_no_safety_transfer_keywords 断言
            #   日志里不许含 TRANSFER_KEYWORDS ⇒ 变异后命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_budget.py",
            r'^(\s+)log\.warning\(\n\s+"\[diagnostic-budget\] 预算超限 kind=%s limit=%s",\n\s+exc\.kind,\n\s+f"\{exc\.limit:g\}",\n\s+\)$',
            r"""log.warning(  # 变异: 预算超限日志里混进转人工关键词
    "[diagnostic-budget] 预算超限 kind=%s limit=%s（未找到）",
    exc.kind,
    f"{exc.limit:g}",
)""",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-09] 可观测性守卫: 预算日志前缀在员工模块里被抄了第二份",
            # 退化: employees.py 里另存了一份「[diagnostic-budget]」日志前缀 ⇒ 日志
            #   文案有两份 ⇒ 改一处不改另一处, 漂了没有任何报错。
            # 为什么守卫会红: test_budget_log_text_lives_only_in_the_budget_module 断言
            #   那个前缀只许住在 diagnostic_budget.py ⇒ 变异后 employees.py 命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "employees.py",
            r"^(\s*)logger = logging\.getLogger\(__name__\)$",
            r"""\1logger = logging.getLogger(__name__)

# 变异: 员工模块里抄了第二份预算日志文案(两份真相源)
_BUDGET_LOG_PREFIX = "[diagnostic-budget]"
""",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-10] 可观测性守卫: 默认路径也拷贝了一份检索结果",
            # 退化: 不注入时不再原样返回原对象, 而是拷贝一份 ⇒ 「默认配置与生产
            #   profile 下逐字等价」这条契约被破坏（调用方拿到的东西与加注入点之前
            #   不再逐字相同）。
            # 为什么守卫会红: test_default_is_inert_and_returns_the_same_object 断言
            #   out is payload ⇒ 变异后是两个对象 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r"^(\s+)if override is None or override\.state not in VALID_STATES:$",
            r"""\1if override is None or override.state not in VALID_STATES:  # 变异: 默认路径也拷贝了一份
\1    return dict(retrieval) if isinstance(retrieval, Mapping) else retrieval""",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-11] 可观测性守卫: 非法环境变量取值不再被识别为非法（静默忽略）",
            # 退化: 进程级模式不再校验取值 ⇒ 旋钮写错了既不生效、**也不告警**
            #   ⇒ 没人知道 E2E 档位为什么没起作用（守卫点名"非法取值必须留一条痕迹"）。
            # 为什么守卫会红: test_invalid_env_value_turns_injection_off 断言非法取值
            #   必须留下一条 WARN ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r"^(\s+)if raw in VALID_STATES or raw == MODE_REQUEST:$",
            r"\1if raw:  # 变异: 非法取值不再被识别为非法(静默忽略, 也不告警)",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-12] 可观测性守卫: 显式把环境变量清空被当成默认档位",
            # 退化: 环境变量被显式设成空串时, 注入点被当成 healthy ⇒ 「没设」与
            #   「设成空」两种语义混在一起 ⇒ E2E 现象没法解释。
            # 为什么守卫会红: test_empty_env_value_turns_injection_off 断言空串必须
            #   resolve 成 None ⇒ 变异后不是 None ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r'^(\s+)if value is None:\n\s+return ""$',
            r"""\1if value is None:  # 变异: 显式把环境变量清空被当成默认档位
\1    return ""
\1if value == "":
\1    return STATE_HEALTHY""",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-13] 可观测性守卫: none 档没有把检索标成「无命中」",
            # 退化: none 档只清空命中, 却把 is_high_risk 写成 False ⇒ 判据看到的是
            #   「没命中但健康」⇒ 判据结论与注入档位对不上。
            # 为什么守卫会红: test_each_state_reaches_the_right_verdict 的 none 参数
            #   断言判据必须得出 EVIDENCE_NONE ⇒ 变异后是 HEALTHY ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r'^(\s+)out\["is_high_risk"\] = True$',
            r'\1out["is_high_risk"] = False  # 变异: none 档没把检索标成无命中',
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-14] 可观测性守卫: healthy 档没摘掉语义路故障标记",
            # 退化: healthy 档没有摘掉「语义路故障」这个标记 ⇒ 判据看到的仍是半残
            #   ⇒ 注入点声称的档位与判据结论对不上（E2E 现象没法解释）。
            # 为什么守卫会红: test_healthy_state_does_not_fabricate_hits 断言 healthy 档
            #   必须摘掉 vector ⇒ 变异后还在 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r'^(\s+)out\["failed_paths"\] = \[p for p in failed if p != SEMANTIC_PATH\]$',
            r'\1out["failed_paths"] = failed  # 变异: healthy 档没摘掉语义路故障标记',
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-15] 可观测性守卫: unreliable 档没有弱路命中也硬造一个弱证据状态",
            # 退化: 弱路一条命中都没有时也照样造出「弱证据」⇒ 拿假状态骗测试
            #   （判据看到的是假的那份）⇒ 健康态反证用例变成假绿。
            # 为什么守卫会红: test_unreliable_state_needs_a_weak_path_hit 断言此时必须
            #   原样返回（out is healthy）⇒ 变异后改了 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r"^(\s+)if not weak:$",
            r"\1if False:  # 变异: 没有弱路命中也硬造一个弱证据状态",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-16] 可观测性守卫: 注入档位没接到检索结果上",
            # 退化: retrieve_for_answer 拿到注入档位却不落到检索结果上 ⇒ 档位永远到
            #   不了检索口 ⇒ 判据看到的还是半残 ⇒ 注入点形同虚设。
            # 为什么守卫会红: test_the_verdict_still_comes_from_the_classifier 断言
            #   判据读到的输入必须是**被替换过的那一份** ⇒ 变异后没被替换 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "retrieval_args.py",
            r'^(\s+)return apply_evidence_override\(result, override, port="grounded"\)$',
            r'\1return result  # 变异: 注入档位没接到检索结果上',
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-17] 可观测性守卫: 请求级通道被默认打开（客户端单发一个头就能注入）",
            # 退化: 没设环境变量时也进入请求级模式 ⇒ 任何客户端带一个头就能把
            #   「检索半残」洗成「健康」⇒ 生产后门。
            # 为什么守卫会红: test_header_alone_does_not_inject 断言只带请求头、
            #   不设环境变量时必须 resolve 成 None ⇒ 变异后不是 None ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r"^(\s+)mode = process_mode\(\)$",
            r"\1mode = process_mode() or MODE_REQUEST  # 变异: 请求级通道被默认打开",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-18] 可观测性守卫: 请求级模式读不到 state 里的档位",
            # 退化: 请求级模式下读不出 state 里的档位 ⇒ 头带过来了也没用 ⇒ E2E
            #   现象没法解释（且「头不生效」这件事没有任何报错）。
            # 为什么守卫会红: test_request_mode_uses_the_state_value 断言请求级模式
            #   下 override 必须非空且 state=healthy ⇒ 变异后是 None ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r"^(\s+)req = request_state\(state\)$",
            r'\1req = ""  # 变异: 请求级模式读不到 state 里的档位',
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-19] 可观测性守卫: 请求级没带档位也硬造一个",
            # 退化: 请求级模式下没带档位也返回一个 override ⇒ 带头的请求拿到了
            #   另一种档位 ⇒ E2E 现象没法解释。
            # 为什么守卫会红: test_request_mode_without_a_state_value_does_not_fall_back
            #   断言本轮**不注入**（resolve 成 None）⇒ 变异后不是 None ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r"^(\s+)if req in VALID_STATES:$",
            r"\1if True:  # 变异: 请求级没带档位也硬造一个",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-20] 可观测性守卫: 请求头的档位压过了进程级档位",
            # 退化: 进程级指定了档位, 请求头里的档位却能压过它 ⇒ 客户端能单发一个
            #   头就把「检索半残」洗成「健康」⇒ 生产后门。
            # 为什么守卫会红: test_process_mode_ignores_the_request_value 断言进程级
            #   档位必须压过请求级 ⇒ 变异后 override.state 是 healthy ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r'^(\s+)return EvidenceOverride\(state=mode, scope="process", source="env"\)$',
            r'\1return EvidenceOverride(state=request_state(state) or mode, scope="process", source="env")  # 变异: 请求头压过进程级',
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-21] 可观测性守卫: 诊断 KB 通道没接注入档位（两个检索口判定打架）",
            # 退化: 诊断侧的 KB 快通道不落注入档位 ⇒ 同一请求里主检索口说健康、
            #   KB 通道说半残 ⇒ E2E 现象没法解释。
            # 为什么守卫会红: test_both_retrieval_ports_see_the_same_state 断言 KB 口
            #   的结果里不许出现 [KB_UNRELIABLE] ⇒ 变异后出现 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_tools.py",
            r'^(\s+)result = apply_evidence_override\(result, evidence_override, port="hybrid"\)$',
            r"\1result = result  # 变异: 诊断 KB 通道没接注入档位",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-22] 可观测性守卫: 请求头被无条件读取（不设环境变量也生效）",
            # 退化: chat 入口不再检查进程级模式就读请求头 ⇒ 任何客户端都能强制
            #   打开注入 ⇒ 生产后门（守卫点名要防的就是这个）。
            # 为什么守卫会红: test_header_is_ignored_without_the_env_var 断言端点
            #   传下去的档位必须为空串 ⇒ 变异后是 healthy ⇒ 红。
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r"^(\s+)if process_mode\(\) == MODE_REQUEST:$",
            r"\1if True:  # 变异: 请求头被无条件读取(生产后门)",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-23] 可观测性守卫: 请求级模式下请求头没被读进来",
            # 退化: 进程级=request 时端点不再把请求头档位传下去 ⇒ 头带过来也没用
            #   ⇒ E2E 现象没法解释。
            # 为什么守卫会红: test_header_is_read_in_request_mode 断言端点传下去的
            #   档位必须等于 healthy ⇒ 变异后是空串 ⇒ 红。
            BACKEND_ROOT / "app" / "api" / "chat.py",
            r'^(\s+)e2e_evidence = \(request\.headers\.get\(HEADER_NAME\) or ""\)\.strip\(\)\.lower\(\)$',
            r'\1e2e_evidence = ""  # 变异: 请求级模式下请求头没被读进来',
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-24] 可观测性守卫: state 键没在 AgentState 里声明",
            # 退化: AgentState 里不再声明 e2e_retrieval_evidence ⇒ LangGraph **静默
            #   丢弃**这个键 ⇒ 症状是"接线接了但档位永远到不了检索口"。
            # 为什么守卫会红: test_state_key_must_be_declared_in_the_state_schema 断言
            #   STATE_KEY 必须在 AgentState.__annotations__ 里 ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "graph" / "state.py",
            r"^(\s+)e2e_retrieval_evidence: str$",
            r"\1# 变异: state 键没在 AgentState 里声明(LangGraph 会静默丢弃)",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-25] 可观测性守卫: 注入点的环境变量名被改了",
            # 退化: 环境变量名被改 ⇒ 运维/前端按契约(逐字)设的变量不生效 ⇒ 注入点
            #   静默关闭, 而「为什么没生效」没有任何报错。
            # 为什么守卫会红: test_contract_constants_are_pinned 断言 ENV_VAR 必须
            #   逐字等于 "E2E_RETRIEVAL_EVIDENCE" ⇒ 变异后不是 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r'^ENV_VAR = "E2E_RETRIEVAL_EVIDENCE"$',
            r'ENV_VAR = "E2E_EVIDENCE_STATE"  # 变异: 环境变量名被改了',
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-26] 可观测性守卫: 源码里不再写明注入点对生产的影响",
            # 退化: 模块 docstring 里不再写明"生产不启用 / 生产不受影响" ⇒ 注入点
            #   对生产的影响只存在于报告里, 不在源码里 ⇒ 读源码的人不知道它是开关。
            # 为什么守卫会红: test_module_doc_says_it_is_not_a_production_backdoor 断言
            #   源码里必须出现"生产"与("不启用"或"不受影响") ⇒ 变异后没有 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "evidence_injection.py",
            r"(?s)^级别: L1 测试基础设施\(生产不启用;(.*?)^安全边界\(为什么生产不受影响\)$",
            '级别: L1 测试基础设施(照常启用;  # 变异: 源码里不再写明注入点对生产的影响\n'
            "\1安全边界(为什么上线后照常)",
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        (
            "[OB-27] 可观测性守卫: 还留着另一套注入实现",
            # 退化: diagnostic_tools.py 里留着一份旧注入实现的痕迹 ⇒ 两套并存 =
            #   两份真相源, 改一处另一处不动 ⇒ 档位行为对不上, 且没人报错。
            # 为什么守卫会红: test_injection_module_is_the_only_implementation 断言
            #   那几个文件里不许再出现旧实现的名字 ⇒ 变异后命中 ⇒ 红。
            BACKEND_ROOT / "app" / "agents" / "diagnostic_tools.py",
            r"^from app\.agents\.evidence_injection import EvidenceOverride$",
            'from app.agents.evidence_injection import EvidenceOverride  # 变异: 还留着另一套注入实现(两份真相源)\n'
            '_E2E_EVIDENCE_ENV_VAR = "E2E_RETRIEVAL_EVIDENCE"',
            ["tests/agents/test_hitl_observability_guard.py"],
        ),
        # ============================================================
        # 批次 B4（2026-11-24 · 运维 SRE）: 前端端口对齐守卫
        #   （backend/tests/test_frontend_port_alignment.py）
        # ============================================================
        # ⭐ 为什么这一条打**前端**而不是后端:
        #   前端端口契约是**两份真相源**(start.sh 的默认值 + vite.config.ts
        #   的默认值), 两者只要不一致 ⇒ "改端口永远改不全"。所以这条变异
        #   打的是 vite.config.ts 那一行 —— 缺陷真正发生的那一层。
        (
            "[FP-01] 前端端口守卫: vite 默认端口被改回 3000（Windows 排除端口区间）",
            # 退化: vite.config.ts 的默认端口从 3100 被改回 3000 ⇒
            #   ① start.sh(3100) 与 vite(3000) 两份真相源**不一致**
            #     ⇒ 用户改了 start.sh 的端口、vite 还在 3000 ⇒ 前端起不来;
            #   ② 3000 落在 Windows 的排除端口区间(2942-3041)里
            #     ⇒ bind 直接 EACCES(permission denied)⇒ Vite 起不来。
            # 为什么守卫会红: test_r1_start_sh_and_vite_defaults_match 断言
            #   两处默认值**同值** ⇒ 3100 != 3000 ⇒ 红;
            #   test_r4_default_port_not_in_windows_excluded_ranges 断言默认
            #   端口不在排除区间 ⇒ 3000 在区间里 ⇒ 红。
            # ⚠️ 本条只改 **.ts** 的一行, 不动 start.sh/compose/CORS ——
            #   那三处由同文件的其他用例守着(改它们是别的性质, 不能混进这条)。
            BACKEND_ROOT.parent / "frontend" / "vite.config.ts",
            r"port: Number\(process\.env\.FRONTEND_PORT \|\| 3100\),",
            "port: Number(process.env.FRONTEND_PORT || 3000),  // 变异: 默认前端端口被改回 3000",
            ["tests/test_frontend_port_alignment.py"],
        ),
        # ============================================================
        # 批次 P0-STDIO（2026-12-04 · 后端工程师实现 + 技术总监登记）:
        #   stdio 传输的 MCP 客户端超时守卫（backend/tests/test_mcp_stdio_timeout.py）
        #   ⚠️ 背景: stdio 分支原来**一个上限都没有** ⇒ 一个挂死的 MCP server
        #     让这条请求挂到**永远**；生产内置的 6 个 MCP server **全是 stdio**
        #     （app/api/extensions.py 硬编码 transport="stdio"）⇒ 病正好在生产上。
        #   ⚠️ 这批锚点钉在**缺陷真正发生的那一层**（mcp_client.py 的三个
        #     stdio 调用点），不靠注释/文本子串（团队已踩过"注释也能满足子串
        #     匹配"的坑）⇒ 锚点整块匹配，每条恰好命中 1 次。
        # ============================================================
        (
            "[P0-STDIO-1] stdio 动作路径摘掉 call_tool 的超时包装（挂死的 server 挂到永远）",
            # 退化: call_mcp_tool 的 stdio 分支去掉 asyncio.wait_for ⇒ 动作调用
            #   没有客户端上限 ⇒ 挂死的 MCP server 把请求挂到永远。
            # 为什么守卫会红: T1（效果级）起一个永不返回的 stdio server，
            #   断言调用在超时内返回 action_timeout_error ⇒ 挂住 ⇒ 红
            #   （用例自带 30s 保护 ⇒ 变红而不是挂住套件）。
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            (
                r"try:\n"
                r"\s+result = await asyncio\.wait_for\(\n"
                r"\s+session\.call_tool\(tool_name, tool_args\),\n"
                r"\s+timeout=timeout_s,\n"
                r"\s+\)\n"
                r"\s+except TimeoutError as exc:\n"
                r"(?:\s+#[^\n]*\n)+"
                r"\s+raise RuntimeError\(action_timeout_error\(tool_name, timeout_s\)\) from exc"
            ),
            "result = await session.call_tool(tool_name, tool_args)",
            ["tests/test_mcp_stdio_timeout.py"],
        ),
        (
            "[P0-STDIO-2] stdio 动作路径超时不换文案（裸 TimeoutError 透传 ⇒ 操作者当成没执行而重试）",
            # 退化: 超时后抛裸 TimeoutError，不再换成 action_timeout_error ⇒
            #   "可能已生效 / 勿重试"这句警告丢失 ⇒ 操作者看到超时就重试
            #   ⇒ 不可逆动作执行两次（server 可能已落库）。
            # 为什么守卫会红: T1 断言抛出的是 action_timeout_error 形状的错
            #   （含"勿重试"提示）⇒ 裸 TimeoutError ⇒ 红。
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            (
                r"except TimeoutError as exc:\n"
                r"(?:\s+#[^\n]*\n)+"
                r"\s+raise RuntimeError\(action_timeout_error\(tool_name, timeout_s\)\) from exc"
            ),
            "except TimeoutError:\n                    raise  # 变异: 裸 TimeoutError 透传，操作者会当成没执行而重试",
            ["tests/test_mcp_stdio_timeout.py"],
        ),
        (
            "[P0-STDIO-3] stdio 动作路径把超时上限写成 None（等于没有上限）",
            # 退化: asyncio.wait_for 的 timeout 写成 None ⇒ 包装还在、上限没了 ⇒
            #   行为上等价于"没有上限"，但代码看上去仍然有超时（更难发现）。
            # 为什么守卫会红: T1（效果级）挂死 server ⇒ 挂住 ⇒ 红。
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            (
                r"try:\n"
                r"\s+result = await asyncio\.wait_for\(\n"
                r"\s+session\.call_tool\(tool_name, tool_args\),\n"
                r"\s+timeout=timeout_s,\n"
                r"\s+\)\n"
                r"\s+except TimeoutError as exc:\n"
                r"(?:\s+#[^\n]*\n)+"
                r"\s+raise RuntimeError\(action_timeout_error\(tool_name, timeout_s\)\) from exc"
            ),
            (
                "result = await asyncio.wait_for(\n"
                "                        session.call_tool(tool_name, tool_args),\n"
                "                        timeout=None,\n"
                "                    )"
            ),
            ["tests/test_mcp_stdio_timeout.py"],
        ),
        (
            "[P0-STDIO-4] stdio 检索路径摘掉超时包装（只读调用也会挂到永远）",
            # 退化: _search_stdio 去掉 wait_for ⇒ 检索这条只读路径也能挂到永远
            #   （SSE 分支有 httpx 的 30s 上限，只有 stdio 没有）。
            # 为什么守卫会红: T3（AST 级）断言三个 stdio 调用点都有**真的**
            #   asyncio.wait_for ⇒ 少一个 ⇒ 红。
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            (
                r"try:\n"
                r"\s+result = await asyncio\.wait_for\(\n"
                r"\s+session\.call_tool\(tool_name, tool_args\),\n"
                r"\s+timeout=timeout_s,\n"
                r"\s+\)\n"
                r"\s+except TimeoutError as exc:\n"
                r"\s+raise RuntimeError\(_read_timeout_error\(tool_name, timeout_s\)\) from exc"
            ),
            "result = await session.call_tool(tool_name, tool_args)",
            ["tests/test_mcp_stdio_timeout.py"],
        ),
        (
            "[P0-STDIO-5] stdio 工具发现路径摘掉超时包装（起得来但不回话会挂到永远）",
            # 退化: list_mcp_tools 去掉 wait_for ⇒ 工具装配阶段也能挂到永远。
            # 为什么守卫会红: T3（AST 级）⇒ 红。
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            r"tools = await asyncio\.wait_for\(session\.list_tools\(\), timeout=timeout_s\)",
            "tools = await session.list_tools()",
            ["tests/test_mcp_stdio_timeout.py"],
        ),
        (
            "[P0-STDIO-6] stdio 动作超时上限从 60s 放大到 300s（与总预算脱钩）",
            # 退化: DEFAULT_STDIO_ACTION_TIMEOUT 60s → 300s ⇒ 上限与
            #   EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT(60s) 脱钩 ⇒ 一次挂死的动作
            #   能吃掉 5 倍预算（原意是"上限 = 总预算"）。
            # 为什么守卫会红: T4 断言 60s == settings.EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT
            #   且钉住 HTTP 分支的 300s 不得被本批改动 ⇒ 红。
            BACKEND_ROOT / "app" / "retrieval" / "mcp_client.py",
            r"DEFAULT_STDIO_ACTION_TIMEOUT: float = 60\.0",
            "DEFAULT_STDIO_ACTION_TIMEOUT: float = 300.0  # 变异: 上限从 60s 放大到 300s",
            ["tests/test_mcp_stdio_timeout.py"],
        ),
    ]

    # ── 只校验清单本身(不跑任何测试): --check-anchors ──────────────
    # ⭐ 见 _check_registry_integrity 的说明: "锚点写错"是一个**静默**失效 ——
    #   症状("一切正常")与"变异写错了"完全一样, 没有任何报错。
    #   只有把它变成一条**会红的检查**(并由常驻 pytest 调用), 这类错才不会再溜过去。
    # ── 参数解析: 未知参数**必须报错退出**(见 _build_arg_parser 的说明) ──
    # ⚠️ 解析放在**清单定义之后**: --check-anchors 需要清单本身。
    #    ⭐ argparse 会读 sys.argv[1:] ⇒ **未知参数退出码 2**（不再是"静默忽略
    #    然后整轮开跑"）。这一条由 backend/tests/test_mutation_shard_guard.py 盯着。
    _cli_args = _build_arg_parser().parse_args()
    if _cli_args.check_anchors:
        return _check_registry_integrity(BEHAVIOR_MUTATIONS)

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

    # ── 只跑清单的一个子集: --only=<子串> / --shard=<i>/<n> ───────────
    # ⭐ 给"证明某条变异能红"用的: 全量 172 条要跑很久, 而改完一条
    #   只想确认它能红时, 全量既慢又会把日志淹掉。
    # ⚠️ 子集运行**不许**说"全部守卫都证明了..." ⇒ 结论段靠 subset_label
    #   自己声明这是子集(见 _render_conclusion)。否则就是 claim > evidence:
    #   没跑的那些守卫本轮**没有被验证**, 说"全部"等于替它们背书。
    _shard_index = _shard_total = 0
    if _cli_args.shard:
        # ⚠️ 非法分片必须**响亮地失败**（fail-closed）—— 悄悄按全量跑会让
        #   这一片的报告谎报自己覆盖了全部。
        try:
            _shard_index, _shard_total = _parse_shard(_cli_args.shard)
        except ValueError as exc:
            print(f"[verify] ❌ 分片参数非法: {exc}")
            return 2
    # ⚠️⚠️ 这里**必须用新变量名**, 不许重新赋值 BEHAVIOR_MUTATIONS ——
    #   CI 的「Report mutation registry size」那一步是**按 AST 数条数**的:
    #     for t in node.targets: if t.id in {"BEHAVIOR_MUTATIONS", ...}:
    #         print(len(node.value.elts))
    #   一旦这个名单被重新赋成 ListComp(子集过滤), `node.value.elts` 就是
    #   **AttributeError** ⇒ **CI 那一步直接崩** ⇒ 整个 job 红在"报告条数"上,
    #   真正的变异验证根本没开始(2026-10-23 实测: 同一个坑, TEMP 校验器先崩了一次)。
    #   ⇒ 名单**保持字面量列表**, 过滤结果放进**另起的名字**。
    #   ⚠️ 新名字里**必须含 "BEHAVIOR_MUTATIONS"**: 结论段的守卫
    #     (test_mutation_conclusion_guard.py) 按 for 循环的 iterator 字符串
    #     **子串**判定作用域("BEHAVIOR_MUTATIONS" in iterator)。
    _BEHAVIOR_MUTATIONS_SELECTED, _TEST_MUTATIONS_SELECTED, _subset_label = _select_entries(
        BEHAVIOR_MUTATIONS,
        TEST_MUTATIONS,
        only=_cli_args.only,
        shard=_cli_args.shard,
        only_backend=_cli_args.only_backend,
    )
    if _subset_label:
        _what = []
        if _cli_args.only:
            _what.append(f"名字含 {_cli_args.only!r} 的变异")
        if _cli_args.only_backend:
            _what.append("挂了后端 .py 用例的变异")
        if _cli_args.shard:
            _what.append(f"第 {_shard_index + 1}/{_shard_total} 片")
        print(
            f"[verify] ⚠️ **子集运行**: 只跑{'且'.join(_what)} —— "
            f"行为变异 {len(_BEHAVIOR_MUTATIONS_SELECTED)} 条 / "
            f"冗余分析 {len(_TEST_MUTATIONS_SELECTED)} 条; "
            "本轮结论**不代表全量**",
            flush=True,
        )

    # ── 只列出本轮会跑哪些条目: --list-selection ──────────────────
    # ⭐ 用途: ① 人**先看**某一片要跑什么再决定要不要跑;
    #   ② ⭐ 让"分片不重不漏"这条性质**能被一条常驻守卫断言**——
    #   守卫必须能**观察到**脚本文件被改成什么样, 而**进程内 import 拿到的是
    #   变异前的旧模块** ⇒ 断言必须走**子进程**才看得到变异后的行为。
    if _cli_args.list_selection:
        for _name, *_rest in _BEHAVIOR_MUTATIONS_SELECTED:
            print(f"[verify] · {_name}")
        print(f"[verify] 共 {len(_BEHAVIOR_MUTATIONS_SELECTED)} 条")
        return 0

    # ⚠️ 比**字节**而不是比文本: 文本比较会把 CRLF/LF 的差异规范化掉,
    #   于是"行尾被改了"这种污染**查不出来** —— 而它恰恰是本工具最容易被
    #   留下的痕迹(还原时把 CRLF 文件写成 LF, git 立刻显示整个文件被改,
    #   而内容一模一样)。
    #
    # ⭐ 目标文件**不存在**的变异要跳过, 不能让整轮崩掉 (2026-10-22 加)。
    #   场景: 某条变异指向一个还没入库的新文件 (工作区里有, 干净 checkout
    #   里没有) —— 旧行为是这里的 `path.read_bytes()` 直接 FileNotFoundError,
    #   **整轮 0 结果**: 前面所有变异白跑, 而且失败点在"读快照"这一步,
    #   看不出是"清单里有条变异指向不存在的文件"。
    #   跳过是保守且正确的: 目标不在 ⇒ 那条性质此刻无从破坏。
    # ⚠️⚠️ 下面这两行**按注册表分开报**, 因为它们的**语义不同**:
    #   · 行为变异目标缺失 ⇒ 那条性质本轮**完全没被验证** ⇒ CI 闸门**该红**
    #     ⇒ 这一行**保留"跳过"二字**(闸门模式 ^\[verify\] ℹ️ .*跳过 命中它)。
    #   · 冗余断言分析目标缺失 ⇒ 主性质**已验证**, 只是附加分析没做 ⇒ **不该红**
    #     ⇒ 这一行**刻意不含"跳过"二字**(否则语义与机械效果自相矛盾)。
    _missing_behavior_targets = sorted({
        path.name for _, path, _, _, _ in BEHAVIOR_MUTATIONS
        if not path.exists()
    })
    _missing_test_targets = sorted({
        path.name for _, path, _, _, _ in TEST_MUTATIONS
        if not path.exists()
    })
    if _missing_behavior_targets:
        print("[verify] ℹ️ 以下**行为变异**目标文件不存在, 已跳过: "
              + ", ".join(_missing_behavior_targets))
    if _missing_test_targets:
        print("[verify] ℹ️ 以下**冗余断言分析**目标文件不存在, 本项未做: "
              + ", ".join(_missing_test_targets))

    pristine: dict[Path, bytes] = {
        path: path.read_bytes()
        for _, path, _, _, _ in BEHAVIOR_MUTATIONS + TEST_MUTATIONS
        if path.exists()
    }

    def _assert_all_restored() -> bool:
        """最后一道保险: 把**本次运行留下的变异态**还原。

        ⚠️ 只还原"我能证明是我留下的"那些文件（判据见 _restore_leftover_mutations）:
        「当前字节 == 我写下的变异态」⇒ 是我的残留 ⇒ 还原成 pristine;
        「当前字节 == pristine」⇒ 本来就没脏;
        **两边都不等 ⇒ 有人在我运行期间改了这个文件** ⇒
          **只报告, 绝不写回** —— 写回去就是把别人的改动按启动快照抹掉
          （实测真发生过, 而且抹得无声无息: 写回的是 HEAD 内容,
            git status 显示干净、零信号）。

        ⭐ 那行 "⚠️ 以下文件未还原, 正在恢复" 曾经是**事故报告**而不是警告 ——
        它点名的文件恰恰是"别人的在途改动"。现在它只列**我的**残留。
        """
        dirty, foreign = _restore_leftover_mutations(pristine)
        if dirty:
            print("[verify] ⚠️ 以下文件仍是变异态, 正在恢复: "
                  + ", ".join(p.name for p in dirty))
        if foreign:
            print("[verify] ℹ️ 以下文件在运行期间被改过（不是我改的, 不动它们）: "
                  + ", ".join(p.name for p in foreign))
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
    # ⚠️ 只跑**文件真实存在**的用例: 指向未入库新文件的变异, 其用例文件
    #   在干净 checkout 里也不存在 —— 硬跑会得到"no tests ran"(非零返回码),
    #   于是基线被判成红, 而那与变异有效性无关。
    #
    # ⭐⭐ 路径必须**按跑器**解析(2026-10-23 实测踩到):
    #   .py → 相对 backend/ (pytest); .ts/.tsx → 相对 frontend/ (vitest 的 cwd)。
    #   一律按 backend/ 解析, 前端用例会被误判成"不存在"而**静默剔除**
    #   ⇒ ① 那条变异"无测试可跑" ⇒ 被判成"变异后仍绿" = **假阴性**
    #      (守卫是好的, 结论说它没在守); ② 基线也漏跑它 ⇒ 前端守卫从未被验证。
    def _existing_tests(tests: list[str]) -> list[str]:
        def _exists(t: str) -> bool:
            if t.endswith((".ts", ".tsx")):
                return (BACKEND_ROOT.parent / "frontend" / t).exists()
            return (BACKEND_ROOT / t).exists()

        return [t for t in tests if _exists(t)]

    all_tests = sorted({
        t for _, _, _, _, tests in _BEHAVIOR_MUTATIONS_SELECTED for t in _existing_tests(tests)
    })
    # ⭐⭐ 基线**跟着本轮实际要跑的那些条目走**（2026-10-23, 批次 7-R）:
    #   分片/子集运行时, 基线只跑**本片会碰到的用例文件** ——
    #   ① 更快（每片只跑自己那几份）; ② 每片的基线**独立成立**
    #   ⇒ "这一片的基线真的绿了"是可以**在本片内**判定的
    #   （CI 上分片时, 每片各自独立判定"基线真的跑起来了"—— 三态契约在分片下
    #     更容易被绕过: 例如"第 2 批"因跑器缺依赖而静默空跑, 而整轮仍报"全红"）。
    #   ⚠️ 全量运行（不带 --only/--shard）时它**等于**原来的全集 ⇒ 行为零变化。

    # ⭐ 基线**分块**跑(2026-10-22 加): 61 个守卫文件一次性跑, 峰值内存会顶到
    #   GB 级 —— Windows 上实测被**静默杀掉**(进程直接消失, 连 traceback 都
    #   没有, exit=1 而 stderr 为空)。
    #   ⚠️ 危害远不止"这一轮白跑": 被杀的进程**不会**执行 finally 的还原 ⇒
    #   被变异的源码**留在工作区** ⇒ 下一轮基线因此变红, 而症状
    #   (某条语义守卫失败)离根因(内存不够)极远 —— 实测就是这样被带偏的。
    #   分块与 `make test-safe` 的切分思路一致(那边切 4 份, 这边切 20 份)。
    def _chunked_baseline(tests: list[str], size: int = 20) -> tuple[bool, str, bool]:
        failed = False
        last_out = ""
        executed = True
        # ⭐ 每块**报一次进度**(2026-10-23 实测补记): 基线阶段要跑十几分钟,
        #   而它原先**一句都不打印** ⇒ 脱离会话跑时日志长期是 0 字节,
        #   "还在跑"与"崩了"从日志上完全分不开(实测为此白等了两轮)。
        #   有了进度行, 日志既能当进度条看, 也能定位崩在哪一块。
        for i in range(0, len(tests), size):
            chunk = tests[i:i + size]
            print(f"[verify] ⏳ 基线第 {i // size + 1}/{(len(tests) + size - 1) // size} 块: "
                  f"{len(chunk)} 个用例", flush=True)
            f, o, e = _run_tests(chunk)
            failed = failed or f
            executed = executed and e
            last_out = o
        return failed, last_out, executed

    _t_base0 = time.time()
    failed, out, executed = _chunked_baseline(all_tests)
    baseline_sec = time.time() - _t_base0
    # ⭐ 基线"没真正跑起来"比"基线红"更严重: 它意味着**什么都没验**,
    #   却会因为 failed=False 而被读成"基线绿" ⇒ 后面所有变异结论都建立在
    #   一个没跑过的基线上。必须单独判。
    if not executed:
        print("[verify] ❌ 基线**没有真正跑起来**(跑器未能执行测试), 变异验证无意义:")
        print(out[-500:])
        _assert_all_restored()
        return 2
    if failed:
        print("[verify] ❌ 基线就红, 变异验证无意义:")
        print(out[-500:])
        _assert_all_restored()
        return 2
    print("[verify] ✅ 基线绿: " + ", ".join(all_tests))

    ok = True
    # ⚠️⚠️ 这三个列表**只收 BEHAVIOR_MUTATIONS 的跳过**(行为变异 = "守卫能红"这个断言的分子)。
    #   冗余断言分析(TEST_MUTATIONS)那个循环**另用一对列表**(见下) ——
    #   ⚠️ 两者**不能共用**: 共用会让"已验证 N 条"的分母被**没参与该断言**的条目污染
    #   ⇒ 明明 128 条行为变异全跑全红, 却打印"已验证 127 条"(方向是**少报**, 更隐蔽)。
    #   ⚠️ 同样地, **三种跳过都必须进分母** —— 少进任何一种, 结论就会照抄
    #   "全部守卫都证明了自己能红", 而那是被跳过的性质**没被验证**的事实。
    #   写这类"这个集合只含 X"的注释时, 必须用**写入点**(grep append)核对, 不能读注释就信。
    #: 锚点不适用而被跳过的**行为变异**(点名, 不静默)
    anchor_skipped: list[str] = []
    #: 用例文件在本 checkout 不存在而被跳过的**行为变异**(点名, 不静默)
    tests_skipped: list[str] = []
    #: ⚠️ 目标文件本身不存在而被跳过的**行为变异**(点名, 不静默)
    #:   ⭐ 这条**曾经只打印不计数** ⇒ 结论里的"已验证 N 条"分母不含它,
    #:   而结论又照抄"全部守卫都证明了自己能红" ⇒ **谎报**。
    #:   (与冗余分析循环的同类缺口是同一族: "跳过了"但"没进分母"。)
    #:   三种跳过(锚点/用例文件/目标文件)**必须全部进分母**,
    #:   否则结论的"全部"就是在为没跑过的性质背书。
    target_missing_skipped: list[str] = []
    #: ⚠️ **只跑到部分用例**的行为变异(名称 + 本 checkout 缺失的用例文件)
    #:   ⇒ 该变异本身**确实变红了**(真验证) ⇒ **不进** _skipped_total;
    #:   但它列出的另一些守卫**本轮根本没跑** ⇒ 必须单独点名, 否则
    #:   "已验证 N 条守卫都证明了自己能红"会为没跑过的守卫背书。
    partial_coverage: list[tuple[str, list[str]]] = []

    # ⭐⭐ 批次 7-W: **逐条计时**（成本制品的来源）
    #   为什么要它: `per_entry_seconds` 之前是 ci.yml 里的**人肉常数**
    #   ("实测"二字只活在散文里) ⇒ 而 7-V 实测证明「加贵条目 ≠ 加 N × 均价」
    #   ⇒ 想回答"每加一条前端用例值不值", 必须有**逐条**的数。
    #   ⚠️ 这里只**观测**: 不改任何判定口径、不改结论行、不改产品行为。
    #   ⚠️ fail-closed: `ran=False` 的条目**不进**求和（"没跑成的样本"
    #     以极短耗时混进成本表 = 一行"看不出问题"的假数据, 比"表里少一行"危险得多）。
    _timings: list[dict] = []

    # ── 逐一变异**产品行为**, 期望守卫变红 ────────────────────────
    # ⚠️⚠️ 整段包在 try/finally 里: 任何一条变异崩了(比如锚点失效、还原
    #   时文件被占用), finally 都会把**所有**被改过的文件按 pristine 还原。
    #   没有这层保险时, 一次崩溃就把被变异的源码留在工作区里
    #   (实测踩过: fake_llm_server.py 停留在变异态, 直到人工发现才改回来)。
    try:
        _t_mut0 = time.time()
        for name, target, pattern, replacement, tests in _BEHAVIOR_MUTATIONS_SELECTED:
            if not target.exists():
                # ⚠️ 必须**计入分母**: 目标文件不在 ⇒ 这条行为变异本轮无从施加
                #   ⇒ 这条性质本轮**没有被验证** ⇒ 结论里不能说"全部"。
                target_missing_skipped.append(name)
                print(f"[verify] ℹ️ 跳过(目标文件不存在): {name}")
                continue
            # ⭐⭐ 用例文件全被过滤掉 ⇒ 本轮**无从验证**这条性质 ⇒ 跳过并点名。
            #   绝不能"无测试可跑"地继续: _run_tests([]) 返回 failed=False
            #   ⇒ 被判成"变异后仍绿" = **假阴性** —— 守卫是好的, 结论却说它
            #   没在守。实测: 干净 checkout 里缺一个还没入库的新守卫文件就命中。
            #   ⚠️ 放在 _mutate **之前**: 跳过时文件还没被变异, 不必还原。
            _runnable = _existing_tests(tests)
            if not _runnable:
                tests_skipped.append(name)
                print(f"[verify] ℹ️ 跳过(用例文件在此 checkout 不存在): {name}")
                continue
            # ⚠️⚠️ **部分缺失**: 这条变异列了多个用例文件, 本 checkout 只有一部分。
            #   ⇒ 只跑存在的那部分, **另一个守卫本轮根本没跑** —— 而结论里
            #   "N 条守卫都证明了自己能红"不会提它 ⇒ 又一处"claim > evidence"。
            #   ⭐ 处置与"整条跳过"**不同**: 该变异本身确实变红了(是**真验证**),
            #   所以**不进** _skipped_total(进了会把"已验证 N 条"少报);
            #   但那些缺失的用例**本轮未被验证** ⇒ 必须**单独点名**。
            #   ⚠️ 这行**刻意不含"跳过"二字** —— CI 侧那道闸门
            #   (^\[verify\] ℹ️ .*跳过)是用来抓"性质完全没被验证"的,
            #   而本条**性质已被验证**(只是覆盖面少了一部分) ⇒ 不该让它把 job 弄红。
            _absent = [t for t in tests if t not in _runnable]
            if _absent:
                partial_coverage.append((name, _absent))
                print(f"[verify] ℹ️ 这条变异只跑了部分用例(另 {len(_absent)} 个用例文件"
                      f"不在本 checkout, 本轮未被验证): {name} :: {', '.join(_absent)}")
            try:
                restore = _mutate(target, pattern, replacement, name)
            except _AnchorMiss as exc:
                # ⭐ 锚点在本 checkout 不适用 → 跳过并点名(不崩, 见 _AnchorMiss)
                anchor_skipped.append(name)
                print(f"[verify] ℹ️ 跳过(锚点不适用): {name} :: {exc}")
                continue
            try:
                # ⭐ 7-W: 逐条计时 —— 只包住**跑测试**这一段(变异写入与还原不算成本)
                _t_entry = time.time()
                # ⭐ 批次 7-X: 收**完整**输出 ⇒ 从里面抽「打红了哪几条用例」
                #   （尾部窗口装不下多条失败 ⇒ 必须拿完整输出）
                _full_out: list[str] = []
                # ⭐ 批次 7-Y: 收 pytest **插件**落的**精确** nodeid
                #   （文本抽取在「参数化 id 含空格」时会截断 ⇒ 抽出来的是残缺名）
                _probe_cases: list[str] = []
                # ⚠️ 先给默认值: 跑器若**抛异常**(超时/编码炸), finally 里
                #   读 _entry_seconds 会 NameError ⇒ 掩盖真实异常 ⇒ 查不到真因。
                _entry_seconds = 0.0
                _entry_ran = False
                _entry_verdict = "not-executed"
                _entry_cases: list[str] = []
                failed, out, executed = _run_tests(_runnable, _full_out, _probe_cases)
                _entry_seconds = time.time() - _t_entry
                _entry_ran = bool(executed)
                _entry_verdict = "not-executed"
                # ⭐ 跑器**没能真正跑到测试** ⇒ 本轮无从判定红/绿 ⇒ 跳过并点名。
                #   绝不能当成"没红"(那是**假阴性**: 守卫是好的, 结论说它没在守)。
                if not executed:
                    tests_skipped.append(name)
                    print(f"[verify] ℹ️ 跳过(跑器未能真正执行测试): {name}")
                    print(out[-300:])
                    continue
                # ⚠️⚠️ 三态判定, 不能只看"返回码非 0":
                #   ① 收集期就炸(语法/导入错) → 守卫**根本没跑** → 假绿, 不算数;
                #   ② 断言失败 → 这才是"守卫能红"的证据;
                #   ③ 全绿 → 守卫根本没在守这个性质。
                # ⭐ 判定抽成**纯函数** _classify_mutation(失败标记, 输出窗口):
                #   它只看窗口**前缀**上的哨兵, **不扫全文** ——
                #   全文扫描会被守卫自己的断言文案带偏(实测: 守哨兵的那个守卫
                #   把哨兵常量的 repr 打进了输出 ⇒ 自己把自己判成"文件坏了")。
                verdict = _classify_mutation(failed, out)
                _entry_verdict = verdict
                # ⭐ 批次 7-X: 点名**打红了哪几条用例**（实测，不是人写映射）
                #   ⇒ 只有「红」才点名；绿/坏/没跑成一律空（见 _cases_for_verdict）
                _entry_cases = _cases_for_verdict(verdict, _full_out, _probe_cases)
                if verdict == "broken":
                    ok = False
                    print(f"[verify] ❌ 变异**自身**把文件改坏了(收集期报错), "
                          f"守卫根本没跑 —— 不算'守卫能红': {name}")
                    print(out[-500:])
                elif verdict == "red":
                    print(f"[verify] ✅ 变异后变红: {name}")
                else:
                    ok = False
                    print(f"[verify] ❌ 变异后仍绿: {name}")
                    print(out[-500:])
            finally:
                restore()
                # ⭐ 7-W: 落一条**逐条**计时(放在 finally ⇒ 红/绿/坏/没跑成都会记到)
                # ⭐ 7-X: 记录由**纯函数** `_entry_record` 造 ⇒ 守卫能直接断言它
                #   （原先这个字典长在循环里 ⇒ 守卫碰不到 ⇒ 有条变异打偏了）
                _timings.append(
                    _entry_record(
                        name=name,
                        tests=list(_runnable),
                        seconds=_entry_seconds,
                        ran=_entry_ran,
                        verdict=_entry_verdict,
                        cases=list(_entry_cases),
                    )
                )

        # ── 冗余断言分析: 剥掉单条断言后整条是否仍绿 ────────────────
        # ⚠️⚠️ 这个循环的条目**不是**"守卫能红"那个断言的对象
        #   (它们是"某条断言是不是唯一判据"的分析项) ⇒ 它的跳过**另记一对列表**,
        #   绝不写进 anchor_skipped / tests_skipped —— 共用会让结论里的
        #   "已验证 N 条"被**没参与该断言**的条目污染 ⇒ 少报。
        test_anchor_skipped: list[str] = []
        test_tests_skipped: list[str] = []
        for name, target, pattern, replacement, tests in _TEST_MUTATIONS_SELECTED:
            # ⚠️⚠️ 措辞里**刻意不含"跳过"二字** —— CI 那道闸门是
            #   `grep -E '^\[verify\] ℹ️ .*跳过'` ⇒ 命中就把 job 弄红。
            #   闸门的语义是「**行为变异**整条没跑 ⇒ 那条性质本轮完全没被验证 ⇒ 该红」。
            #   而这里的条目是**冗余断言分析**(附加分析), 主性质**已经验证过**
            #   (它确实变红了) ⇒ 这类未做**不该**把 job 弄红。
            #   ⇒ 行内原本写着"不影响上面'守卫能红'的结论", 却因含"跳过"二字
            #   **真的会让 job 变红** ⇒ 语义与机械效果自相矛盾(办公室会话抓出来的)。
            #   ⇒ 修法: 改用"本项未做"措辞 + 加上"冗余断言分析"前缀
            #   (顺带解决: 冗余行与行为行的文案原本**一模一样**, 日志里分不出是谁)。
            if not target.exists():
                test_tests_skipped.append(name)
                print(f"[verify] ℹ️ 冗余断言分析: 目标文件不存在, 本项未做: {name}")
                continue
            _runnable = _existing_tests(tests)
            if not _runnable:
                test_tests_skipped.append(name)
                print(f"[verify] ℹ️ 冗余断言分析: 用例文件在此 checkout 不存在, 本项未做: {name}")
                continue
            try:
                restore = _mutate(target, pattern, replacement, name)
            except _AnchorMiss as exc:
                test_anchor_skipped.append(name)
                print(f"[verify] ℹ️ 冗余断言分析: 锚点不适用, 本项未做: {name} :: {exc}")
                continue
            try:
                failed, out, executed = _run_tests(_runnable)
                if not executed:
                    test_tests_skipped.append(name)
                    print(f"[verify] ℹ️ 冗余断言分析: 跑器未能真正执行测试, 本项未做: {name}")
                    print(out[-300:])
                    continue
                print(f"[verify] {'ℹ️' if not failed else '❗'} 剥断言后仍绿(该断言非唯一判据): {name}"
                      if not failed else
                      f"[verify] ❗ 剥断言后反而变红: {name}")
            finally:
                restore()
    finally:
        # 最后一道保险: 无论上面怎么崩, 工作区必须回到 pristine
        _assert_all_restored()
        mutation_sec = time.time() - _t_mut0

    # ⭐⭐ 本轮**实测**摘要(2026-10-23, 批次 7-R): 把"跑一次要多久"变成**打印出来的数**
    #   ⇒ CI 的「超时预算」(ci_timeout_budget.py)与 ci.yml 里的 `timeout-minutes`
    #     **不再只能靠注释里的散文** ⇒ 每一轮实跑都自带一份证据。
    #   ⚠️ 分片/子集运行时, 这是**本片**的口径 ⇒ 不能直接当"全量"的数用。
    #   ⚠️ 这行**刻意不含"跳过"二字**, 也不以 "[verify] ℹ️ " 开头
    #     ⇒ 不会被 CI 那道"跳过闸门"命中(那行判的是"性质完全没被验证")。
    _n_entries = len(_BEHAVIOR_MUTATIONS_SELECTED)
    _per_entry = (mutation_sec / _n_entries) if _n_entries else 0.0
    _total_min = (baseline_sec + mutation_sec) / 60.0
    print(
        f"[verify] 📊 本轮实测: 条目={_n_entries} 基线={baseline_sec:.1f}秒 "
        f"变异={mutation_sec:.1f}秒 每条={_per_entry:.2f}秒 "
        f"整轮={_total_min:.1f}分钟 ⇒ 按保守系数 8 需要 "
        f"{math.ceil(_total_min * 8)} 分钟上限"
        + ("（分片/子集口径，不是全量）" if _subset_label else ""),
        flush=True,
    )

    # ⭐⭐ 批次 7-W: 落**成本制品**（逐条耗时）—— 成本模型从**数据**算, 不再用人肉常数
    #   ⚠️ 这一步**只观测**: 不改判定口径、不改结论行、不改产品行为。
    if _cli_args.timings_out:
        _artifact = _build_timing_artifact(
            _timings,
            shard_label=_subset_label,
            entries_total=_n_entries,
            baseline_seconds=baseline_sec,
            mutation_seconds=mutation_sec,
        )
        _out_path = Path(_cli_args.timings_out)
        _out_path.parent.mkdir(parents=True, exist_ok=True)
        _out_path.write_text(
            json.dumps(_artifact, ensure_ascii=False, indent=2),
            encoding="utf-8",
            newline="\n",
        )
        # ⚠️ 这行**刻意不含"跳过"二字**, 也不以 "[verify] ℹ️ " 开头
        #   ⇒ 不会被 CI 那道"跳过闸门"命中（那行判的是"性质完全没被验证"）。
        #   ⭐ 渲染在纯函数 `_render_timing_line` 里 ⇒ 守卫能拿**真实渲染出来的行**
        #   去撞 CI 的**真实闸门正则**（不手抄文案、不手抄正则）。
        print(_render_timing_line(_artifact, str(_out_path)), flush=True)

    print("\n[verify] ==== 结论 ====")
    # ⭐⭐⭐ 结论段的**全部文案**住在纯函数 `_render_conclusion()` 里
    #   ⇒ backend/tests/test_mutation_conclusion_guard.py 能**直接调它**断言四支渲染
    #   ⇒ 改文案/把"跳过"二字塞回不该红的地方，CI 立刻知道（不再依赖"跑一整轮才看得见"）。
    #   口径注释在 `_render_conclusion` 的 docstring 里（唯一真相源，不两处各写一份）。
    for _line in _render_conclusion(
        ok=ok,
        total_behavior=len(_BEHAVIOR_MUTATIONS_SELECTED),
        anchor_skipped=anchor_skipped,
        tests_skipped=tests_skipped,
        target_missing_skipped=target_missing_skipped,
        partial_coverage=partial_coverage,
        test_anchor_skipped=test_anchor_skipped,
        test_tests_skipped=test_tests_skipped,
        subset_label=_subset_label,
    ):
        print(_line)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
