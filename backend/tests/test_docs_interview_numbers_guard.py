"""
================================================================
测试: 文档里的数字不得与权威来源漂移 (F-2)
================================================================
为什么需要这条守卫
------------------------------------------------------------------
`docs/interview/README.md` 是**要拿出去讲的**作战手册，里面的数字是卖点。
但硬写的数字会随每批迭代悄悄过期 —— 实测漂移：

  · "2554 条后端测试" → 实际 2717 条（**低估**，且没人知道它过期了）
  · "755 tests + 门禁" / "确认 755+ 全绿" → 同一个数，早就差了几倍
  · "323 条前端测试" → 实际已 300+

看着是小事，但它是**唯一一份会被面试官当场追问的文档**。
说错一个数字，比少讲一个功能更伤。

⭐ 做法：不是"再抄一遍当前数字"，而是**让数字指向权威来源**
------------------------------------------------------------------
  · 黄金集条数 → `specs/evaluation-golden-set.json`（精确值，48 + 9）
  · 图节点数   → **运行时**编译出来的图（精确值，19 个业务节点）
  · 后端测试数 → `pytest tests/ --collect-only -q`（下界）
  · 前端测试数 → `frontend/tests/**` 里 `it(`/`test(` 的静态计数（下界）

⚠️ 为什么测试条数用**下界**（"2600+ 条"）而不是精确值：
精确值每加一条测试就过期 → 每批都要改文档 → 改到最后没人改 → 又是漂移。
下界只在**文档吹大了**时才红（实际 < 声称），而**长测试永远不红**。
守卫要卡的是"说谎"，不是"数字变老"。

⚠️ 数字声明必须用**下界写法**（"N+ 条"）：守卫的正则只认这种形式。
   谁把它改成精确值，守卫会要求改回来 —— 因为精确值必然漂移。
================================================================
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts.dev.repo_files import git_tracked_files  # noqa: E402

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent

INTERVIEW_README = REPO_ROOT / "docs" / "interview" / "README.md"
GLOSSARY = REPO_ROOT / "docs" / "learning" / "glossary.md"
GOLDEN_SET_JSON = REPO_ROOT / "specs" / "evaluation-golden-set.json"

#: 前端测试用例的静态计数模式（vitest 的 it() / test()）
_FRONTEND_CASE_RE = re.compile(r"\b(?:it|test)\s*\(")

#: 后端收集条数缓存（一次 pytest 收集要 20 秒左右，别重复跑）
_collected_cache: int | None = None


def _read(path: Path) -> str:
    assert path.is_file(), f"权威来源/被守护的文档不存在: {path}"
    return path.read_text(encoding="utf-8")


def _claims(path: Path, pattern: str, label: str) -> list[int]:
    """抽出文档里所有该类数字声明（可能多处提及，必须一致）。"""
    values = [int(m.group(1)) for m in re.finditer(pattern, _read(path))]
    assert values, (
        f"{path.relative_to(REPO_ROOT).as_posix()} 里找不到「{label}」的数字声明"
        f"(查找式 {pattern}) —— 守卫必须能定位到它声明的数字，"
        "否则这条守卫会变成'永远绿'的摆设。"
    )
    assert len(set(values)) == 1, (
        f"{path.relative_to(REPO_ROOT).as_posix()} 里「{label}」的数字不一致: {values}"
        " —— 同一件事在文档里说了好几个数，读者会挑一个最离谱的记。"
    )
    return values


def _golden_counts() -> tuple[int, int]:
    data = json.loads(_read(GOLDEN_SET_JSON))
    return len(data["golden_set"]), len(data["task_cases"])


def _graph_business_node_count() -> int:
    """运行时编译出来的图里，**业务节点**的数量（不含 __start__/__end__）。

    ⭐ 切片 1（2026-12-06）：图从「旧 20 节点编排」换成**单 agent 内核**
    （`app/kernel/router.py`），节点数的事实来源随之改指内核图。
    """
    from app.kernel.router import get_kernel_graph

    nodes = get_kernel_graph().get_graph().nodes
    return len([name for name in nodes if name not in ("__start__", "__end__")])


def _backend_collected_count() -> int:
    """`pytest --collect-only` 的实际收集条数（权威值）。"""
    global _collected_cache
    if _collected_cache is None:
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "tests/",
                    "--collect-only",
                    "-q",
                    "-p",
                    "no:cacheprovider",
                ],
                cwd=str(BACKEND_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=600,
            )
        except subprocess.TimeoutExpired as exc:
            # ⭐ 超时必须**响亮地失败**, 不能挂死:
            #   挂死时 CI 只会留下"job 超时"的日志、**没有一条失败断言**,
            #   看的人会误判成"某条用例不稳定" —— 而真因是收集期卡在
            #   某个不可达的路径上(本机实测: 隔离副本没有 .env 时,
            #   运行时路径回落到每 16 秒复位一次的 D: 外接盘, 读操作
            #   **永不返回**而不是抛异常)。
            raise AssertionError(
                "pytest --collect-only 超过 600s 未返回 —— 收集期卡住了。"
                "\n大概率是运行时路径回落到了不可达的盘(隔离副本缺 .env 时"
                "会回落到 D:/vrstaff-data)。"
                "\n修法: 给这次运行补齐 6 个运行时路径的环境变量"
                "(MODELS_DIR / BM25_INDEX_PATH / SQLITE_PATH / "
                "CHECKPOINT_DB_PATH / UPLOAD_DIR / WORKSPACE_DIR),"
                "\n**不要**设 VRSTAFF_DATA_DIR(设了根会按派生规则覆盖"
                "conftest 的每测试隔离)。"
            ) from exc
        match = re.search(r"(\d+)\s+tests? collected", proc.stdout)
        assert match, (
            "pytest --collect-only 没给出收集条数（守卫无法判断文档有没有吹大）:\n"
            f"--- stdout ---\n{proc.stdout[-2000:]}\n--- stderr ---\n{proc.stderr[-2000:]}"
        )
        _collected_cache = int(match.group(1))
    return _collected_cache


def _frontend_static_test_count() -> int:
    """前端测试文件的静态用例计数。

    ⚠️ 这是**保守下界**：静态计数 ≤ vitest 实际跑的用例数
    （参数化/条件渲染会产生更多实际用例）。
    所以用它守"文档不能吹大"是安全的；反过来守"文档不能吹小"则不成立 ——
    那正是我们要的：**只卡说谎，不管数字变老**。

    只数 **git 跟踪** 的文件：未提交的文件随时会消失，
    把它们算进来等于让守卫依赖别人工作区里的临时状态。

    ⭐ 2026-10-29 批次 8-E: "git 跟踪" 但**工作区已删**同样是正常状态
    （删了还没提交）⇒ 它对用例数的贡献是 **0**，不是"读文件失败"。
    之前直接 `read_text` ⇒ `FileNotFoundError` ⇒ 整条守卫因为
    「别人删了个文件」而红，而错因完全指不到真因。
    ⇒ 纪律：**统计类守卫遇到"条目不存在"要当 0 处理，不是当错误处理**。
    """
    total = 0
    for rel in git_tracked_files(REPO_ROOT):
        if not rel.startswith("frontend/tests/"):
            continue
        if not rel.endswith((".ts", ".tsx")):
            continue
        path = REPO_ROOT / rel
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        total += len(_FRONTEND_CASE_RE.findall(text))
    return total


# ============================================================
# T1: 黄金集条数
# ============================================================

def test_golden_set_counts_in_docs_match_authoritative_json():
    """文档里的黄金集条数必须等于 `specs/evaluation-golden-set.json` 的实际条数。"""
    golden_count, task_count = _golden_counts()

    claimed_golden = _claims(INTERVIEW_README, r"(\d+)\s*条意图黄金集", "意图黄金集条数")[0]
    claimed_task = _claims(INTERVIEW_README, r"(\d+)\s*条任务黄金集", "任务黄金集条数")[0]

    assert claimed_golden == golden_count, (
        f"文档说 {claimed_golden} 条意图黄金集，实际 "
        f"{GOLDEN_SET_JSON.relative_to(REPO_ROOT).as_posix()} 里是 {golden_count} 条"
    )
    assert claimed_task == task_count, (
        f"文档说 {claimed_task} 条任务黄金集，实际 "
        f"{GOLDEN_SET_JSON.relative_to(REPO_ROOT).as_posix()} 里是 {task_count} 条"
    )


# ============================================================
# T2: 图节点数
# ============================================================

def test_graph_node_count_in_docs_matches_real_graph():
    """文档里的图节点数必须等于**运行时**那张图的业务节点数。"""
    actual = _graph_business_node_count()

    readme_claim = _claims(INTERVIEW_README, r"图\((\d+)\s*节点\)", "图节点数")[0]
    glossary_claim = _claims(GLOSSARY, r"(\d+)\s*节点图\s*流水线", "图节点数")[0]

    assert readme_claim == actual, (
        f"docs/interview/README.md 说图有 {readme_claim} 个节点，实际 {actual} 个"
    )
    assert glossary_claim == actual, (
        f"docs/learning/glossary.md 说图有 {glossary_claim} 个节点，实际 {actual} 个"
    )


# ============================================================
# T3: 后端测试条数（只卡吹大，不管变老）
# ============================================================

def test_backend_test_count_claim_is_not_inflated():
    """文档声称的后端测试条数（下界）不得超过实际收集条数。"""
    claimed = _claims(INTERVIEW_README, r"(\d+)\+\s*条后端测试", "后端测试条数")[0]
    actual = _backend_collected_count()
    assert actual >= claimed, (
        f"文档说 {claimed}+ 条后端测试，实际只收集到 {actual} 条 —— 吹大了。"
        "数字只准用下界写法（'N+ 条'），且 N 不得大于实际收集条数。"
    )


# ============================================================
# T4: 前端测试条数（只卡吹大，不管变老）
# ============================================================

def test_frontend_test_count_claim_is_not_inflated():
    """文档声称的前端测试条数（下界）不得超过实际静态用例计数。"""
    claimed = _claims(INTERVIEW_README, r"(\d+)\+\s*条前端测试", "前端测试条数")[0]
    actual = _frontend_static_test_count()
    assert actual >= claimed, (
        f"文档说 {claimed}+ 条前端测试，实际静态计数只有 {actual} 条 —— 吹大了。"
        "数字只准用下界写法（'N+ 条'），且 N 不得大于实际计数。"
    )
