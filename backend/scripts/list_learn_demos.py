"""
================================================================
模块名: list_learn_demos.py
作用: 列出 L1-L5 全部学习 demo, 并校验每个 demo 是否配有测试
级别: 工具脚本(非学习 demo)
对应 SPEC: Phase 9.4 课程完整性 audit 脚本

设计思路:
  1. 解决什么问题:
     → L3 曾经有 8 个 demo 只写了 6 个测试文件, 而 README 仍宣称"全部 TDD"
     → 根因不是忘了写, 而是"有没有测试"没有任何机制去核对
     → 人工数一遍就会漏, 所以把清单做成脚本, 并让它在缺测试时退出码非 0

  2. demo ↔ 测试的配对规则:
     → 实现: app/learn/l{N}_{level}/{demo_id}_{slug}.py
     → 测试: tests/learn_l{N}/test_{demo_id}*.py
     → 只按 demo_id(l1_01 / l3_07 / l5_03)配对, 不要求 slug 完全一致
       —— 测试文件名历史上做过精简(如 l1_01_chatmodel_and_prompt → test_l1_01_chatmodel)

  3. 计数口径:
     → 排除 __init__.py 与下划线开头的辅助模块(如 _demo_client)
     → 只认形如 l{N}_{NN}_{slug}.py 的 demo 文件

使用方式(在 backend 目录下):
    python -m scripts.list_learn_demos          # 打印清单
    python scripts/list_learn_demos             # 等价
    python -m scripts.list_learn_demos --check  # 仅在缺测试时非 0 退出(CI 用)

设计动机:
  - "实现了"不等于"接入了系统": 没有测试的 demo 会在重构时静默腐化
  - 与 audit_learn_docs.py 分工: 那管注释规范, 这里管"实现 ↔ 测试"配对
================================================================
"""

import argparse
import ast
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
LEARN_DIR = BACKEND_ROOT / "app" / "learn"
TESTS_DIR = BACKEND_ROOT / "tests"

# 层级目录 → pytest 测试目录
TEST_DIR_BY_LEVEL = {
    "l1_langchain_basics": "learn_l1",
    "l2_rag_pipeline": "learn_l2",
    "l3_single_agent": "learn_l3",
    "l4_advanced": "learn_l4",
    "l5_typed_judgment": "learn_l5",
}


def _parse_demo_id(filename: str) -> str | None:
    """从 l3_07_loop_protection.py 提取 demo_id(l3_07); 非 demo 文件返回 None"""
    stem = Path(filename).stem
    parts = stem.split("_")
    if len(parts) < 3 or not parts[0].startswith("l"):
        return None
    if not parts[1].isdigit():
        return None
    return f"{parts[0]}_{parts[1]}"


def _read_title(path: Path) -> str:
    """从模块 docstring 的「作用:」行取一句话标题"""
    try:
        doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))) or ""
    except (OSError, UnicodeDecodeError, SyntaxError):
        return ""
    for line in doc.splitlines():
        stripped = line.strip()
        if stripped.startswith("作用:"):
            return stripped.removeprefix("作用:").strip()
    return ""


def find_test_for(demo_id: str, test_dir_name: str) -> Path | None:
    """按 demo_id 前缀查找配对测试文件"""
    candidates = sorted((TESTS_DIR / test_dir_name).glob(f"test_{demo_id}_*.py"))
    return candidates[0] if candidates else None


def collect_demos() -> list[dict]:
    """扫描全部 L 层 demo, 返回 {level, demo_id, module, test, title} 列表"""
    demos: list[dict] = []
    for level_dir in sorted(LEARN_DIR.iterdir()):
        if not level_dir.is_dir() or level_dir.name not in TEST_DIR_BY_LEVEL:
            continue
        test_dir_name = TEST_DIR_BY_LEVEL[level_dir.name]
        for py_file in sorted(level_dir.glob("*.py")):
            if py_file.name == "__init__.py" or py_file.name.startswith("_"):
                continue
            demo_id = _parse_demo_id(py_file.name)
            if demo_id is None:
                continue
            demos.append(
                {
                    "level": level_dir.name.split("_")[0].upper(),
                    "demo_id": demo_id,
                    "module": py_file.relative_to(BACKEND_ROOT).as_posix(),
                    "test": find_test_for(demo_id, test_dir_name),
                    "title": _read_title(py_file),
                }
            )
    return demos


def main() -> int:
    parser = argparse.ArgumentParser(description="列出 L1-L5 学习 demo 并校验测试覆盖")
    parser.add_argument(
        "--check",
        action="store_true",
        help="有 demo 缺测试时以退出码 1 结束(CI 门禁用)",
    )
    args = parser.parse_args()

    demos = collect_demos()
    if not demos:
        print(f"❌ 未找到任何 demo 模块, 请检查目录: {LEARN_DIR}")
        return 1

    by_level: dict[str, list[dict]] = {}
    for demo in demos:
        by_level.setdefault(demo["level"], []).append(demo)

    print("=" * 78)
    print("VRstaff L1-L5 demo 清单(实现 ↔ 测试配对)")
    print("=" * 78)

    missing: list[dict] = []
    for level in sorted(by_level):
        items = by_level[level]
        print(f"\n[{level}] 共 {len(items)} 个 demo")
        for demo in items:
            has_test = demo["test"] is not None
            if not has_test:
                missing.append(demo)
            mark = "OK " if has_test else "缺测"
            test_path = (
                demo["test"].relative_to(BACKEND_ROOT).as_posix() if has_test else "-"
            )
            title = demo["title"]
            if len(title) > 30:
                title = title[:30] + "…"
            print(f"  [{mark}] {demo['demo_id']:<7} {title:<32} → {test_path}")

    total = len(demos)
    covered = total - len(missing)
    print()
    print("=" * 78)
    print(f"demo 总数: {total} | 有测试: {covered} | 缺测试: {len(missing)}")
    print("=" * 78)

    if missing:
        print("\n❌ 以下 demo 缺测试(实现存在但未接入测试体系):")
        for demo in missing:
            print(f"  - {demo['module']}")
        print("\n补测试: RED → GREEN → REFACTOR, 只测 public seam")
        return 1 if args.check else 0

    print("\n✅ 全部 demo 均配有测试")
    return 0


if __name__ == "__main__":
    sys.exit(main())
