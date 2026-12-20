"""
=============================================================
守卫: 停用闸门机制**已彻底摘除**（切片 4）
=============================================================
批次: 切片 4 · 2026-12-07（替代已删除的
      `tests/test_slice1_migration_gate.py` / `tests_e2e/test_e2e_migration_gate.py`）

⭐ 为什么摘除
------------
切片 1 的迁移闸门（规约决策 71）把被停用的功能显式 503 + 迁移标记
`{error:"migrating", slice:N, restore_in:"slice-N"}`：

  | 功能 | 恢复于 |
  |---|---|
  | 名册 / 办公室 / 员工对话 | 切片 2 |
  | 任务执行 / 审批 / 任务身份对话 | 切片 3 |

⇒ 切片 3 之后 `DISABLED_PATHS` 已空 ⇒ 闸门**永不触发** ⇒ 纯负担：
每个请求多走一层路由包装 + 一套前端迁移态状态位 + 一个提示组件。

⇒ 切片 4（清理与收尾）把它**连根拔掉**：后端不再有闸门模块与路由类，
前端不再有迁移态契约 / 状态位 / 提示组件。

⭐ 这份守卫守的是「**不许复活**」
--------------------------------
删掉机制很容易，**静默复活**才是真风险：

  · 后端有人再加一个 `route_class=SliceDisabledRoute` ⇒ 又多一层包装，
    而清单早已清空 ⇒ 闸门是**死的**（不报错、不生效）⇒ 纯属负担；
  · 前端有人再加 `isMigrationError` 分支 ⇒ 界面多一个**永不出现**的槽位
    ⇒ 而槽位里的「取不到」与「退役」与「0」三态语义全乱。

⇒ 判据全部是**结构检查**（扫产品源码），不依赖任何运行时状态：

  1. 后端**不许**再有闸门模块 / 闸门路由类 / 迁移载荷字面量；
  2. 产品代码**不许**给任何 router 挂 `route_class=`（那是闸门的挂载点）；
  3. 前端**不许**再有迁移态契约 / 错误类 / 状态位 / 提示组件。

⚠️ 判据只扫**产品代码**（`app/` 与 `frontend/src/`）：
守卫与探针脚本、文档、测试**可以**提到「迁移闸门」这个词（那是历史记录）。
⇒ 否则这条守卫会要求「把历史也删掉」，那是另一种病。
"""

from __future__ import annotations

import re
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent

#: 后端产品代码的扫描根
APP_DIR = BACKEND_ROOT / "app"

#: 前端产品代码的扫描根
FRONTEND_SRC = REPO_ROOT / "frontend" / "src"

#: 后端闸门留下的**标记**（任何一个出现 ⇒ 闸门还活着）
BACKEND_GATE_MARKERS = (
    "SliceDisabledRoute",
    "SliceChatIdentityRoute",
    "disabled_restore_in",
    "migration_response",
    "MIGRATION_BODY_KEYS",
    "DISABLED_PATHS",
)

#: 迁移载荷的 `error` 取值（前端与后端共用的那个词）
MIGRATION_ERROR_TOKEN = "migrating"

#: 前端闸门留下的**标记**
FRONTEND_GATE_MARKERS = (
    "isMigrationError",
    "MigrationError",
    "MigrationInfo",
    "isMigrationBody",
    "parseMigrationInfo",
    "migrationText",
    "MIGRATION_ERROR",
    "MigrationNotice",
    "migration-notice",
)


def _py_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if p.is_file())


def _frontend_files(root: Path) -> list[Path]:
    """前端**产品代码**的扫描面。

    ⚠️ 必须含 **CSS**：迁移态的样式段（`.migration-notice*`）住在
    `src/styles/tokens.css` 里 ⇒ 只扫 `.ts/.tsx` 会让「样式层复活」
    这条性质**没人守**（标记表里写着 `migration-notice` 却扫不到它
    ⇒ 标记本身成了空判据）。
    """
    out: list[Path] = []
    for ext in ("*.ts", "*.tsx", "*.css"):
        out.extend(p for p in root.rglob(ext) if p.is_file())
    return sorted(out)


class TestBackendGateIsGone:
    """后端：闸门模块与闸门路由类不许复活。"""

    def test_migration_module_does_not_exist(self):
        """闸门模块整份删掉 —— 留着它就是「一个永不触发的机制」。"""
        p = BACKEND_ROOT / "app" / "api" / "migration.py"
        assert not p.exists(), (
            f"{p} 又出现了 —— 迁移期已结束（切片 3），闸门是永不触发的负担"
        )

    def test_no_product_code_mentions_gate_markers(self):
        """产品代码里不许出现任何闸门标记。"""
        offenders: list[str] = []
        for f in _py_files(APP_DIR):
            text = f.read_text(encoding="utf-8", errors="replace")
            for marker in BACKEND_GATE_MARKERS:
                if marker in text:
                    offenders.append(f"{f.relative_to(REPO_ROOT)}: {marker}")
        assert not offenders, "闸门标记复活了:\n  " + "\n  ".join(offenders)

    def test_no_product_code_emits_migration_payload(self):
        """不许再构造迁移载荷（`error: "migrating"`）。"""
        offenders: list[str] = []
        pattern = re.compile(r"['\"]migrating['\"]")
        for f in _py_files(APP_DIR):
            text = f.read_text(encoding="utf-8", errors="replace")
            if pattern.search(text):
                offenders.append(str(f.relative_to(REPO_ROOT)))
        assert not offenders, "迁移载荷复活了:\n  " + "\n  ".join(offenders)

    def test_no_router_mounts_a_route_class(self):
        """⭐ 不许给任何 router 挂 `route_class=` —— 那是闸门的**唯一挂载点**。

        为什么这条最要紧：闸门长在**路由类**上（不是依赖、不是中间件）⇒
        只往清单里加前缀**什么都不会发生**（停用静默失效）。
        ⇒ 「闸门复活」在本仓库里的形态就是「某个 router 又挂了 route_class=」。
        """
        offenders: list[str] = []
        pattern = re.compile(r"route_class\s*=")
        for f in _py_files(APP_DIR):
            text = f.read_text(encoding="utf-8", errors="replace")
            for i, line in enumerate(text.splitlines(), 1):
                if pattern.search(line):
                    offenders.append(f"{f.relative_to(REPO_ROOT)}:{i}: {line.strip()}")
        assert not offenders, (
            "有 router 又挂了 route_class= —— 闸门的挂载点复活了:\n  "
            + "\n  ".join(offenders)
        )

    def test_chat_and_tasks_routers_use_default_route(self):
        """这两个 router 当年挂过闸门 ⇒ 现在必须回到默认路由类。"""
        from app.modules.chat import router as chat_api
        from app.modules.tasks import router as tasks_api
        from fastapi.routing import APIRoute

        for name, mod in (("chat", chat_api), ("tasks", tasks_api)):
            for route in mod.router.routes:
                assert route.__class__ is APIRoute, (
                    f"{name} 的路由 {getattr(route, 'path', '?')} 仍是非默认路由类 "
                    f"{route.__class__.__name__} ⇒ 闸门还挂着"
                )


class TestFrontendGateIsGone:
    """前端：迁移态契约 / 状态位 / 提示组件不许复活。"""

    def test_migration_contract_module_does_not_exist(self):
        p = FRONTEND_SRC / "api" / "migration.ts"
        assert not p.exists(), f"{p} 又出现了 —— 迁移期已结束，迁移态契约不该存在"

    def test_migration_notice_component_does_not_exist(self):
        p = FRONTEND_SRC / "components" / "MigrationNotice.tsx"
        assert not p.exists(), f"{p} 又出现了 —— 迁移态提示组件不该存在"

    def test_no_frontend_source_mentions_gate_markers(self):
        offenders: list[str] = []
        for f in _frontend_files(FRONTEND_SRC):
            text = f.read_text(encoding="utf-8", errors="replace")
            for marker in FRONTEND_GATE_MARKERS:
                if marker in text:
                    offenders.append(f"{f.relative_to(REPO_ROOT)}: {marker}")
        assert not offenders, "前端迁移态标记复活了:\n  " + "\n  ".join(offenders)

    def test_no_store_keeps_a_migration_slot(self):
        """⭐ store 里不许再有 `migration` 状态位。

        为什么这条最要紧（前端「三态」纪律）：名册 / 办公室 / 任务台
        的失败有**三种**含义 ——
          · **取不到**（故障）⇒ 报错；
          · **退役**（该机制不再提供）⇒ 明说退役；
          · **0**（真的没有）⇒ 空态。
        「迁移态」是第四种，迁移期结束后**永远不会出现** ⇒ 留着它
        只会让这三态的判据越来越难读。
        """
        offenders: list[str] = []
        pattern = re.compile(r"^\s*migration\s*:", re.MULTILINE)
        for f in _frontend_files(FRONTEND_SRC / "stores"):
            text = f.read_text(encoding="utf-8", errors="replace")
            if pattern.search(text):
                offenders.append(str(f.relative_to(REPO_ROOT)))
        assert not offenders, "store 里还有 migration 状态位:\n  " + "\n  ".join(offenders)
