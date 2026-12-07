"""CI「守卫有效性」job 的**超时预算**校验器（2026-10-23，批次 7-P）。

============================================================
为什么要有这个脚本（它守的是哪个洞）
============================================================
`.github/workflows/ci.yml` 里 `test-guard-effectiveness` 的 `timeout-minutes`
是这个 job **唯一**的失败上限。而它的代价是**不对称**的：

  · 卡太紧 ⇒ job 被 kill ⇒ **一条失败断言都没有**，只有超时日志
    ⇒ 看的人会误判成"某条变异没抓住"，而真相是"门禁根本没跑完"；
  · 给得宽 ⇒ 只是 CI 多跑几分钟。

而"上限该给多少"的**唯一依据**，曾经是一段**注释里的散文**：
既没人验过，又成了下一个人拿它当依据的东西（**自我强化**）。
实测已经翻车过一次：注册表从 129 条长到 164 条，散文里的
"0.15 分钟/条"早就偏了 1.5 倍，而上限还停在 200 分钟
⇒ 按那条式子算出来的下限（344 分钟）**已经超过现值**。

⇒ 本脚本把这件事变成**可执行的**：

  · **条数**从注册表**按 AST 数出来**（不是从注释里读 —— 注释读条数
    等于自己证明自己）；注册表一旦加条目而预算没跟着改 ⇒ **秒红**；
  · **上限**按式子**算出来**再与 `timeout-minutes` 比；
  · 校验放在 CI 里**跑变异之前** ⇒ 预算过时是**秒红**，
    而不是烧掉 40 分钟变异时间之后才发现。

============================================================
口径（与 ci.yml 注释里那条式子一致）
============================================================
    需要(分钟) = ceil( (基线秒 + 条数 × 每条秒) / 60 × 保守系数 )
    实际 timeout-minutes 必须 >= 需要

  · 基线秒   = 跑一遍全部用例文件的时间（**实测**，一次性）
  · 每条秒   = 变异阶段的每条平均耗时（**实测**，随条目构成变化）
  · 保守系数 = "CI 比本机慢多少"的**猜测**（本机实测 ≠ CI 实测），
               代价不对称 ⇒ 取大（8）
  · 条数     = **注册表 AST 实数**（唯一真相源）

============================================================
⭐ 平台硬上限（2026-10-25 批次 7-AI 实测踩到 ⇒ 才补上）
============================================================

  平台（Gitee Actions）对**单个 job** 的 `timeout-minutes` 有**硬上限 360**。
  ⭐ 这条线与「跑超时」**不是一回事**:
    · 跑超时 ⇒ job 被 kill ⇒ 至少还留着日志;
    · 越线   ⇒ **整个 workflow 被平台直接拒绝** ⇒ 门禁**根本跑不起来**。

  ⇒ 而本仓库的保守系数是 8 ⇒ 模型口径（6 片最慢片 **380 分钟**）**必然**撞这条线
    ⇒ 不是意外，是**算出来的必然结果**。

  ⇒ 处置（**两条都要有**）:
    · `platform_timeout(need)` = 写进 ci.yml 的那个数 = min(need + 1, 360)
      ⇒ 绝不写出平台给不了的数;
    · `check()` 额外核对**平台约束本身**:
      - timeout > 360 ⇒ 红（平台会拒绝 workflow）;
      - timeout < min(need, 360) ⇒ 红（不够用 ⇒ job 会被 kill）;
      - **实测**口径也 > 360 ⇒ 红（截断救不了 ⇒ 只能**加片**）;
      - 只有**模型**口径撞线、而**实测**装得下 ⇒ 截断 + **如实记录**（不装作没事）。

  ⚠️ 「截断」不等于「够用」—— 真正够不够由**实测口径**回答。

============================================================
用法
============================================================
    python scripts/dev/ci_timeout_budget.py                     # 校验（默认）
    python scripts/dev/ci_timeout_budget.py check [ci_yml 路径]
    python scripts/dev/ci_timeout_budget.py calc <基线秒> <变异秒> <条数>
    python scripts/dev/ci_timeout_budget.py backfill --timings <t1.json> [t2.json ...]
                                                    [--ci 路径] [--artifact 路径] [--commit sha]

⭐ `backfill`（2026-10-24 批次 7-AE 新增）为什么进到**这个**脚本里:
  预算块的四个数字（条数 / 基线 / 每条 / 每片实测）以前靠一个**临时脚本**回填
  ⇒ 仓库里**没有**可复现的入口 ⇒ 下一批只能手抄 ⇒ 手抄就会漏
  ⇒ 实测后果: `baseline_seconds` 长期停在 390（7-S 时代）而实测已到 477.2
  ⇒ 且**没有任何东西会红**。⇒ 回填能力必须**住在仓库里**、且**有守卫证明它会写**。

退出码：0 = 绿；1 = 红（预算过时 / 上限不够）；2 = 红（配置本身坏了）。
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import re
import sys
from datetime import date
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"
REGISTRY_SCRIPT = BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py"

#: ⭐ 承重墙名单（切片 4 · 4-4c）—— **单一真相源** = `scripts/dev/wall_scopes.py`。
#: ⚠️ 用**包路径**导入（顶层名 = `scripts` ⇒ 本仓自有）：
#:   裸名 `import wall_scopes` 会被「依赖契约」守卫当成**第三方包**
#:   （那条守卫只认得本仓的顶层包名，认不得「同级脚本模块」）⇒ 必红。
#:   ⇒ 同时把 BACKEND_ROOT 放进 sys.path（CLI 与被当库 import 两种身份都成立）。
sys.path.insert(0, str(BACKEND_ROOT))

from scripts.dev import wall_scopes  # noqa: E402

#: ⭐ 已提交的**实测记录**（批次 7-AE）：预算块里 `baseline_seconds` 的下界来源。
#: 为什么要有它: `baseline_seconds` 曾长期停在 390（7-S 时代）而实测已到 477.2
#:   ⇒ 按仓库自己的规矩，旧实测已退化成「偏低的下界」⇒ 拿旧测量冒充现状 = 谎报
#:   ⇒ 而**没有任何东西会红** ⇒ 本文件把「谎报」变成**可核对**的。
MEASUREMENTS = BACKEND_ROOT / "tests" / "data" / "ci_budget_measurements.json"

JOB_NAME = "test-guard-effectiveness"


def read_ci_suite(ci_src: str) -> str | None:
    """读出 CI 那个 job **实际跑的是哪一档套件**（`--suite` 的值）。

    ⭐ 为什么从 **ci.yml** 读，而不是另设一个参数：
      预算口径必须**跟着 CI 的实际命令走** ⇒ 两者是同一件事的两种写法。
      ⇒ 若预算脚本自己记一份「我按 wall 算」，而 ci.yml 里没带 `--suite wall`
      ⇒ 两边就分叉了 ⇒ 预算按错误的规模算 ⇒ **没有任何东西会红**。
      ⇒ 唯一真相源 = ci.yml 里那条**会被执行**的命令。

    ⚠️ 判据只看**命令**（注释里提到 `--suite` 不算）—— 与守卫口径一致。

    :return: ``"wall"`` / ``None``（没带 --suite ⇒ 跑的是全量）
    """
    # 只扫该 job 段落（避免别的 job 里的 --suite 干扰）
    m = re.search(rf"^[ \t]{{2}}{JOB_NAME}:.*?$", ci_src, re.S | re.M)
    if not m:
        return None
    head_end = m.end()
    nxt = re.search(r"^[ \t]{2}[a-z][a-z-]*:\s*$", ci_src[head_end:], re.M)
    body = ci_src[head_end : head_end + (nxt.start() if nxt else len(ci_src))]

    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m2 = re.search(r"--suite[= ]([a-z0-9_-]+)", stripped)
        if m2:
            return m2.group(1)
    return None


def wall_scope_entries(entries: list) -> list:
    """按**承重墙名单**筛条目（名单的唯一真相源 = `scripts/dev/wall_scopes.py`）。

    ⚠️ fail-closed：名单模块读不出来 ⇒ **抛出去**（由调用方转成 rc=2）
      ⇒ 绝不「降级」成按全量算（降级 = 上限按错的规模算 = 门禁静默失效）。

    ⚠️ 刻意**不复用** `wall_scopes` 的判据去算「条数」以外的任何东西：
      这里的职责只有「筛出承重墙条目」。
    """
    return wall_scopes.wall_entries(entries)

#: ⭐⭐ **平台单 job 的硬上限**（分钟）—— Gitee Actions 对**单个 job** 的 `timeout-minutes` 上限。
#:
#: ⚠️ 这条线与「跑超时」**不是一回事**:
#:   · 跑超时 ⇒ job 被 kill ⇒ 至少还留着日志;
#:   · 越这条线 ⇒ **整个 workflow 被平台直接拒绝** ⇒ 门禁**根本跑不起来**。
#: ⇒ 预算脚本必须**知道**它:
#:   不知道 ⇒ 它会按模型算出 380 并写进 ci.yml ⇒ 提交即让 CI 失效,
#:   而**本地 check 照样全绿**（381 ≥ 380 ⇒ 「自洽」）⇒ 没有任何东西会红。
#:
#: ⚠️ 这不是假设: 本仓库刻意把保守系数取 8（见文件头「代价不对称」那段）
#:   ⇒ 模型口径必然高于实测口径 ⇒ **撞这条线是必然结果**，不是意外。
PLATFORM_JOB_LIMIT_MINUTES = 360

#: ci.yml 里那块**机器可读**的预算块（散文不进预算，散文只解释来历）
BUDGET_KEYS = ("entries", "baseline_seconds", "per_entry_seconds", "safety_factor")
_BUDGET_LINE = re.compile(r"^\s*#\s*@budget\s+([a-z_]+)\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*$")
#: ⭐ 同一块里的**序列**值（逗号分隔）—— 用于"每一片的实测秒数"。
#: ⚠️ `_BUDGET_LINE` 末尾是 `\s*$` ⇒ 它**匹配不上**带逗号的值 ⇒
#:   两个正则不会互相抢同一行（否则 read_budget 会把序列的第一个数当成标量）。
_BUDGET_SERIES_LINE = re.compile(r"^\s*#\s*@budget\s+([a-z_]+)\s*:\s*([0-9.,\s]+?)\s*$")


def read_budget(ci_src: str) -> dict[str, float]:
    """从 ci.yml 注释里读出 `@budget` 块（**键值对**，不是散文）。

    ⚠️ 纪律：预算**不许**写在散文里 —— 散文会被下一个人改口径、
    改单位、悄悄换掉数字，而没有任何东西会红。
    ⇒ 散文只解释"这些数字怎么来的"，数字本身在 `@budget` 块里。
    """
    out: dict[str, float] = {}
    for line in ci_src.splitlines():
        m = _BUDGET_LINE.match(line)
        if m:
            key, val = m.group(1), m.group(2)
            out[key] = float(val)
    return out


def read_measurements(path: Path = MEASUREMENTS) -> dict | None:
    """读出**已提交的实测记录**（读不到 ⇒ None ⇒ 由调用方 fail-closed）。

    ⭐ 它是**测量产物**，不是配置：每轮实跑后由 `backfill` 一起刷新。
    ⚠️ 刷新后的值 = 那一轮的实测 ⇒ 所以「比上轮低」是合法的（机器变快）
      ⇒ 这条检查**不会**造成永久红；它只抓「**没刷新**」与「**手改小了**」。
    """
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def read_timeout(ci_src: str) -> int | None:
    """取 `test-guard-effectiveness` 这个 job 的 `timeout-minutes`。

    ⚠️ 只在**那个 job 的作用域内**找 ⇒ 别的 job 的 timeout 不会被误读。
    ⚠️ job 头按**缩进**锚（2 个空格）⇒ 注释里提到的同名 job 名不会被误当成 job 头
      （ci.yml 注释里就有一处 "见 test-guard-effectiveness"）。
    """
    m = re.search(
        rf"^[ \t]{{2}}{JOB_NAME}:.*?^[ \t]*timeout-minutes:[ \t]*(\d+)",
        ci_src,
        re.S | re.M,
    )
    return int(m.group(1)) if m else None


def registry_entries(script_path: Path = REGISTRY_SCRIPT) -> int:
    """按 AST 数出 `BEHAVIOR_MUTATIONS` 的**条目数**（唯一真相源）。

    ⭐ 为什么不用"import 一下读 len()"：
      该清单定义在 `main()` **函数体内部** ⇒ 模块级取不到 ⇒ 必须走 AST。
      （这与 CI 里「Report mutation registry size」那一步用的是同一套办法。）

    ⚠️ fail-closed：数不出来（名字变了 / 被改成 ListComp / 文件不在）
      ⇒ **抛异常**，绝不返回 0 —— 返回 0 会让"预算对不上"变成"预算正好"。
    """
    src = script_path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(script_path))
    hits: list[tuple[int, ast.List]] = []
    for node in ast.walk(tree):
        for tgt in getattr(node, "targets", []):
            if isinstance(tgt, ast.Name) and tgt.id == "BEHAVIOR_MUTATIONS":
                if not isinstance(node.value, ast.List):
                    raise ValueError(
                        f"BEHAVIOR_MUTATIONS 现在是 {type(node.value).__name__}，"
                        f"不是**字面量列表** ⇒ AST 数不出条数（清单形态变了，"
                        f"先修脚本再谈预算）"
                    )
                hits.append((getattr(node, "lineno", 0), node.value))
    if not hits:
        raise ValueError("没在脚本里找到 BEHAVIOR_MUTATIONS 的赋值 ⇒ 清单被改名/挪走了")
    # ⚠️ 同一变量被赋值多次时按行号排序看全部；这里取**最长**的那份，
    #    因为过滤用的子集名单若与真名单同名会少算（宁可多算也别少算）。
    hits.sort(key=lambda p: p[0])
    return max(len(node.elts) for _lineno, node in hits)


def registry_entry_list(script_path: Path = REGISTRY_SCRIPT) -> list:
    """取出 `BEHAVIOR_MUTATIONS` 的**真实条目**（分片预算要用到它们的用例文件）。

    ⭐ 仍然走 AST：清单在 `main()` 内部 ⇒ 模块级取不到 ⇒ 取**源码片段**再 eval。
    ⚠️ 命名空间只给 `BACKEND_ROOT` / `Path`（清单里只会用到这两个）。
    ⚠️ fail-closed：取不到 ⇒ 抛异常。
    """
    src = script_path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(script_path))
    best: tuple[int, ast.List] | None = None
    for node in ast.walk(tree):
        for tgt in getattr(node, "targets", []):
            if isinstance(tgt, ast.Name) and tgt.id == "BEHAVIOR_MUTATIONS":
                if not isinstance(node.value, ast.List):
                    raise ValueError("BEHAVIOR_MUTATIONS 不是字面量列表 ⇒ 取不到条目")
                cand = (getattr(node, "lineno", 0), node.value)
                if best is None or len(cand[1].elts) > len(best[1].elts):
                    best = cand
    if best is None:
        raise ValueError("没找到 BEHAVIOR_MUTATIONS 的赋值")
    segment = ast.get_source_segment(src, best[1])
    if not segment:
        raise ValueError("取不到 BEHAVIOR_MUTATIONS 的源码片段")
    return eval(  # noqa: S307 - 评测的是**本仓库自己的源码**，命名空间受限
        segment,
        {"BACKEND_ROOT": script_path.parents[2], "Path": Path},
    )


def read_budget_series(ci_src: str, key: str) -> list[float]:
    """读出某个 `@budget` 键的**序列**值（逗号分隔），例如每片的实测秒数。

    ⭐ 为什么要有序列：分片模式下，"每片要多少分钟"的**真实**依据是
      **每片各自的实测（基线+变异）秒数**，而不是"整轮 ÷ 片数"。
      实测教训（2026-10-23）：把基线按用例文件数**等比**分摊，
      在 3 片实测里低估了 **43%**（模型 187.5 秒 vs 实测 268.9 秒）
      ⇒ 模型只能当**兜底**，实测才作数。

    ⚠️ 没有这一项 ⇒ 预算**回落**到模型（并在输出里明说是回落），
      但**不报错** —— 因为"还没测过"是合法状态；**条数与片数对不上**才是错。
    """
    out: list[float] = []
    for line in ci_src.splitlines():
        m = _BUDGET_SERIES_LINE.match(line)
        if m and m.group(1) == key:
            parts = [x.strip() for x in m.group(2).split(",") if x.strip()]
            out = [float(x) for x in parts]
    return out


def read_matrix_shards(ci_src: str) -> list[str] | None:
    """读出该 job 的 `strategy.matrix.shard` 列表（没有 ⇒ None）。

    ⭐ 为什么要有这个：分片模式下，「有几片」这件事会出现在**两个地方** ——
      ① ci.yml 的 `matrix.shard` 列表（决定 CI 实际跑几片）
      ② 预算块的 `@budget shards`（决定预算按几片算）
    ⇒ 两处不一致 ⇒ **要么多跑（白烧配额）要么少跑（漏条目）**。
    ⇒ 这里读出来，交给 check() 交叉核对 ⇒ **不一致就是红**。

    ⭐ 列表项的格式统一成 `"i/N"`（而不是 `i` + 另一处的 N）
    ⇒ 于是"N"只出现在**列表内容里**，与 `shards` 键一起被核对。
    """
    m = re.search(
        rf"^[ \t]{{2}}{JOB_NAME}:.*?$", ci_src, re.S | re.M
    )
    if not m:
        return None
    head_end = m.end()
    nxt = re.search(r"^[ \t]{2}[a-z][a-z-]*:\s*$", ci_src[head_end:], re.M)
    end = head_end + (nxt.start() if nxt else len(ci_src) - head_end)
    block = ci_src[head_end:end]
    mm = re.search(r"^[ \t]*shard:\s*\[([^\]]*)\]", block, re.M)
    if not mm:
        return None
    return re.findall(r"[\"']([^\"']+)[\"']", mm.group(1))


_SCRIPT_MODULE_CACHE: dict[str, object] = {}


def _script_module(script_path: Path = REGISTRY_SCRIPT):
    """import 变异脚本模块（只为复用它的**分片选择**逻辑，避免两处各写一套）。"""
    import importlib.util

    key = str(script_path)
    if key in _SCRIPT_MODULE_CACHE:
        return _SCRIPT_MODULE_CACHE[key]
    spec = importlib.util.spec_from_file_location("_vmut_for_budget", script_path)
    if spec is None or spec.loader is None:
        raise ValueError(f"import 不了变异脚本: {script_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _SCRIPT_MODULE_CACHE[key] = mod
    return mod


def _parse_shard_spec(spec: str) -> tuple[int, int]:
    """解析 `"i/N"` —— **复用变异脚本的同一套解析**（不两处各写一套格式）。"""
    return _script_module()._parse_shard(spec)


def shard_requirements(
    *,
    shards: int,
    baseline_seconds: float,
    per_entry_seconds: float,
    safety_factor: float,
    script_path: Path = REGISTRY_SCRIPT,
    shard_seconds: list[float] | None = None,
    suite: str | None = None,
) -> list[dict]:
    """分片模式下，算**每一片**各自需要的上限（分钟）。

    ⭐ 为什么要**按片算**而不是"整轮 ÷ 片数"：
      每片的**基线**只跑它自己会碰到的用例文件 ⇒ 基线被摊开了；
      但**摊得不一定均匀**（一个用例文件可能被多片引用）⇒ 整轮 ÷ 片数会**偏小**。

    ⚠️ 本函数里的基线分配是**模型**（按用例文件数**等比**分摊），不是实测 ——
      实测教训（2026-10-23, 3 片实测）: 模型把基线**低估了 43%**
      （模型 187.5 秒 vs 实测 268.7 秒）⇒ **模型只能当兜底**。
      ⇒ 给了 `shard_seconds`（每片**实测**的"基线+变异"秒数）时,
        需求取 **max(模型, 实测)** ⇒ 两个轴上都偏保守。
      真正的实测是"把每一片各跑一遍"（脚本每轮都打印自己的实测摘要）。

    ⇒ 取**最慢那一片**作为整个 job 的上限 ⇒ 保守方向正确（宁可多留余量）。

    ⭐⭐ `suite`（切片 4 · 4-4c）：CI 现在跑的是**承重墙小矩阵**（`--suite wall`）
      ⇒ 预算必须按**那一档**算条数与分片。
      ⚠️ 若这里仍按**全量**注册表算 ⇒ 上限会按错误的规模算：
      全量 963 条算出来的上限**偏大**（看着安全）⇒ 但 `shard_seconds`
      的**序列值**来自承重墙实测（116 条）⇒ 两口径**对不上** ⇒
      预算块自洽性检查会**红**，或者更糟：上限算小了 ⇒ job 被 kill ⇒
      「一条失败断言都没有，只有超时日志」⇒ 门禁静默失效。
    """
    mod = _script_module(script_path)
    entries = registry_entry_list(script_path)
    backend_root = script_path.parents[2]
    repo_root = backend_root.parent

    def _exists(rel: str) -> bool:
        if rel.endswith((".ts", ".tsx")):
            return (repo_root / "frontend" / rel).exists()
        return (backend_root / rel).exists()

    all_files = {
        t for e in entries for t in e[4] if _exists(t)
    }
    total_files = len(all_files) or 1
    out: list[dict] = []
    for i in range(shards):
        picked = mod._select_entries(entries, [], suite=suite, shard=f"{i}/{shards}")[0]
        files = {t for e in picked for t in e[4] if _exists(t)}
        base_i = baseline_seconds * len(files) / total_files
        # ⚠️ 两条口径都走**同一个公式出处** `_need_minutes`（见它的说明）
        model_need = _need_minutes(
            base_i + len(picked) * per_entry_seconds, safety_factor
        )
        measured: float | None = None
        measured_need: int | None = None
        if shard_seconds and i < len(shard_seconds):
            measured = shard_seconds[i]
            measured_need = _need_minutes(measured, safety_factor)
        need = max(v for v in (model_need, measured_need) if v is not None)
        out.append(
            {
                "shard": f"{i + 1}/{shards}",
                "entries": len(picked),
                "files": len(files),
                "baseline_seconds": round(base_i, 1),
                "model_minutes": model_need,
                "measured_seconds": measured,
                "measured_minutes": measured_need,
                "required_minutes": need,
                "source": "实测+模型" if measured is not None else "模型(未实测)",
            }
        )
    return out


def _need_minutes(total_seconds: float, safety_factor: float) -> int:
    """把「秒数」换算成**需要的上限分钟数**（向上取整）—— ⭐**唯一的公式出处**。

    ⭐⭐ 为什么必须收敛到**一个**函数（2026-10-23 批次 7-T 实测踩到）：
      原本这条式子散在**三处**（`required_minutes` / 分片的模型口径 /
      分片的实测口径）⇒ 于是「把需要的上限算成 0」这个变异**只打中了一处**，
      而**真实 ci.yml 走的是分片分支**（`check()` 在分片模式下会用分片口径
      **重算** `need`）⇒ 被变异的那个函数**根本不会被调用**
      ⇒ 变异成了**静默 no-op** ⇒ 守卫当然还是绿的
      ⇒ 守卫文件"没抓住变异"看起来像"守卫坏了"，真相是**变异打错了地方**。

      ⇒ 收敛成一处之后：**任何一处算错，三条路径一起错**
      ⇒ 一条变异就能同时打中单 job 与分片两种口径 ⇒ 守卫与变异都变得可信。
    """
    return math.ceil(total_seconds / 60.0 * safety_factor)


def required_minutes(
    *, baseline_seconds: float, per_entry_seconds: float, entries: int, safety_factor: float
) -> int:
    """按式子算出**需要的上限**（分钟，向上取整）。"""
    total_seconds = baseline_seconds + entries * per_entry_seconds
    return _need_minutes(total_seconds, safety_factor)


def platform_floor(need: int) -> int:
    """「够用」的下限 = 需要量 ∩ 平台上限 —— ⭐**唯一的公式出处**。

    ⭐ 为什么要有它（2026-10-25 批次 7-AI 实测踩到）:
      保守系数 8 ⇒ 6 片里最慢那一片 need = 380 分钟; 平台单 job 上限 = **360**
      ⇒ 两个都是**硬事实** ⇒ 只能取交集。
      ⇒ 没有它 ⇒ 判定会拿 380 去要求一个**平台给不了**的上限
      ⇒ 唯一的出路（截断到 360）会被判成「不够」⇒ 死路。

    ⚠️ 与 `platform_timeout` 的区别（别混）:
      · `platform_floor` = **判定用的下限**（need，再截断）;
      · `platform_timeout` = **写进 ci.yml 的那个数**（need + 1，再截断）⇒ 差 1 分钟。
    """
    return min(need, PLATFORM_JOB_LIMIT_MINUTES)


def platform_timeout(need: int) -> int:
    """把「需要的上限」收敛到**平台真能给的**上限 —— ⭐**唯一的收敛出处**。

    ⭐ 为什么必须有它（2026-10-25 批次 7-AI 实测踩到）:
      之前 `backfill` 直接写 `need + 1` ⇒ 6 片写下 **381**
      ⇒ **提交后平台直接拒绝整个 workflow** ⇒ 门禁跑不起来
      ⇒ 而本地 check 当时只判「381 ≥ 380 ⇒ 自洽」⇒ 没有任何东西会红。

    ⚠️ 截断**不等于**「够用」: 它只是「平台能给的极限」。
      真够不够要看**实测口径** —— `check()` 会核对那一项（装不下 ⇒ 报「必须加片」）。
    """
    return min(need + 1, PLATFORM_JOB_LIMIT_MINUTES)


def check(ci_path: Path, artifact_path: Path = MEASUREMENTS) -> int:
    """校验预算块 / 上限 / 条数三者的自洽。返回退出码。

    ⭐ `artifact_path` 只为**夹具测试**留的口子（让测试能指向自己的实测记录）；
      CI 里用默认值（仓库里那份）⇒ 真实约束永远是「对仓库里的实测记录」。
    """
    if not ci_path.exists():
        print(f"❌ 找不到 ci.yml: {ci_path}")
        return 2
    src = ci_path.read_text(encoding="utf-8")

    problems: list[str] = []

    #: ⭐ 分片模式下「**实测**口径最慢那一片」需要多少分钟
    #:   （平台上限的判定要用它 —— 模型口径撞线时，只有实测能回答「到底装不装得下」）
    measured_need_max: int | None = None

    budget = read_budget(src)
    missing = [k for k in BUDGET_KEYS if k not in budget]
    if missing:
        print(f"❌ ci.yml 里没有 @budget 块（或缺键 {missing}）⇒ 预算无从校验")
        print("   ⇒ 在 test-guard-effectiveness 的注释里加：")
        for k in BUDGET_KEYS:
            print(f"      # @budget {k}: <值>")
        return 2

    timeout = read_timeout(src)
    if timeout is None:
        print(f"❌ ci.yml 里找不到 {JOB_NAME} 这个 job 的 timeout-minutes")
        return 2

    try:
        entries = registry_entries()
    except Exception as exc:  # noqa: BLE001 —— 数不出来一律 fail-closed
        print(f"❌ 注册表条数数不出来 ⇒ {exc}")
        return 2

    # ⭐⭐ CI 跑的是哪一档套件（切片 4 · 4-4c）—— 预算必须按**那一档**算条数。
    ci_suite = read_ci_suite(src)
    if ci_suite is None:
        scoped_entries = entries
        scope_label = "全量"
    elif ci_suite == "wall":
        try:
            scoped_entries = len(wall_scope_entries(registry_entry_list()))
        except Exception as exc:  # noqa: BLE001 —— 名单读不出来一律 fail-closed
            print(f"❌ 承重墙名单读不出来 ⇒ {exc}")
            print("   ⇒ 预算无从按 CI 实际那一档算 ⇒ 宁可不放行，也不按错的规模算上限")
            return 2
        scope_label = f"套件 {ci_suite}（承重墙）"
    else:
        print(f"❌ ci.yml 里跑的是**未知**的套件档 `--suite {ci_suite}` ⇒ 预算无从按那一档算")
        return 2

    declared = int(budget["entries"])
    baseline = float(budget["baseline_seconds"])
    per_entry = float(budget["per_entry_seconds"])
    safety = float(budget["safety_factor"])
    shards = int(budget.get("shards", 1))

    # ⚠️ 预算块里的条数必须等于**CI 实际会跑的那一档**的条数。
    if declared != scoped_entries:
        problems.append(
            f"预算块写的条数({declared}) ≠ CI 实际会跑的那一档({scope_label})的条数"
            f"({scoped_entries}) ⇒ 预算按错误的规模算 ⇒ 上限要么偏大(白烧机时)"
            f"要么偏小(job 被 kill ⇒ 门禁静默失效) ⇒ 跑 `ci_timeout_budget.py backfill`"
        )

    # ⭐⭐ 交叉核对: 预算块里的基线**不得低于**最近一次实测（批次 7-AE 新增）
    #   ⇒ 旧实测一旦"过期"，预算块里的模型输入就退化成「偏低的下界」
    #   ⇒ 而过渡态（shard_seconds 尚未回填）**完全靠这个模型** ⇒ 上限会偏紧
    #   ⇒ job 被 kill ⇒ 一条失败断言都没有 ⇒ 门禁静默失效
    meas = read_measurements(artifact_path)
    baseline_floor = (
        float(meas["measured_baseline_seconds"])
        if meas and "measured_baseline_seconds" in meas
        else None
    )
    if baseline_floor is None:
        problems.append(
            f"找不到实测记录（{artifact_path}）⇒ 预算块里的 baseline_seconds 无从核对 ⇒ "
            f"跑一次 `ci_timeout_budget.py backfill` 重建它（否则「谎报」没人抓）"
        )
    elif baseline + 0.05 < baseline_floor:
        problems.append(
            f"预算块里的 baseline_seconds({baseline}) 低于最近一次实测({baseline_floor}) ⇒ "
            f"它已经退化成「偏低的下界」⇒ 模型偏乐观 ⇒ 过渡态下上限会偏紧 ⇒ "
            f"跑 `ci_timeout_budget.py backfill` 按实测回填"
        )

    need = required_minutes(
        baseline_seconds=baseline, per_entry_seconds=per_entry, entries=declared, safety_factor=safety
    )

    print("=== CI 超时预算核对 ===")
    print(f"  注册表条数(AST 实数)      = {entries}")
    print(f"  CI 实际跑的那一档          = {scope_label} ⇒ {scoped_entries} 条")
    print(f"  预算块写的条数            = {declared}")
    print(f"  基线秒(实测)              = {baseline}")
    print(f"  每条秒(实测)              = {per_entry}")
    print(f"  保守系数                  = {safety}")
    print(f"  分片数                    = {shards}")
    if shards > 1:
        # ⭐ 分片模式下这个数**只是参考**: 它是"整轮塞进一个 job"的需要,
        #   而每个 matrix job 只跑一片 ⇒ 真正的上限按最慢那一片算(下面)。
        #   ⚠️ 这个数**超过平台单 job 上限(360 分钟)**恰恰是分片的理由,
        #   所以它必须**留在输出里** —— 免得下一个人以为"抬一抬就够"。
        print(f"  整轮塞进一个 job 的需要    = {need} 分钟（仅参考；分片模式下不适用）")
    else:
        print(f"  需要的上限(分钟)          = {need}")

    if shards > 1:
        # ⭐⭐ 交叉核对: ci.yml 的 `matrix.shard` 列表与预算块的 `shards` 必须一致
        #   ⇒ 两处不一致 ⇒ 要么多跑（白烧配额）要么少跑（**漏条目**）。
        matrix = read_matrix_shards(src)
        if matrix is None:
            problems.append(
                f"预算块写了 shards={shards}，但 ci.yml 里**没有** `strategy.matrix.shard` 列表 ⇒ "
                f"预算按 {shards} 片算，而 CI 实际会跑 {shards} 个**独立 job** "
                f"（每个 job 各自有一个上限）⇒ 矩阵列表必须写出来，两者要对得上"
            )
        else:
            specs = []
            for item in matrix:
                try:
                    specs.append(_parse_shard_spec(item))
                except ValueError as exc:
                    problems.append(f"matrix.shard 里的 {item!r} 不是合法的 'i/N' ⇒ {exc}")
            if specs:
                total = specs[0][1]
                if len(matrix) != shards:
                    problems.append(
                        f"matrix.shard 有 {len(matrix)} 项，但预算块写 shards={shards} ⇒ "
                        f"两者必须一致（少一片 = 漏条目，多一片 = 白烧配额）"
                    )
                if any(s[1] != total for s in specs):
                    problems.append(
                        f"matrix.shard 各项的分母不一致（{[s[1] for s in specs]}）⇒ 格式坏了"
                    )
                if sorted(s[0] for s in specs) != list(range(total)):
                    problems.append(
                        f"matrix.shard 的序号必须**不重不漏**地覆盖 0..{total - 1}，"
                        f"现在拿到 {sorted(s[0] for s in specs)}"
                    )
        # ⭐ 分片模式: 上限按**最慢那一片**算（不是整轮 ÷ 片数 —— 摊得不均匀）。
        # ⭐⭐ 分片基线用**实测**（每片的"基线+变异"秒数）⇒ 模型只当兜底:
        #   实测教训(2026-10-23): 等比分摊模型把基线低估了 43%。
        shard_seconds = read_budget_series(src, "shard_seconds")
        if shard_seconds and len(shard_seconds) != shards:
            problems.append(
                f"@budget shard_seconds 写了 {len(shard_seconds)} 个值，但 shards={shards} ⇒ "
                f"实测基线与片数对不上（要么漏了一片，要么多了一片）"
            )
        try:
            per_shard = shard_requirements(
                shards=shards,
                baseline_seconds=baseline,
                per_entry_seconds=per_entry,
                safety_factor=safety,
                shard_seconds=shard_seconds or None,
                suite=ci_suite,
            )
        except Exception as exc:  # noqa: BLE001 —— 算不出来一律 fail-closed
            print(f"❌ 分片预算算不出来 ⇒ {exc}")
            return 2
        print("  ---- 分片各自的需求（取最慢那片）----")
        for row in per_shard:
            print(
                f"    {row['shard']}: 条目={row['entries']} 用例文件={row['files']} "
                f"模型基线≈{row['baseline_seconds']}秒 模型需 {row['model_minutes']} 分钟 "
                f"实测={row['measured_seconds'] if row['measured_seconds'] is not None else '（无）'}秒 "
                f"⇒ 需要 {row['required_minutes']} 分钟 [{row['source']}]"
            )
        need = max(row["required_minutes"] for row in per_shard)
        measured_vals = [
            row["measured_minutes"] for row in per_shard if row["measured_minutes"] is not None
        ]
        measured_need_max = max(measured_vals) if measured_vals else None
        print(f"  ⭐ 按最慢那片算的需要的上限 = {need} 分钟")
        if measured_need_max is not None:
            print(f"  ⭐ 其中**实测**口径最慢那片  = {measured_need_max} 分钟")

    print(f"  ci.yml 实际 timeout       = {timeout}")
    print(f"  平台单 job 上限            = {PLATFORM_JOB_LIMIT_MINUTES}")

    if entries != declared:
        # ⚠️ 只有「CI 跑的是**全量**」时，「注册表条数 == 预算条数」才是对的口径。
        #   CI 跑 `--suite wall` 时（切片 4 · 4-4c），预算的条数是**那一档**的条数
        #   ⇒ 上面那条「declared != scoped_entries」才是对的检查。
        if ci_suite is None:
            problems.append(
                f"注册表条数({entries}) 与预算块写的条数({declared}) 不一致 ⇒ "
                f"预算已过时：新增了变异条目却没重算上限"
                f"（新上限 = ceil(( {baseline} + {entries} × {per_entry} ) / 60 × {safety}) = "
                f"{required_minutes(baseline_seconds=baseline, per_entry_seconds=per_entry, entries=entries, safety_factor=safety)} 分钟）"
            )

    # ⭐⭐ 平台硬上限（2026-10-25 批次 7-AI 新增）
    #   这条线与「跑超时」不是一回事: 越线 ⇒ **整个 workflow 被平台拒绝**
    #   ⇒ 门禁根本跑不起来 ⇒ 而本地 check 若不认识它就会全绿。
    if timeout > PLATFORM_JOB_LIMIT_MINUTES:
        problems.append(
            f"timeout-minutes({timeout}) 超过平台单 job 上限({PLATFORM_JOB_LIMIT_MINUTES}) ⇒ "
            f"workflow 会被平台**直接拒绝**（连跑都跑不起来）⇒ "
            f"把上限截到 {PLATFORM_JOB_LIMIT_MINUTES}"
            f"（`platform_timeout()` 就是干这个的），或加片"
        )

    # ⭐ 下限 = 需要量 ∩ 平台上限（`platform_floor` 是唯一公式出处）
    floor = platform_floor(need)
    if timeout < floor:
        problems.append(
            f"timeout-minutes({timeout}) < 下限({floor}) ⇒ "
            f"job 会被 kill，而 kill **不产生失败断言** ⇒ "
            f"看的人会误判成\"某条变异没抓住\""
        )

    # ⭐⭐ 实测口径也装不下 ⇒ 截断**救不了** ⇒ 唯一的办法是**加片**
    if measured_need_max is not None and measured_need_max > PLATFORM_JOB_LIMIT_MINUTES:
        problems.append(
            f"实测口径最慢那一片需要 {measured_need_max} 分钟，超过平台单 job 上限"
            f"({PLATFORM_JOB_LIMIT_MINUTES}) ⇒ 即便按实测也装不下 ⇒ "
            f"必须**加片**（分片数不足）"
        )
    elif need > PLATFORM_JOB_LIMIT_MINUTES:
        # 模型口径撞线、实测口径装得下 ⇒ 截断并**如实记录**（不是问题，但必须让人看见）
        if measured_need_max is None:
            problems.append(
                f"需要 {need} 分钟，超过平台单 job 上限({PLATFORM_JOB_LIMIT_MINUTES})，"
                f"而**没有实测口径** ⇒ 无法确认能否在平台限制内跑完 ⇒ 必须加片"
            )
        else:
            print(
                f"  📌 模型口径最慢片需要 {need} 分钟 > 平台上限 "
                f"{PLATFORM_JOB_LIMIT_MINUTES} ⇒ 上限按平台上限截断（timeout={timeout}）；"
                f"实测口径最慢片需要 {measured_need_max} 分钟 ⇒ 装得下"
            )

    if problems:
        print()
        for p in problems:
            print(f"❌ {p}")
        print()
        print("⇒ 改法：重算上限并把 ci.yml 的 timeout-minutes 与 @budget 块一起改掉。")
        print("  （别只改 timeout —— 条数也必须跟着注册表走，否则下一条变异又让它过时。）")
        return 1

    print("✅ 预算与上限自洽")
    return 0


def _sub_once(pattern: str, repl: str, text: str, label: str) -> str:
    """替换**恰好一次**。

    ⚠️ 0 次 ⇒ 键不在（格式变了）；2 次 ⇒ 预算块有**重复键**（读端只认最后一行
    ⇒ 旧行仍在生效 ⇒ 看着像回填了，其实没回填）⇒ 两种都要炸。
    """
    new, n = re.subn(pattern, repl, text, flags=re.M)
    if n != 1:
        raise ValueError(f"[FAIL] {label} 替换命中 {n} 次（要求恰好 1）: {pattern}")
    return new


def _set_budget(src: str, key: str, value: str) -> str:
    """把 `@budget <key>` 写成 value（**替换**，不是追加）。

    ⚠️ 追加会造成"旧行仍然生效"（读取端只认最后一行）⇒ 反例静默失效。
    """
    pat = rf"^(\s*#\s*@budget\s+{key}:\s*)[\d.,]+[ \t]*$"
    return _sub_once(pat, r"\g<1>" + value, src, key)


def _source_label(paths: list[Path]) -> str:
    """把「这批数来自**哪些**成本制品」写成**出处**。

    ⭐⭐ 为什么必须有它（2026-10-24 批次 7-AE 收尾时实测踩到）:
      `backfill` 原来只刷**数字**，不刷**出处** ⇒ 实测记录里的 `source`
      一直指着**上一轮**的文件 ⇒ 一份叫「实测记录」的文件指着错的轮次
      ⇒ 比没有出处更糟：它看起来是可信的。
      ⇒ 出处由**工具**写 ⇒ 指着错轮次这件事结构上不可能发生。

    ⚠️ 相对路径以**仓库根**为基准（绝对路径落在仓库外时原样保留）。
    """
    out: list[str] = []
    for p in paths:
        try:
            out.append(p.resolve().relative_to(REPO_ROOT).as_posix())
        except ValueError:
            out.append(p.as_posix())
    return ", ".join(out)


def backfill(
    timings_paths: list[Path],
    ci_path: Path = CI_YML,
    artifact_path: Path = MEASUREMENTS,
    commit: str = "",
) -> int:
    """按**实测**把整个 `@budget` 块 + 上限回填进 ci.yml（并刷新实测记录）。

    ⭐ 为什么它必须**住在仓库里**（批次 7-AE 实测教训）:
      回填以前靠一个**临时脚本**（在 `%TEMP%` 里）⇒ 仓库里**没有**可复现的入口
      ⇒ 下一批只能手抄 ⇒ 手抄就会漏
      ⇒ 实测后果: `baseline_seconds` 长期停在 390（7-S 时代）而实测已到 477.2，
        而且**没有任何东西会红**。

    ⭐ 数字**全部**来自成本制品（`totals`），一个都不手抄。
    ⭐ 上限由**本工具自己**算（`shard_requirements` = max(模型, 实测)）⇒ 写进去就自洽。
    ⭐ 收尾**自检**: 写完立刻对写出来的文件跑 `check()` ⇒ 不绿就报出来。
    """
    rows: list[dict] = []
    for p in timings_paths:
        try:
            art = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"❌ 读不了成本制品 {p}: {exc}")
            return 2
        t = art.get("totals") or {}
        try:
            rows.append(
                {
                    "entries": int(t["measured_entries"]),
                    "baseline": float(t["baseline_seconds"]),
                    "mutation": float(t["mutation_seconds"]),
                    "measured": float(t["measured_seconds"]),
                }
            )
        except (KeyError, TypeError, ValueError) as exc:
            print(f"❌ 成本制品 {p} 的 totals 缺字段（{exc}）⇒ 回填不了（fail-closed）")
            return 2
    if not rows:
        print("❌ 没给任何成本制品 ⇒ 回填不了")
        return 2

    entries = sum(r["entries"] for r in rows)
    measured_total = sum(r["measured"] for r in rows)
    per_entry = measured_total / max(entries, 1)
    baseline = sum(r["baseline"] for r in rows)
    shard_secs = [r["baseline"] + r["mutation"] for r in rows]

    src = ci_path.read_text(encoding="utf-8")
    # ⭐ CI 跑的是哪一档套件（切片 4 · 4-4c）—— 回填必须按**那一档**算。
    ci_suite = read_ci_suite(src)
    try:
        src = _set_budget(src, "entries", str(entries))
        src = _set_budget(src, "baseline_seconds", f"{baseline:.1f}")
        src = _set_budget(src, "per_entry_seconds", f"{per_entry:.2f}")
        # shard_seconds: 有就替换、没有就插在 `shards` 行之后
        pat_series = r"^(\s*#\s*@budget\s+shard_seconds:\s*)[\d.,\s]+$"
        if re.search(pat_series, src, flags=re.M):
            src = _sub_once(
                pat_series,
                r"\g<1>" + ", ".join(f"{s:.1f}" for s in shard_secs),
                src,
                "shard_seconds",
            )
        else:
            m = re.search(r"^(\s*#\s*@budget\s+shards:\s*\d+\s*)$", src, flags=re.M)
            if not m:
                raise ValueError("[FAIL] 找不到 @budget shards 行 ⇒ 不知道该把 shard_seconds 放哪")
            indent = m.group(1).split("#")[0]
            src = (
                src[: m.end(1)]
                + f"\n{indent}# @budget shard_seconds: "
                + ", ".join(f"{s:.1f}" for s in shard_secs)
                + src[m.end(1) :]
            )
    except ValueError as exc:
        print(str(exc))
        return 2

    # ---- 上限由**本工具自己**算 ⇒ 写进去就自洽 ----
    budget = read_budget(src)
    shards = int(budget.get("shards", 1))
    need_rows = shard_requirements(
        shards=shards,
        baseline_seconds=float(budget["baseline_seconds"]),
        per_entry_seconds=float(budget["per_entry_seconds"]),
        safety_factor=float(budget["safety_factor"]),
        shard_seconds=shard_secs,
        suite=ci_suite,
    )
    need = max(r["required_minutes"] for r in need_rows)
    # ⭐⭐ 平台硬上限: 模型口径（保守系数 8）可能超过平台单 job 上限
    #   ⇒ 必须**截断**（`platform_timeout` 是唯一出处）⇒ 否则提交即让平台拒绝 workflow
    timeout = platform_timeout(need)
    m = re.search(
        r"^([ \t]{2}test-guard-effectiveness:.*?)^([ \t]*timeout-minutes:[ \t]*)(\d+)",
        src,
        re.S | re.M,
    )
    if not m:
        print("[FAIL] 找不到 test-guard-effectiveness 的 timeout-minutes")
        return 2
    src = src[: m.start(3)] + str(timeout) + src[m.end(3) :]

    ci_path.write_text(src, encoding="utf-8", newline="")

    # ---- 刷新**实测记录**（它就是下一次 check 的下界）----
    artifact = read_measurements(artifact_path) or {}
    artifact.update(
        {
            "measured_baseline_seconds": round(baseline, 1),
            "measured_per_entry_seconds": round(per_entry, 2),
            "measured_entries": entries,
            "measured_shard_seconds": [round(s, 1) for s in shard_secs],
            # ⭐ 出处 / 日期**也由工具写** ⇒ 记录永远指着它自己这一轮
            #   （只刷数字不刷出处 ⇒ 记录会一直指着上一轮 ⇒ 实测踩到过）
            "measured_at": date.today().isoformat(),
            "source": _source_label(timings_paths),
        }
    )
    if commit:
        artifact["measured_at_commit"] = commit
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    artifact_path.write_text(
        json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline=""
    )

    print("✅ 预算块已按实测回填")
    print(f"   entries            = {entries}")
    print(f"   baseline_seconds   = {baseline:.1f}   （各片实测基线之和）")
    print(f"   per_entry_seconds  = {per_entry:.2f}  (混合均值 = {measured_total:.1f} / {entries})")
    print(f"   shard_seconds      = {', '.join(f'{s:.1f}' for s in shard_secs)}")
    if need + 1 > PLATFORM_JOB_LIMIT_MINUTES:
        print(
            f"   timeout-minutes    = {timeout}   "
            f"(need={need} + 1 = {need + 1} 超过平台单 job 上限 "
            f"{PLATFORM_JOB_LIMIT_MINUTES} ⇒ 已截断)"
        )
    else:
        print(f"   timeout-minutes    = {timeout}   (need={need} + 1)")
    print("   —— 每片需求（工具算的）:")
    for r in need_rows:
        measured = f"{r['measured_seconds']:.1f}s" if r["measured_seconds"] is not None else "-"
        print(
            f"      {r['shard']} 条目={r['entries']} 基线={r['baseline_seconds']:.1f}s "
            f"模型={r['model_minutes']}分 实测={measured}({r['measured_minutes']}分) "
            f"需要={r['required_minutes']}分 来源={r['source']}"
        )

    # ---- 收尾**自检**: 对写出来的文件跑一遍 check ----
    rc = check(ci_path, artifact_path=artifact_path)
    if rc != 0:
        print(f"❌ 回填后自检没过（rc={rc}）⇒ 预算块不自洽")
        return 1
    return 0


def calc(baseline_seconds: float, mutation_seconds: float, entries: int, safety: float = 8.0) -> int:
    """按实测的（基线, 变异总时长, 条数）算出需要的上限（分钟）。"""
    per_entry = mutation_seconds / entries if entries else 0.0
    need = required_minutes(
        baseline_seconds=baseline_seconds,
        per_entry_seconds=per_entry,
        entries=entries,
        safety_factor=safety,
    )
    print(f"每条秒      = {per_entry:.2f}")
    print(f"整轮秒      = {baseline_seconds + mutation_seconds:.1f}")
    print(f"需要(分钟)  = {need}")
    print(f"平台能给的   = {platform_timeout(need)}（单 job 上限 {PLATFORM_JOB_LIMIT_MINUTES}）")
    print(f"建议上限    = {int(math.ceil(need / 10.0) * 10)}")
    return need


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else "check"
    if mode == "calc":
        if len(argv) < 5:
            print("用法: ci_timeout_budget.py calc <基线秒> <变异秒> <条数>")
            return 2
        calc(float(argv[2]), float(argv[3]), int(argv[4]))
        return 0
    if mode == "check":
        # ⭐⭐ `--artifact` 是**给夹具留的口子**（2026-10-24 批次 7-AH 实测暴露）:
        #   守卫的夹具用**合成** timings 回填到临时 ci.yml, 再跑 `check` 验它自洽
        #   ⇒ 而 `check` 若**只**读仓库里那份真实实测记录, 就会拿
        #     「合成的基线(600)」去比「真实的实测基线(800.7)」⇒ 必红
        #   ⇒ 而那个红**与夹具本身对不对无关** ⇒ 守卫的绿灯只是「恰好」没踩到耦合。
        # ⚠️ **默认值不变**(= 仓库里那份) ⇒ CI 的真实约束**仍然是**「对仓库里的实测记录」
        #   （守卫 ⑤ `test_stale_baseline_is_rejected` 走的就是默认路径 ⇒ 那条防线不受影响）。
        ap = argparse.ArgumentParser(prog="ci_timeout_budget.py check")
        ap.add_argument("ci", nargs="?", default=str(CI_YML), help="要校验的 ci.yml（默认仓库里的）")
        ap.add_argument("--artifact", default=str(MEASUREMENTS), help="实测记录文件（默认仓库里的）")
        args = ap.parse_args(argv[2:])
        return check(Path(args.ci), artifact_path=Path(args.artifact))
    if mode == "backfill":
        ap = argparse.ArgumentParser(prog="ci_timeout_budget.py backfill")
        ap.add_argument("--timings", nargs="+", required=True, help="本轮的成本制品 timings_shard*.json")
        ap.add_argument("--ci", default=str(CI_YML), help="要回填的 ci.yml（默认仓库里的）")
        ap.add_argument("--artifact", default=str(MEASUREMENTS), help="实测记录文件（默认仓库里的）")
        ap.add_argument("--commit", default="", help="本轮实测所跑的提交号（写进实测记录）")
        args = ap.parse_args(argv[2:])
        return backfill(
            [Path(p) for p in args.timings],
            Path(args.ci),
            Path(args.artifact),
            args.commit,
        )
    print(f"未知模式: {mode}（只有 check / calc / backfill）")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
