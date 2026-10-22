"""仓库文件集合的**权威查询**（git 视角）。

"仓库里有什么"的准确定义是：**git 会把它提交进去的文件**。

两个消费者：

  · ``backend/scripts/dev/scan_secrets.py`` —— 密钥扫描的范围
  · ``backend/tests/test_docs_interview_numbers_guard.py`` —— 文档数字对账的范围

⚠️ 为什么不直接遍历文件系统：
``backend/.env``（本来就该放真 Key）、``.mimosa/`` / ``.review/`` /
``.workbuddy/``（外部工具会话状态）、``node_modules/`` —— 这些都**不属于仓库**，
遍历它们只会带来假阳性与无谓耗时。``.gitignore`` 已经把它们排除在外，
git 知道答案，不必自己猜。

⚠️ 为什么不在这里做任何"内容"判断：
本模块只回答"哪些文件属于仓库"，**不读内容**。内容判断是各扫描器自己的事。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

#: 仓库根 = backend/scripts/dev/repo_files.py 的上溯 3 层
REPO_ROOT = Path(__file__).resolve().parents[3]


def git_tracked_files(root: Path | None = None) -> list[str]:
    """返回"会被提交进仓库"的相对路径列表（posix 分隔符）。

    ``--cached`` = 已跟踪；
    ``--others --exclude-standard`` = 未跟踪但没被 .gitignore 忽略
    （= 下一次 commit 会带进去的）。

    失败时**响亮地抛错**：范围拿不到 = 扫描形同虚设，
    静默返回空列表会让守卫变成"永远绿"的摆设。
    """
    base = Path(root) if root is not None else REPO_ROOT
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=str(base),
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "git ls-files 执行失败，无法确定仓库文件范围 "
            f"(returncode={result.returncode}): "
            f"{result.stderr.decode('utf-8', 'replace')[:200]}"
        )
    out: list[str] = []
    for raw in result.stdout.split(b"\x00"):
        if not raw:
            continue
        out.append(raw.decode("utf-8", "surrogateescape").replace("\\", "/"))
    return out
