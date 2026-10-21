"""
================================================================
模块名: probe_intent_baseline_compare.py
作用: 意图分类的**基线对照** —— 当前工作区实现 vs HEAD(改造前) 实现
级别: 诊断探针 (probe_*, 不属于产品代码)
运行方式:
  python -m scripts.dev.probe_intent_baseline_compare            # 默认用例集
  python -m scripts.dev.probe_intent_baseline_compare --all      # 全 48 条
================================================================
为什么需要这个探针 (2026-10-21):
  黄金集实跑出现意图准确率 **75%**, 远低于 CI 门禁的 95%。要判断这是
  "本轮重构引入的回归"还是"既有基线", 光看代码不够 —— 必须让**同一批
  问题**分别跑过两条实现, 比对判定结果。

  ⭐ 为什么能跑 HEAD 版:
    HEAD 版的 app/agents/intent.py 依赖的是 app.utils.llm 里**仍然存在**的
    get_llm / structured_output_kwargs, 所以把 HEAD 的源码抽到临时文件、
    用 importlib 单独加载, 它照常能跑 —— 不需要 checkout、不需要动工作区,
    也就不会覆盖用户任何未提交的改动。

  ⭐ 判据:
    · 两条实现的判定**逐条一致** → 本轮改动没有改变分类行为,
      75% 是**既有基线**(门禁不达标是历史问题, 不是回归)
    · 出现**不一致** → 本轮引入了行为漂移, 差异行就是嫌疑点
================================================================
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
GOLDEN_SET = REPO_ROOT / "specs" / "evaluation-golden-set.json"

#: 上一轮实跑里 intent 判错的用例 (先查这些 —— 它们是**差异出现的地方**)
KNOWN_MISSES = ("G004", "G010", "G012", "G013", "G016", "G017", "G020")
#: 判对的用例 (对照组: 防止"两条实现都判错"被误读成"一致即正确")
KNOWN_HITS = ("G001", "G002", "G014", "G021", "G024")


def _load_cases(ids: tuple[str, ...] | None) -> list[dict]:
    data = json.loads(GOLDEN_SET.read_text(encoding="utf-8"))
    cases = data.get("golden_set") or []
    if ids is None:
        return cases
    wanted = set(ids)
    picked = [c for c in cases if c.get("id") in wanted]
    missing = wanted - {c.get("id") for c in picked}
    if missing:
        print(f"[probe] ⚠️ 用例集里没有: {sorted(missing)}")
    return picked


def _load_head_intent_module():
    """把 HEAD 版 app/agents/intent.py 抽到临时文件并加载。

    ⚠️ 只读 git (git show), **不 checkout / 不 stash / 不动工作区**。
    """
    proc = subprocess.run(
        ["git", "show", "HEAD:backend/app/agents/intent.py"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        print("[probe] ❌ 取 HEAD 版 intent.py 失败:")
        print(proc.stderr[-500:])
        return None

    tmp_dir = Path(tempfile.mkdtemp(prefix="vrstaff_head_intent_"))
    src_path = tmp_dir / "intent_head.py"
    src_path.write_text(proc.stdout, encoding="utf-8")

    spec = importlib.util.spec_from_file_location("intent_head_baseline", src_path)
    if spec is None or spec.loader is None:
        print("[probe] ❌ 构造 module spec 失败")
        return None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["intent_head_baseline"] = mod
    spec.loader.exec_module(mod)
    print(f"[probe] HEAD 版 intent.py 已加载: {src_path}")
    return mod


def _ask_current(agent_cls, question: str) -> tuple[str, str]:
    from langchain_core.messages import HumanMessage

    out = agent_cls()({"messages": [HumanMessage(content=question)]})
    return (out.get("intent") or "", out.get("intent_source") or "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="跑全部 48 条")
    args = parser.parse_args()

    cases = _load_cases(None if args.all else (KNOWN_MISSES + KNOWN_HITS))
    print(f"[probe] 用例数: {len(cases)}")

    head_mod = _load_head_intent_module()
    if head_mod is None:
        return 2

    from app.agents.intent import IntentRecognitionAgent

    rows: list[dict] = []
    for case in cases:
        q = case.get("question") or ""
        expected = case.get("expected_intent") or ""
        cur_intent, cur_src = _ask_current(IntentRecognitionAgent, q)
        head_intent, head_src = _ask_current(head_mod.IntentRecognitionAgent, q)
        rows.append({
            "id": case.get("id"),
            "expected": expected,
            "current": cur_intent,
            "current_src": cur_src,
            "head": head_intent,
            "head_src": head_src,
            "same": cur_intent == head_intent,
        })
        print(
            f"  {case.get('id')}: 期望={expected:12s} 当前={cur_intent:12s}"
            f"(src={cur_src:10s}) HEAD={head_intent:12s}(src={head_src:10s})"
            f" {'一致' if cur_intent == head_intent else '★不一致'}"
        )

    n = len(rows)
    cur_ok = sum(1 for r in rows if r["current"] == r["expected"])
    head_ok = sum(1 for r in rows if r["head"] == r["expected"])
    diff = [r["id"] for r in rows if not r["same"]]

    print("\n" + "=" * 68)
    print(f"样本数: {n}")
    print(f"当前实现意图准确率: {cur_ok}/{n} = {cur_ok / n * 100:.1f}%")
    print(f"HEAD  实现意图准确率: {head_ok}/{n} = {head_ok / n * 100:.1f}%")
    print(f"判定不一致的用例: {diff or '无'}")
    if diff:
        print("\n⚠️ 本轮改动改变了意图判定 —— 差异行是嫌疑点。")
        print("   若两条实现准确率也不同, 则本轮引入了回归。")
    else:
        print("\n✅ 两条实现判定**逐条一致** —— 本轮改动没有改变分类行为。")
        print("   (准确率若都低于 95%, 那是**既有基线**, 门禁不达标属历史问题)")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
