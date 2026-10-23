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
用法
============================================================
    python scripts/dev/ci_timeout_budget.py                     # 校验（默认）
    python scripts/dev/ci_timeout_budget.py check [ci_yml 路径]
    python scripts/dev/ci_timeout_budget.py calc <基线秒> <变异秒> <条数>

退出码：0 = 绿；1 = 红（预算过时 / 上限不够）；2 = 红（配置本身坏了）。
"""

from __future__ import annotations

import ast
import math
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"
REGISTRY_SCRIPT = BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py"

JOB_NAME = "test-guard-effectiveness"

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
) -> list[dict]:
    """分片模式下，算**每一片**各自需要的上限（分钟）。

    ⭐ 为什么要**按片算**而不是"整轮 ÷ 片数"：
      每片的**基线**只跑它自己会碰到的用例文件 ⇒ 基线被摊开了；
      但**摊得不一定均匀**（一个用例文件可能被多片引用）⇒ 整轮 ÷ 片数会**偏小**。

    ⚠️ 本函数里的基线分配是**模型**（按用例文件数**等比**分摊），不是实测 ——
      实测教训（2026-10-23, 3 片实测）: 模型把基线**低估了 43%**
      （模型 187.5 秒 vs 实测 268.9 秒）⇒ **模型只能当兜底**。
      ⇒ 给了 `shard_seconds`（每片**实测**的"基线+变异"秒数）时,
        需求取 **max(模型, 实测)** ⇒ 两个轴上都偏保守。
      真正的实测是"把每一片各跑一遍"（脚本每轮都打印自己的实测摘要）。

    ⇒ 取**最慢那一片**作为整个 job 的上限 ⇒ 保守方向正确（宁可多留余量）。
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
        picked = mod._select_entries(entries, [], shard=f"{i}/{shards}")[0]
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


def check(ci_path: Path) -> int:
    """校验预算块 / 上限 / 条数三者的自洽。返回退出码。"""
    if not ci_path.exists():
        print(f"❌ 找不到 ci.yml: {ci_path}")
        return 2
    src = ci_path.read_text(encoding="utf-8")

    problems: list[str] = []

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

    declared = int(budget["entries"])
    baseline = float(budget["baseline_seconds"])
    per_entry = float(budget["per_entry_seconds"])
    safety = float(budget["safety_factor"])
    shards = int(budget.get("shards", 1))

    need = required_minutes(
        baseline_seconds=baseline, per_entry_seconds=per_entry, entries=declared, safety_factor=safety
    )

    print("=== CI 超时预算核对 ===")
    print(f"  注册表条数(AST 实数)      = {entries}")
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
        print(f"  ⭐ 按最慢那片算的需要的上限 = {need} 分钟")

    print(f"  ci.yml 实际 timeout       = {timeout}")

    if entries != declared:
        problems.append(
            f"注册表条数({entries}) 与预算块写的条数({declared}) 不一致 ⇒ "
            f"预算已过时：新增了变异条目却没重算上限"
            f"（新上限 = ceil(( {baseline} + {entries} × {per_entry} ) / 60 × {safety}) = "
            f"{required_minutes(baseline_seconds=baseline, per_entry_seconds=per_entry, entries=entries, safety_factor=safety)} 分钟）"
        )

    if timeout < need:
        problems.append(
            f"timeout-minutes({timeout}) < 按式子算出来的下限({need}) ⇒ "
            f"job 会被 kill，而 kill **不产生失败断言** ⇒ "
            f"看的人会误判成\"某条变异没抓住\""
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
        path = Path(argv[2]) if len(argv) > 2 else CI_YML
        return check(path)
    print(f"未知模式: {mode}（只有 check / calc）")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
