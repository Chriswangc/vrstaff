"""
================================================================
模块名: code_search.py
作用: ripgrep 封装 — Agent 通过此模块在 D:\\kd-codeplace 搜索代码符号

设计思路:
  1. 为什么用 ripgrep (rg) 而非 Python grep？
     → rg 速度数量级领先（< 100ms 扫 10GB），支持 JSON 输出便于解析
     → 支持 .gitignore 自动忽略测试/构建产物，搜索结果更精准
     → Windows 二进制版（ripgrep.exe）随 Git for Windows 自带
  2. subprocess 优于 Python ripgrep 库：
     → 跨平台 subprocess.run() 简单可靠，Python 库封装反而引入新依赖
     → 异常处理清晰（return code + stderr）
  3. 优雅降级：
     → rg 不可用 → 退化为 Python 字符串搜索（仅扫 .java/.py 文件）
     → 不阻塞 Agent，但搜索速度明显变慢
================================================================
"""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any


def is_ripgrep_available() -> bool:
    """检查系统是否安装了 ripgrep（Windows 上 Git for Windows 自带 rg.exe）"""
    return shutil.which("rg") is not None


def search_code(
    query: str,
    repo_path: str | None = None,
    repo_scope: str = "all",
    file_types: list[str] | None = None,
    max_results: int = 10,
) -> list[dict[str, Any]]:
    """
    在代码仓库中搜索关键词

    参数:
        query: 搜索关键词（类名/方法名/接口路径/异常类名/错误码）
        repo_path: 仓库根目录（默认读 settings.CODE_REPO_PATH）
        repo_scope: 仓库范围过滤（all 或仓库名如 beijingRoastDuck）
        file_types: 文件类型过滤（如 [".java", ".xml"]）
        max_results: 最大返回条数

    返回:
        [{"file_path", "line_number", "snippet", "match_type"}, ...]
        match_type: "class" | "method" | "interface" | "file" | "text"
    """
    from app.config import settings

    if repo_path is None:
        repo_path = settings.CODE_REPO_PATH

    repo_root = Path(repo_path)
    if not repo_root.exists():
        raise FileNotFoundError(f"代码仓库路径不存在: {repo_path}")

    # ripgrep 可用 → JSON 输出高效搜索
    if is_ripgrep_available():
        return _search_with_ripgrep(
            query, repo_root, repo_scope, file_types or [], max_results
        )

    # ripgrep 不可用 → 退化为 Python 字符串扫描
    return _search_with_python_fallback(
        query, repo_root, repo_scope, file_types or [], max_results
    )


def _search_with_ripgrep(
    query: str,
    repo_root: Path,
    repo_scope: str,
    file_types: list[str],
    max_results: int,
) -> list[dict[str, Any]]:
    """使用 ripgrep JSON 输出搜索"""
    cmd = [
        "rg",
        "--json",          # JSON Lines 输出
        "-n",              # 显示行号
        "--no-heading",    # 不输出文件名作为标题
        "-S",              # 智能大小写（默认大小写敏感）
        "--max-columns", "200",  # 截断过长行
        "-g", "!node_modules",  # 排除常见依赖/构建目录
        "-g", "!target",
        "-g", "!build",
        "-g", "!dist",
    ]

    # 文件类型过滤
    if file_types:
        cmd.extend(["-g", "*.java"] if file_types == [".java"] else ["-g", "{" + ",".join(file_types) + "}"])

    # 仓库范围过滤（rg --path-separator 在 Windows 上要 /）
    if repo_scope != "all":
        cmd.extend(["-g", f"*{repo_scope}*"])

    # ⭐ 模式必须用 -e 显式给出, 并用 -- 结束选项解析 (2026-12-05 评审修复, P1)。
    #   此前 query 是**裸位置参数**: 以 `-` 开头的 query 会被 rg 当成选项执行 ——
    #   例如 `--pre=<命令>` 让 rg 为每个被搜索的文件运行该命令。query 来自 LLM 的
    #   工具调用 (diagnostic_tools.search_code_tool), 一段被检索到的提示词注入
    #   就能走到这里。`-e` 让模式始终是模式, `--` 之后的参数不再被解析成选项。
    cmd.extend(["-e", query, "--", str(repo_root)])

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
            encoding="utf-8",
            errors="ignore",
        )
    except subprocess.TimeoutExpired:
        return []

    results = []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue

        if event.get("type") != "match":
            continue

        data = event["data"]
        file_path_obj = Path(data["path"]["text"])
        try:
            line_number = int(data["line_number"])
        except (KeyError, ValueError):
            continue
        line_text = data["lines"]["text"].strip()

        # 计算相对仓库的路径（避免暴露绝对路径）
        try:
            rel_path = file_path_obj.relative_to(repo_root)
        except ValueError:
            rel_path = file_path_obj

        results.append({
            "file_path": str(rel_path).replace("\\", "/"),
            "line_number": line_number,
            "snippet": line_text,
            "match_type": _infer_match_type(line_text),
        })

        if len(results) >= max_results:
            break

    return results


def _search_with_python_fallback(
    query: str,
    repo_root: Path,
    repo_scope: str,
    file_types: list[str],
    max_results: int,
) -> list[dict[str, Any]]:
    """ripgrep 不可用时的 Python 字符串扫描降级"""
    if file_types is None:
        file_types = [".java", ".py", ".xml", ".yml", ".yaml"]

    if repo_scope != "all":
        search_root = repo_root / repo_scope
        if not search_root.exists():
            search_root = repo_root
    else:
        search_root = repo_root

    results = []
    query_lower = query.lower()

    for file_path in search_root.rglob("*"):
        if not file_path.is_file():
            continue
        if file_path.suffix not in file_types:
            continue
        # 跳过常见的构建/依赖目录
        if any(part in file_path.parts for part in ("node_modules", ".git", "target", "build", "dist")):
            continue

        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue

        for line_number, line in enumerate(content.splitlines(), start=1):
            if query_lower in line.lower():
                try:
                    rel_path = file_path.relative_to(repo_root)
                except ValueError:
                    rel_path = file_path
                results.append({
                    "file_path": str(rel_path).replace("\\", "/"),
                    "line_number": line_number,
                    "snippet": line.strip(),
                    "match_type": _infer_match_type(line),
                })
                if len(results) >= max_results:
                    return results

    return results


def _infer_match_type(line: str) -> str:
    """从匹配行推断匹配类型（用于 Agent 优先级判断）"""
    line_stripped = line.strip()
    if "class " in line_stripped or "interface " in line_stripped:
        return "class"
    if "def " in line_stripped or "function " in line_stripped or "(" in line_stripped and ")" in line_stripped:
        return "method"
    if line_stripped.startswith("@"):
        return "annotation"
    if "Controller" in line_stripped or "Service" in line_stripped or "Mapper" in line_stripped:
        return "class"
    return "text"


def _validate_file_path(file_path: str, repo_path: str) -> Path:
    """
    校验 file_path 落在 repo_path 之内 (P0-06 路径穿越防护).

    拒绝: 绝对路径 / 含 .. 的相对路径 / symlink 解析后跳出仓库。
    返回解析后的绝对路径。
    """
    repo_root = Path(repo_path).resolve()
    # ⚠️ Windows 盘符路径在 POSIX 上 `Path.is_absolute()` 为 False ⇒
    #   会把它当相对路径拼进仓库再报「文件不存在」（而不是拒绝）
    #   ⇒ 跨平台显式识别盘符/UNC（`PureWindowsPath.is_absolute()`）。
    from pathlib import PureWindowsPath

    if file_path.startswith(("\\\\", "//")) or PureWindowsPath(file_path).is_absolute():
        raise ValueError(f"absolute path 不允许: {file_path}")
    candidate = Path(file_path)
    if candidate.is_absolute():
        raise ValueError(f"absolute path 不允许: {file_path}")
    if ".." in candidate.parts:
        raise ValueError(f"path traversal 不允许: {file_path}")
    full_path = (repo_root / candidate).resolve()
    try:
        full_path.relative_to(repo_root)
    except ValueError:
        raise ValueError(f"path 逃逸出仓库 (traversal): {file_path}") from None
    return full_path


def read_file_lines(
    file_path: str,
    start_line: int,
    end_line: int,
    repo_path: str | None = None,
) -> str:
    """
    读取代码文件的指定行范围

    参数:
        file_path: 相对仓库的路径（如 "src/main/java/.../Controller.java"）
        start_line: 起始行号（1-based）
        end_line: 结束行号（inclusive）
        repo_path: 仓库根目录

    返回:
        带行号的代码文本
    """
    from app.config import settings

    if repo_path is None:
        repo_path = settings.CODE_REPO_PATH

    # P0-06: 路径穿越防护。
    # ⚠️ 必须**使用返回值**，不能校验完就丢掉再自己拼一次:
    #   `_validate_file_path` 返回的是 resolve() 之后的绝对路径(已展开 symlink)。
    #   重新 `Path(repo_path) / file_path` 拼出来的是**未解析**的路径 —— 两者
    #   在 repo_path 本身是 symlink/相对路径 时指向不同位置, 于是"校验通过"
    #   与"实际读取"落在两个文件上, 防护等于没有。校验与使用必须是同一个值。
    full_path = _validate_file_path(file_path, repo_path)
    if not full_path.exists():
        raise FileNotFoundError(f"文件不存在: {full_path}")

    lines = full_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    start = max(0, start_line - 1)
    end = min(len(lines), end_line)

    result_lines = []
    for i in range(start, end):
        line_num = i + 1
        result_lines.append(f"{line_num:4d}  {lines[i]}")

    return "\n".join(result_lines)
