"""
================================================================
模块名: audit_learn_docs.py
作用: 审计 L1-L5 学习模块的注释规范完整性
级别: 工具脚本(非学习 demo)
对应 SPEC: Phase 9.4 注释完整度 audit 脚本

设计思路:
  1. 扫描 backend/app/learn/l{1,2,3,4,5}/**/*.py
  2. 每个文件 docstring 必须包含:
     - "级别: L" 关键字(L1/L2/L3/L4/L5)
     - "对应 SPEC" 或 "对应面试题" 关键字
     - "设计思路" + 至少 3 条编号
     - "抽象映射" 或 "LangChain 抽象" 关键字
     - "运行方式" 关键字 + 形如 python -m 的命令
  3. 输出 audit 报告: 通过率 / 缺失项清单
  4. 退出码: 全部通过 → 0,有缺失 → 1

  5. 扫描范围只含"教学面"文件:
     → 跳过 __init__.py(包索引, 不是 demo)
     → 跳过 _ 前缀的辅助模块(如 _demo_client): 它们是传输层/夹具,
       不承担教学职责, 强行要求"运行方式 + 抽象映射"是凑数

使用方式(在 backend 目录下):
    python scripts/audit_learn_docs.py

CI 集成:
    GitHub Actions audit-docs job,失败时阻断 PR

设计动机:
  - 每个学习模块都应有"为什么这样设计"的注释
  - 学习者看代码前先看 docstring 了解设计动机
  - 缺注释的模块会破坏学习体验
  - 自动化审计比人工 review 更可靠
  - ⚠️ 门禁必须是硬的: CI 曾用 `|| echo ::warning::` 降级成警告,
    结果 29 个模块集体缺「运行方式」长期无人发现
================================================================
"""

import re
import sys
from pathlib import Path
from typing import NamedTuple


# ============================================================
# 路径配置
# ============================================================

BACKEND_ROOT = Path(__file__).resolve().parents[1]
LEARN_DIR = BACKEND_ROOT / "app" / "learn"


# ============================================================
# 审计规则
# ============================================================

REQUIRED_KEYWORDS = [
    # (规则名, 至少一个匹配的关键字列表, 描述)
    ("level_marker", ["级别: L"], "模块顶部 docstring 必须包含 '级别: L'"),
    ("spec_reference", ["对应 SPEC", "对应面试题"], "docstring 必须引用 SPEC 章节或面试题"),
    ("design_thinking", ["设计思路"], "docstring 必须包含 '设计思路' 字段"),
    ("abstraction_mapping", ["抽象映射", "LangChain 抽象"], "docstring 必须列出 LangChain/LangGraph 抽象"),
    ("run_method", ["运行方式"], "docstring 必须说明如何运行该模块"),
]


class AuditResult(NamedTuple):
    file: Path
    passed_rules: list[str]
    failed_rules: list[tuple[str, str]]  # (规则名, 描述)


def extract_module_docstring(file_path: Path) -> str:
    """提取 Python 文件的模块级 docstring(必须是文件第一个 statement)"""
    try:
        content = file_path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return ""

    # 简单解析:用 ast 提取模块 docstring
    import ast
    try:
        tree = ast.parse(content)
        docstring = ast.get_docstring(tree)
        return docstring or ""
    except SyntaxError:
        return ""


def check_design_thinking_count(docstring: str) -> bool:
    """检查"设计思路"是否至少有 3 条编号"""
    # 查找 "设计思路" 字段后的内容
    if "设计思路" not in docstring:
        return False

    # 匹配 "1." "2." "3." 或 "1)" 等编号
    # 找到 "设计思路" 之后的编号列表
    pattern = re.compile(r"^\s*[1-9][.)、]", re.MULTILINE)
    matches = pattern.findall(docstring)
    return len(matches) >= 3


def audit_file(file_path: Path) -> AuditResult:
    """审计单个文件"""
    docstring = extract_module_docstring(file_path)
    passed: list[str] = []
    failed: list[tuple[str, str]] = []

    # 检查规则 1-4: 关键字存在
    for rule_name, keywords, description in REQUIRED_KEYWORDS[:4]:
        if any(kw in docstring for kw in keywords):
            passed.append(rule_name)
        else:
            failed.append((rule_name, description))

    # 检查规则 5: 运行方式(关键字 + 形如 python -m 的命令)
    if "运行方式" in docstring and "python -m" in docstring:
        passed.append("run_method")
    else:
        failed.append(
            ("run_method", "docstring 必须包含 '运行方式' + 'python -m ...' 命令"),
        )

    # 额外检查: 设计思路条目数 ≥ 3
    if "design_thinking" in passed and not check_design_thinking_count(docstring):
        failed.append(
            ("design_thinking_count", "设计思路至少 3 条编号(1./2./3.)"),
        )
        if "design_thinking" in passed:
            passed.remove("design_thinking")

    return AuditResult(
        file=file_path,
        passed_rules=passed,
        failed_rules=failed,
    )


def scan_learn_directory() -> list[AuditResult]:
    """扫描 L1-L5 全部教学面 .py 文件"""
    results: list[AuditResult] = []
    for level_dir in sorted(LEARN_DIR.iterdir()):
        if not level_dir.is_dir() or not level_dir.name.startswith("l"):
            continue
        if level_dir.name.startswith("_"):
            continue  # 跳过 _common 等共享包

        # 扫描 level_dir/**/*.py
        for py_file in sorted(level_dir.rglob("*.py")):
            if py_file.name == "__init__.py":
                continue  # __init__.py 不需要完整的 demo docstring
            if py_file.name.startswith("_"):
                continue  # 跳过 _demo_client 等辅助模块(非教学面)
            results.append(audit_file(py_file))

    return results


def print_report(results: list[AuditResult]) -> bool:
    """打印审计报告,返回是否全部通过"""
    if not results:
        print("⚠ 未找到任何 L 层 .py 文件")
        return False

    print("=" * 70)
    print("VRstaff L 层注释规范审计报告")
    print("=" * 70)
    print(f"扫描目录: {LEARN_DIR.relative_to(BACKEND_ROOT.parent)}")
    print(f"扫描文件数: {len(results)}")
    print()

    total_rules = 5  # REQUIRED_KEYWORDS + run_method
    max_score = len(results) * total_rules

    actual_score = 0
    failed_files: list[AuditResult] = []

    for result in results:
        score = len(result.passed_rules)
        actual_score += score
        rel_path = result.file.relative_to(BACKEND_ROOT.parent)

        if result.failed_rules:
            failed_files.append(result)
            print(f"  ✗ {rel_path} ({score}/{total_rules})")
            for rule_name, desc in result.failed_rules:
                print(f"      - 缺失: {rule_name} — {desc}")
        else:
            print(f"  ✓ {rel_path} ({score}/{total_rules})")

    print()
    print("=" * 70)
    pass_rate = actual_score / max_score if max_score > 0 else 0
    print(f"通过率: {actual_score}/{max_score} = {pass_rate:.1%}")
    print(f"通过文件: {len(results) - len(failed_files)}/{len(results)}")
    print("=" * 70)

    if failed_files:
        print()
        print("❌ 审计未通过,需补齐以下文件的注释规范:")
        for f in failed_files:
            rel = f.file.relative_to(BACKEND_ROOT.parent)
            missing = ", ".join(name for name, _ in f.failed_rules)
            print(f"  - {rel}: 缺 {missing}")
        return False

    print()
    print("✅ 全部 L 层模块注释规范完整")
    return True


def main() -> int:
    """主入口"""
    if not LEARN_DIR.exists():
        print(f"❌ 找不到 learn 目录: {LEARN_DIR}")
        return 1

    results = scan_learn_directory()
    success = print_report(results)
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
