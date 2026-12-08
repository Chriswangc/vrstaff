#!/usr/bin/env python
"""「L3 中文分词」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
L3 的分词缺陷曾让整条评估层的结论失效（L3 均值 0.2177 / 0 条通过，
而同批答案 L4 是 0.8798 / 42 条通过）—— 而**没有任何守卫**报过。

本脚本对**产品代码**（`app/evaluation/ragas_eval.py`）做真实变异：
改产品代码 → 跑守卫 → 必须变红 → 还原。

五条变异对应五条「中文退化成整串判断」的路径：
  ① 分词器对中文返回**整句一个词**（旧实现）
  ② **不过滤**停用词（「的/了」会让任何文本都"相关"）
  ③ faithfulness 退回「整句是否是上下文的子串」
  ④ answer_relevance 退回「问题整串是否出现在答案里」
  ⑤ context_recall 退回「每行前 15 字是否出现在上下文里」

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` + `packs/` 到
    临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_l3_chinese_tokenization_red.py [--in-place] [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次。

⚠️ 两种模式都要**串行**跑。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

TARGET_FILE = "tests/evaluation/test_l3_chinese_tokenization.py"
RAGAS_REL = "app/evaluation/ragas_eval.py"


def _node(cls: str, name: str) -> str:
    return f"{cls}::{name}"


#: 每条变异：(名称, 目标文件, [(原文, 替换), ...], 期望变红的用例, 守卫文件)
MUTATIONS = [
    (
        "分词器对中文返回整句一个词（旧实现）",
        RAGAS_REL,
        [(
            "    if _JIEBA_OK:\n",
            "    if False:  # 变异: 不用 jieba\n",
        ), (
            "    # 退回：相邻两字一组（比单字准，又不引入依赖）\n"
            "    return [text[i : i + 2] for i in range(len(text) - 1)] or [text]\n",
            "    return [text]  # 变异: 整句一个词\n",
        )],
        _node("TestChineseTokenization", "test_a_chinese_sentence_yields_several_content_words"),
        TARGET_FILE,
    ),
    (
        "不过滤停用词",
        RAGAS_REL,
        [(
            "            if len(word) >= 2 and word not in _STOPWORDS:\n",
            "            if len(word) >= 2:  # 变异: 不过滤停用词\n",
        )],
        _node("TestChineseTokenization", "test_stopwords_are_dropped"),
        TARGET_FILE,
    ),
    (
        "faithfulness 退回整句子串判断",
        RAGAS_REL,
        [(
            "        per_sentence.append(_coverage(tokens, context))\n",
            "        per_sentence.append(1.0 if sentence in context else 0.0)  # 变异: 整串判断\n",
        )],
        _node("TestFaithfulnessOnChinese", "test_a_supported_chinese_answer_scores_high"),
        TARGET_FILE,
    ),
    (
        "answer_relevance 退回整串包含判断",
        RAGAS_REL,
        [(
            "    tokens = tokenize(question)\n"
            "    if not tokens:\n"
            "        return 0.5\n"
            "    return _coverage(tokens, answer)\n",
            "    tokens = tokenize(question)\n"
            "    if not tokens:\n"
            "        return 0.5\n"
            "    return 1.0 if question in answer else 0.0  # 变异: 整串包含\n",
        )],
        _node("TestRelevanceAndRecallOnChinese", "test_answer_relevance_is_non_zero_for_a_matching_answer"),
        TARGET_FILE,
    ),
    (
        "context_recall 退回前 15 字判断",
        RAGAS_REL,
        [(
            "        per_claim.append(_coverage(tokens, context))\n",
            "        per_claim.append(1.0 if claim[:15] in context else 0.0)  # 变异: 前 15 字\n",
        )],
        _node("TestRelevanceAndRecallOnChinese", "test_context_recall_is_non_zero_for_a_covered_answer"),
        TARGET_FILE,
    ),
    (
        "分词退回全局 jieba 实例（顺序依赖）",
        RAGAS_REL,
        [(
            "                _JIEBA_TOKENIZER = jieba.Tokenizer()\n",
            "                _JIEBA_TOKENIZER = jieba  # 变异: 用全局实例\n",
        )],
        _node("TestChineseTokenization", "test_tokenization_is_independent_of_import_order"),
        TARGET_FILE,
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试（Windows 上偶发 OSError 22）。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def _restore(path: Path, original: bytes, mutated: bytes) -> str | None:
    """把产品文件还原成 `original`; 返回一条告警文案（None = 干净还原）。"""
    current = path.read_bytes()
    if current == original:
        return None
    if current != mutated:
        return f"{path}: 探针运行期间该文件被外部改动 ⇒ 已跳过还原（请人工核对）"
    _write_bytes_retry(path, original)
    if path.read_bytes() != original:
        return f"{path}: 还原后校验不一致 ⇒ 请人工核对"
    return None


def _run(test_nodeid: str, cwd: Path, guard_file: str) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{guard_file}::{test_nodeid}",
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
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    """复制一份可运行的 backend 到临时目录（工作树不动）。"""
    tmp = Path(tempfile.mkdtemp(prefix="slice1_l3_tokens_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests", "scripts"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    if (REPO_ROOT / "packs").is_dir():
        shutil.copytree(
            REPO_ROOT / "packs",
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    return tmp


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-place", action="store_true", help="就地变异（默认隔离副本）")
    parser.add_argument("--only", default="", help="只跑序号在逗号分隔列表里的变异")
    args = parser.parse_args()

    mutations = MUTATIONS
    if args.only.strip():
        wanted = {int(x) for x in args.only.replace("，", ",").split(",") if x.strip() != ""}
        mutations = [m for i, m in enumerate(MUTATIONS) if i in wanted]
        if not mutations:
            print(f"没有序号匹配 {sorted(wanted)} 的变异")
            return 2

    failures: list[str] = []
    concurrent: list[str] = []
    touched: dict[str, bytes] = {}
    print("=" * 72)
    print("「L3 中文分词」守卫 自证红探针")
    print(f"模式: {'就地变异' if args.in_place else '隔离副本'}")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root: Path | None = None
    if args.in_place:
        root = BACKEND_ROOT
        cwd = BACKEND_ROOT
    else:
        tmp_root = _make_isolated_copy()
        root = tmp_root / "backend"
        cwd = root

    try:
        for name, rel_path, edits, case, guard_file in mutations:
            path = root / rel_path
            original = path.read_bytes()
            touched.setdefault(rel_path, original)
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
                code, out = _run(case, cwd, guard_file)
            finally:
                warning = _restore(path, original, mutated)
                if warning:
                    concurrent.append(warning)

            # ⚠️ pytest 退出码 4 = no tests ran ⇒ 那是「没跑到」，不是「红」。
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1200:])
            elif code == 4:
                failures.append(f"{name}: pytest 退出码 4（no tests ran）⇒ 假红")
                print(f"[FAIL] {name} —— 没跑到测试（退出码 4）")
                print(out[-1200:])
            else:
                print(f"[RED ] {name} → {case}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-3:]
                for ln in tail:
                    print(f"       {ln}")
    finally:
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

    if root == BACKEND_ROOT:
        for rel_path, original_bytes in touched.items():
            p = root / rel_path
            try:
                now = p.read_bytes()
            except OSError:
                failures.append(f"{rel_path}: 收尾自检读不到文件 ⇒ 请人工核对")
                continue
            if now != original_bytes:
                failures.append(f"{rel_path}: 收尾自检发现文件**未被还原** ⇒ 请人工核对")
    else:
        print("ℹ️ 隔离模式：工作树**一个字节都没动** ⇒ 跳过收尾自检")

    print()
    print("=" * 72)
    if concurrent:
        print(f"⚠️  {len(concurrent)} 个文件在探针运行期间被外部改动 ⇒ 已跳过还原:")
        for c in concurrent:
            print(f"   - {c}")
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条「L3 中文分词」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
