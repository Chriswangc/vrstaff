"""
================================================================
模块名: paths.py
作用: 评估集等**仓库级资源**的路径解析
级别: L0 工业基线（与 app/evaluation/runner.py 同级）

设计思路:
  1. ⭐ 为什么不能直接写 `Path(__file__).parent.parent.parent.parent`:
     这类"数父目录"的写法只在**导入路径是规范化的**时候成立。
     而本项目有 20+ 个测试文件写着
     `sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))`
     —— 插进 sys.path 的是**含字面 ".." 的路径**。于是当 `app.*` 被这样
     的条目解析到时, 模块的 `__file__` 里就带着 "..",
     而 `Path` **不会**折叠 ".." (它只去掉 "."), 于是数父目录会数错。

     实测症状: 评估集路径解析成
       backend/tests/evaluation/../specs/evaluation-multihop-set.json
     —— 报错信息看起来像一个合理的路径, 很难一眼看出"是路径算错了",
     而单跑该测试却是绿的 (导入路径不同)。

  2. 正确做法: `Path(__file__).resolve()` 先把 ".." 与符号链接**归一**,
     再向上找**特征目录**(含 specs/ 的那一层)而不是数父目录 ——
     特征目录的语义更明确, 目录结构调整时也不会算错。
================================================================
"""

from pathlib import Path


def repo_root() -> Path:
    """仓库根 (含 `specs/` 的那一层)。

    ⚠️ 必须 resolve() —— 见模块 docstring 第 1 点。
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "specs").is_dir():
            return parent
    # 兜底: 再退一层找 pyproject.toml (仓库根的构建配置)
    for parent in here.parents:
        if (parent / "pyproject.toml").is_file():
            return parent
    raise RuntimeError(
        f"找不到仓库根 (含 specs/ 或 pyproject.toml 的目录): {here}"
    )


def specs_dir() -> Path:
    """仓库的 specs/ 目录 (规约与评估集)。"""
    return repo_root() / "specs"


def spec_file(name: str) -> Path:
    """specs/ 下的某个文件。"""
    return specs_dir() / name
