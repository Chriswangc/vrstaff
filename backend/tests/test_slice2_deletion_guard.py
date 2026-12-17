"""
=============================================================
守卫: 切片 2 · 2e 的**删除清单**必须真的删干净了
=============================================================

⭐ 为什么要有这条守卫（背景）:
  规约 `specs/anthropic-alignment-refactor-spec.md:363` 给切片 2 列了一份
  删除清单。删除这件事**最容易「看起来删了」**：
    · 文件删了，但某个脚本/测试还在引用它 ⇒ 运行时才炸（或者更糟：被静默跳过）；
    · 死旋钮从 `app/config.py` 摘了，但另有一份同义常量在别处；
    · 前端不画手绘头像了，但 CSS 里还留着 6 组岗位色（前端**仍然知道有哪些岗位**）；
    · 变异注册表里还有一条锚在**已删文件**上 ⇒ 那条变异是 no-op，
      看起来「注册表全绿」，实际上那条性质**没人守**。
  ⇒ 这条守卫把「删了」变成**可执行的性质**，而不是一次性动作。

本守卫守的四条性质:
  D1 旧编排的**死旋钮**不在配置里了（判据 = 那 6 个名字一个都不许出现）
  D2 **演示 MCP server**只剩内核内置的两个（写死的岗位专属工具退场）
  D3 仓库代码里**不再引用**被删掉的脚本/状态文件（删了但还被引用 = 没删干净）
  D4 前端**零岗位专属美术**：没有手绘头像注册表、没有办公室坐姿像注册表、
     tokens.css 里没有按岗位分叉的颜色
  D5 变异注册表里**每一条**变异的目标文件都存在（锚点失效 = 静默失效）

⭐⭐ 判据写成**纯函数** + **反向自检**:
  · 纯函数（`_problems_*`）⇒ 反向自检能直接喂坏数据, 证明判据**能报出问题**;
  · 反向自检（`test_detects_*`）缺了, 这条守卫就只是「永远绿」的许愿。

⚠️ 这些判据必须能**变红**才算有效守卫:
  探针 `scripts/dev/probe_slice2_deletion_red.py` 逐条变异产品代码 ⇒ 必须红。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
FRONTEND_SRC = REPO_ROOT / "frontend" / "src"
MCP_DIR = BACKEND_ROOT / "mcp_servers"
CONFIG_PATH = BACKEND_ROOT / "app" / "config.py"

#: 旧编排的 6 个**零读者**旋钮（切片 2 · 2e-1 摘除）。
#: ⭐ 判据 = **名字**一个都不许再出现 —— 名字复活 = 那条旧路径可能复活。
DEAD_KNOBS: tuple[str, ...] = (
    "CHIEF_CONSULT_ENABLED",
    "CHIEF_CONSULT_MAX_ROUNDS",
    "SUPERVISOR_DIRECT_ROUTE_ENABLED",
    "SUPERVISOR_DIRECT_MIN_CONFIDENCE",
    "SUPERVISOR_MAX_HOPS",
    "EMPLOYEE_HANDOFF_STRATEGY",
)

#: 被删掉的演示 MCP server 脚本 + 它们的公共层。
DELETED_SERVER_FILES: tuple[str, ...] = (
    "finance_server.py",
    "hr_server.py",
    "ops_server.py",
    "sales_server.py",
    "_common.py",
)

#: `backend/mcp_servers/` 下**允许**剩下的东西（内核内置两个 + 路径校验模块 + 状态目录）。
ALLOWED_MCP_FILES: frozenset[str] = frozenset(
    {
        "workspace_server.py",
        "shell_server.py",
        "_workspace.py",
        "state",
        "__pycache__",
    }
)

#: 前端**不许**出现的岗位专属美术符号。
ART_ASSET_SYMBOLS: tuple[str, ...] = (
    "EMPLOYEE_AVATARS",
    "hasHandDrawnAvatar",
    "OFFICE_PEOPLE",
    "officePersonArt",
    "src/assets/employees",
)

#: 仓库代码里**不许**再出现的「被删文件路径」片段。
#: ⚠️ 只扫**代码**（app/scripts/tests/frontend 源码与用例）——
#:   历史文档（CHANGELOG / deliverables / specs）记的是「当时发生过什么」,
#:   那是**历史**, 不是引用 ⇒ 不在扫描范围内。
DELETED_PATH_FRAGMENTS: tuple[str, ...] = (
    "finance_server.py",
    "hr_server.py",
    # ⚠️ 必须带目录前缀：只写 `ops_server.py` 会误伤包内的
    #    `packs/equipment_ops/tools/work_order_ops_server.py`（子串包含）。
    "mcp_servers/ops_server.py",
    "sales_server.py",
    "mcp_servers/_common.py",
    "state/finance.json",
)

#: 要扫描「有没有引用被删文件」的目录（相对仓库根）。
CODE_SCAN_DIRS: tuple[str, ...] = (
    "backend/app",
    "backend/scripts",
    "backend/tests",
    "backend/tests_e2e",
    "frontend/src",
    "frontend/tests",
    "frontend/e2e",
)

#: ⭐ **自豁免**: 本守卫与它的自证红探针**必须**写得出被删掉的名字
#:   （否则没法构造变异、也没法写反向自检）⇒ 这两个文件不在引用扫描范围内。
#:   ⚠️ 这是**显式**的例外（写在代码里, 不是靠运气）—— 除此之外任何文件
#:   提到被删脚本的名字都算违规。
SELF_EXEMPT_RELS: frozenset[str] = frozenset(
    {
        "backend/tests/test_slice2_deletion_guard.py",
        "backend/scripts/dev/probe_slice2_deletion_red.py",
    }
)


# ------------------------------------------------------------
# 纯函数判据（反向自检直接调用它们）
# ------------------------------------------------------------


def dead_knob_problems(config_text: str) -> list[str]:
    """配置里还有旧编排的死旋钮 ⇒ 报出来。

    ⚠️ 只看**代码行**: `config.py` 里那些名字**故意**留在注释里 ——
      「这个旋钮为什么被删」是这段注释存在的全部理由 ⇒ 按名字判死会
      把那段解释也一起判死 ⇒ 那是把**文档**误判成**旋钮**。
    """
    problems: list[str] = []
    for name in DEAD_KNOBS:
        if re.search(rf"\b{re.escape(name)}\b", _code_lines(config_text)):
            problems.append(f"app/config.py 里还有死旋钮 {name}")
    return problems


def _code_lines(text: str) -> str:
    """去掉**整行注释**（只去掉整行都是注释的那些行）。

    ⚠️ 只去整行注释, 不去行尾注释: 行尾注释仍可能挂着「一个旋钮的名字」，
    而整行注释在这份配置里全是「为什么删」的说明。
    """
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def mcp_dir_problems(mcp_dir: Path) -> list[str]:
    """`backend/mcp_servers/` 下出现了不该有的文件 ⇒ 报出来。"""
    problems: list[str] = []
    if not mcp_dir.exists():
        problems.append(f"{mcp_dir} 不存在 —— 内置 server 的脚本目录不该消失")
        return problems
    for path in sorted(mcp_dir.rglob("*")):
        if path.is_dir():
            continue
        rel = path.relative_to(mcp_dir).as_posix()
        top = rel.split("/", 1)[0]
        if top in ALLOWED_MCP_FILES:
            continue
        problems.append(f"mcp_servers/ 下出现了不该有的文件: {rel}")
    return problems


def art_asset_problems(files: dict[str, str]) -> list[str]:
    """前端源码里出现了岗位专属美术资产 ⇒ 报出来。

    :param files: 相对路径 → 文件正文
    """
    problems: list[str] = []
    for rel, text in files.items():
        for symbol in ART_ASSET_SYMBOLS:
            if symbol in text:
                problems.append(f"{rel} 里还有岗位专属美术资产: {symbol}")
    return problems


def token_problems(css_text: str) -> list[str]:
    """tokens.css 里还有按岗位分叉的颜色 ⇒ 报出来。"""
    return [f"tokens.css 里还有岗位色声明: {m}" for m in re.findall(r"--emp-[a-z-]+\s*:", css_text)]


def deleted_reference_problems(files: dict[str, str]) -> list[str]:
    """代码里还在引用被删掉的脚本/状态文件 ⇒ 报出来。"""
    problems: list[str] = []
    for rel, text in files.items():
        for fragment in DELETED_PATH_FRAGMENTS:
            if fragment in text:
                problems.append(f"{rel} 还在引用被删掉的东西: {fragment}")
    return problems


def registry_target_problems(entries: list) -> list[str]:
    """变异注册表里**目标文件不存在**的条目 ⇒ 报出来（锚点静默失效）。"""
    problems: list[str] = []
    for entry in entries:
        label, target = entry[0], entry[1]
        if not Path(target).exists():
            problems.append(f"变异的目标文件不存在: {label} :: {target}")
    return problems


# ------------------------------------------------------------
# 采集（读盘）
# ------------------------------------------------------------


def _read_frontend_sources() -> dict[str, str]:
    out: dict[str, str] = {}
    for path in sorted(FRONTEND_SRC.rglob("*")):
        if not path.is_file() or path.suffix not in {".ts", ".tsx", ".css"}:
            continue
        out[path.relative_to(REPO_ROOT).as_posix()] = path.read_text(encoding="utf-8")
    return out


def _read_code_tree() -> dict[str, str]:
    out: dict[str, str] = {}
    for rel_dir in CODE_SCAN_DIRS:
        base = REPO_ROOT / rel_dir
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in {".py", ".ts", ".tsx"}:
                continue
            rel = path.relative_to(REPO_ROOT).as_posix()
            if rel in SELF_EXEMPT_RELS:
                continue
            out[rel] = path.read_text(encoding="utf-8")
    return out


# ------------------------------------------------------------
# D1 —— 旧编排死旋钮
# ------------------------------------------------------------


def test_config_has_no_dead_orchestration_knobs():
    """6 个死旋钮的名字一个都不许再出现在配置里。"""
    problems = dead_knob_problems(CONFIG_PATH.read_text(encoding="utf-8"))
    assert problems == [], "旧编排的死旋钮还在配置里:\n  - " + "\n  - ".join(problems)


# ------------------------------------------------------------
# D2 —— 演示 MCP server 退场
# ------------------------------------------------------------


def test_demo_mcp_servers_are_gone():
    """`backend/mcp_servers/` 只剩内核内置的两个 + 路径校验模块。"""
    problems = mcp_dir_problems(MCP_DIR)
    assert problems == [], "演示 MCP server 还在:\n  - " + "\n  - ".join(problems)


# ------------------------------------------------------------
# D3 —— 不再引用被删掉的东西
# ------------------------------------------------------------


def test_no_code_references_the_deleted_files():
    """代码里不许再引用被删的脚本/状态文件。"""
    problems = deleted_reference_problems(_read_code_tree())
    assert problems == [], "有代码还在引用被删掉的东西:\n  - " + "\n  - ".join(problems)


# ------------------------------------------------------------
# D4 —— 前端零岗位专属美术
# ------------------------------------------------------------


def test_frontend_has_no_role_specific_art_assets():
    """前端源码里不许有手绘头像注册表 / 办公室坐姿像注册表。"""
    problems = art_asset_problems(_read_frontend_sources())
    assert problems == [], "前端又持有岗位专属美术资产:\n  - " + "\n  - ".join(problems)


def test_tokens_have_no_role_specific_colors():
    """tokens.css 里不许有按岗位分叉的颜色（前端不该知道有哪些岗位）。"""
    css = (FRONTEND_SRC / "styles" / "tokens.css").read_text(encoding="utf-8")
    problems = token_problems(css)
    assert problems == [], "岗位色又回来了:\n  - " + "\n  - ".join(problems)


# ------------------------------------------------------------
# D5 —— 变异注册表的锚点不许指向已删文件
# ------------------------------------------------------------


def test_mutation_registry_targets_all_exist():
    """注册表里每条变异的**目标文件**都必须存在。

    ⭐ 为什么这条属于「删除清单」: 锚点指向已删文件 ⇒ 那条变异是 no-op ⇒
      「注册表全绿」与「那条性质没人守」看起来一模一样（**静默失效**）。
    """
    from scripts.dev import ci_timeout_budget

    problems = registry_target_problems(ci_timeout_budget.registry_entry_list())
    assert problems == [], "变异注册表里有锚在已删文件上的条目:\n  - " + "\n  - ".join(problems)


# ------------------------------------------------------------
# 反向自检: 判据本身必须**能报出问题**
# ------------------------------------------------------------


def test_detects_dead_knob():
    """配置里塞回一个死旋钮 ⇒ 必须报出来。"""
    problems = dead_knob_problems("CHIEF_CONSULT_ENABLED: bool = True\n")
    assert problems, "死旋钮复活必须被报出来"
    assert any("CHIEF_CONSULT_ENABLED" in p for p in problems), problems


def test_detects_demo_server_file(tmp_path):
    """放回一个演示 server 脚本 ⇒ 必须报出来。"""
    (tmp_path / "finance_server.py").write_text("# 变异\n", encoding="utf-8")
    problems = mcp_dir_problems(tmp_path)
    assert problems, "演示 server 脚本复活必须被报出来"
    assert any("finance_server.py" in p for p in problems), problems


def test_detects_art_asset():
    """前端又出现手绘头像注册表 ⇒ 必须报出来。"""
    problems = art_asset_problems({"frontend/src/components/EmployeeAvatar.tsx": "EMPLOYEE_AVATARS"})
    assert problems, "岗位专属美术资产复活必须被报出来"
    assert any("EMPLOYEE_AVATARS" in p for p in problems), problems


def test_detects_role_specific_token():
    """tokens.css 里又出现岗位色 ⇒ 必须报出来。"""
    problems = token_problems("  --emp-it-support: #fff;\n")
    assert problems, "岗位色复活必须被报出来"
    assert any("--emp-it-support" in p for p in problems), problems


def test_detects_deleted_reference():
    """代码里又引用被删的脚本 ⇒ 必须报出来。"""
    problems = deleted_reference_problems({"backend/scripts/dev/x.py": "script='hr_server.py'"})
    assert problems, "引用被删脚本必须被报出来"
    assert any("hr_server.py" in p for p in problems), problems


def test_detects_missing_registry_target(tmp_path):
    """注册表里有条目标向不存在的文件 ⇒ 必须报出来。"""
    problems = registry_target_problems([("某条变异", tmp_path / "已删.py", r"^a$", "b", [])])
    assert problems, "锚在已删文件上的变异必须被报出来"
    assert any("已删.py" in p for p in problems), problems


def test_healthy_state_reports_nothing():
    """真仓库当前状态 ⇒ 判据**不许**报问题（证明不是「永远报」）。"""
    assert dead_knob_problems(CONFIG_PATH.read_text(encoding="utf-8")) == []
    assert mcp_dir_problems(MCP_DIR) == []
    assert art_asset_problems(_read_frontend_sources()) == []
    assert token_problems((FRONTEND_SRC / "styles" / "tokens.css").read_text(encoding="utf-8")) == []
    assert deleted_reference_problems(_read_code_tree()) == []
