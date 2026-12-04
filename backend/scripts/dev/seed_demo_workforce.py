"""
================================================================
模块名: scripts/dev/seed_demo_workforce.py
作用: 演示入口 —— 确保内置 demo MCP server 已注册(幂等), 并打印
      一条可照着走的演示主线
级别: 数字员工重构 · 领域能力补全(计划 P1 ⑦ / §2.5 触发面演示)
对应 SPEC: specs/task-action-spec.md §5 / §8

设计思路:
  1. 为什么注册逻辑不在本脚本?
     → demo server 是**内置扩展**(与 WeKnora 内置同款先例), 真相源在
       app/api/extensions.py 的 BUILTIN_MCP_SERVERS, 由
       _ensure_extensions_table 在启动期自动注册 —— 用户在拓展管理里
       的编辑(改 employee_id 绑定/改风险档/启停)不会被覆盖。本脚本只是
       一个"不启动服务也能跑一遍注册 + 看演示说明"的入口。
  2. 为什么绑定(employee_id)也在扩展里?
     → 计划 §3 明确"员工绑定写在 config JSON"。员工 profile 不声明
       mcp_servers —— 两处各说各话必然漂移; 放在扩展里, 拓展管理页
       改一条配置就能把某个能力从 A 员工手里收回、交给 B 员工。

运行方式:
  cd backend && python scripts/dev/seed_demo_workforce.py
  (幂等; 服务启动时也会自动注册, 本脚本主要用于不开服务的验证)
================================================================
"""

import sys
from pathlib import Path

# 允许从任意 cwd 运行: 把 backend 根加进 sys.path, `import app.*` 才能解析
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def seed() -> list[str]:
    """幂等注册内置 demo MCP server, 返回 id 列表。

    ⚠️ app.* 的导入必须在**函数体内**: 本模块不在 app.* 命名空间,
      conftest 的 _reset_app_modules 清不掉它 —— 模块级导入会把
      app.api.extensions 的函数**冻结在第一个测试的实例**上, 后续测试
      的隔离库换了, seed 还往旧实例解析的路径里写 (AGENTS.md 约定 #21
      的同款坑, 只是方向反过来: 不是测试读到生产库, 而是测试互相串库)。
    """
    from app.api.extensions import ensure_builtin_mcp_servers

    return ensure_builtin_mcp_servers()


def main() -> None:
    from app.api.extensions import BUILTIN_MCP_SERVERS

    written = seed()
    print(f"[seed] 已确保 {len(written)} 个演示 MCP server 注册: {', '.join(written)}")
    for s in BUILTIN_MCP_SERVERS:
        print(
            f"  - {s['id']} ({s['risk']}) → {s['employee_id']}: {s['description']}"
        )
    print(
        """
[seed] 演示主线 (员工工具循环 + 审批闭环):
  1. 启动: ./start.sh   (默认 admin, 初始密码见启动日志)
  2. 管理台 → 数字员工 → 新建任务:
       员工=finance  目标="提交 8 月差旅报销 860 元"
  3. 任务台点选任务 → POST /api/tasks/{id}/run (或等巡检/调度器)
       → 员工经工具循环调 finance_server: 查口径…
       → submit_reimbursement 是 EXTERNAL → 任务停 WAITING_APPROVAL
  4. 审批中心批准 → 恢复驱动器重放 → 报销单真正写入 finance_server
       → 任务 VERIFYING → DONE
  5. 任务详情看两块: 动作账本(谁执行的/谁批的) + 状态流转(含转交)
  6. 拓展管理里可对 demo server 改 employee_id 绑定 / 改风险档 / 停用
     —— 员工的能力跟着变 (名册的"挂载的 MCP server"刷新即变)
"""
    )


if __name__ == "__main__":
    main()
