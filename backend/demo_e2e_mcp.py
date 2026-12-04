"""
端到端演示 (一次性脚本, 不进测试套件)
======================================
建任务 -> 触发 EXTERNAL 报销 -> 落 PENDING_APPROVAL -> 批准 -> 重放真执行
      -> 查业务库确认 -> 任务收敛 DONE

走的是**真实代码路径**: 真 ActionBus、真 MCP stdio 子进程、真审批表、
真恢复驱动器。目的是把 mcp_servers/state/ 填上真数据, 让演示有东西可看。
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.api.extensions import ensure_builtin_mcp_servers
from app.actions.bus import ActionBus, ActionContext, ActionRequest, action_scope
from app.actions.resume import resume_after_decision
from app.retrieval.mcp_client import make_server_executor
from app.tasks import repo

SEP = "=" * 68


def step(n, title):
    print(f"\n{SEP}\n[{n}] {title}\n{SEP}")


# ---------------------------------------------------------------- 1. 注册
step(1, "注册 4 个内置 demo MCP server (幂等)")
ids = ensure_builtin_mcp_servers()
print("  已注册:", ", ".join(ids))

from app.api.extensions import get_by_id

print("\n  绑定与风险档(拓展管理页里可见的那份真相):")
for sid in ids:
    e = get_by_id(sid)
    cfg = e.config if isinstance(e.config, dict) else {}
    print(f"    {sid:16} risk={cfg.get('risk'):12} -> {cfg.get('employee_id')}")

# ------------------------------------------------------------ 2. 建任务
step(2, "为 finance 员工建任务并推进到 EXECUTING")
repo.ensure_schema()
task_id = repo.create_task(
    title="提交 8 月差旅报销 860 元",
    employee_id="finance",
    goal="按差旅口径提交报销单, 等待人工审批后对外提交",
    acceptance_criteria="报销单已提交且金额正确",
    source="manual",
    created_by="demo",
)
for a, b in (("PENDING", "PLANNING"), ("PLANNING", "PLANNED"), ("PLANNED", "EXECUTING")):
    repo.compare_and_set_status(task_id, from_status=a, to_status=b, actor="demo", reason="demo")
print(f"  task_id = {task_id}")
print(f"  状态    = {repo.get_task(task_id)['status']}")

# ------------------------------------------ 3. READ 档动作(自动执行)
step(3, "READ 档: query_reimbursement_policy —— 应自动执行, 不等审批")
fin = get_by_id("finance_server")
fin_cfg = fin.config if isinstance(fin.config, dict) else {}
executor = make_server_executor(fin_cfg)
ctx = ActionContext(task_id=task_id, requested_by="demo")

with action_scope(ctx):
    out_read = ActionBus(executor=executor).invoke(
        ActionRequest(
            task_id=task_id,
            tool_name="query_reimbursement_policy",
            args={"category": "差旅"},
            server_id="finance_server",
            declared_risk="READ",  # 覆盖 server 级档位
            requested_by="demo",
        )
    )
print(f"  status = {out_read.status}  (期望 EXECUTED)")
print(f"  结果   = {out_read.result}")

# ------------------------------------------ 4. EXTERNAL 档动作(停下)
step(4, "EXTERNAL 档: submit_reimbursement —— 应停在待审批, 执行器不能被调用")
calls = []


def _spy(tool, args):
    calls.append((tool, args))
    return executor(tool, args)


with action_scope(ctx):
    out_ext = ActionBus(executor=_spy).invoke(
        ActionRequest(
            task_id=task_id,
            tool_name="submit_reimbursement",
            args={"employee_name": "王工", "amount": 860.0, "category": "差旅"},
            server_id="finance_server",
            declared_risk="EXTERNAL",
            requested_by="demo",
        )
    )
print(f"  status         = {out_ext.status}  (期望 PENDING_APPROVAL)")
print(f"  执行器被调用?  = {bool(calls)}  (期望 False —— 未批不得动)")
print(f"  任务状态       = {repo.get_task(task_id)['status']}  (期望 WAITING_APPROVAL)")

ap = repo.find_pending_approval_by_action(out_ext.action_id)
print(f"  审批单 id={ap['id']} status={ap['status']} expires_at={ap['expires_at']}")

# ------------------------------------------------------------- 5. 批准
step(5, "人工批准 -> 恢复驱动 -> 动作真打到 MCP server")
repo.decide_approval(ap["id"], approve=True, decided_by="admin", note="差旅合规, 同意")
print("  审批已定案: approved by admin")

result = resume_after_decision(task_id, actor="admin")
print(f"  恢复结果: {json.dumps(result, ensure_ascii=False)}")
print(f"  执行器被调用? {bool(calls)}  (期望 True)")
if calls:
    print(f"  实际调用: {calls[0][0]}({json.dumps(calls[0][1], ensure_ascii=False)})")

# --------------------------------------------------- 6. 查业务库(真数据)
step(6, "查业务库: mcp_servers/state/finance.json")
p = Path(__file__).resolve().parent / "mcp_servers" / "state" / "finance.json"
if p.exists():
    st = json.loads(p.read_text(encoding="utf-8"))
    print(f"  文件: {p}")
    print(f"  报销单: {json.dumps(st.get('reimbursements', {}), ensure_ascii=False, indent=2)}")
else:
    print(f"  ✗ 文件不存在: {p}")

# ---------------------------------------------------- 7. 从 server 侧读回
step(7, "反向验证: 再查一次 list_reimbursements(读的是 server 自己的状态)")
with action_scope(ctx):
    out_list = ActionBus(executor=executor).invoke(
        ActionRequest(
            task_id=task_id,
            tool_name="list_reimbursements",
            args={"status": "submitted"},
            server_id="finance_server",
            declared_risk="READ",
            requested_by="demo",
        )
    )
print(f"  {out_list.result}")

# --------------------------------------------------------- 8. 最终核对
step(8, "最终核对")
t = repo.get_task(task_id)
print(f"  任务      : {t['title']}  ->  {t['status']}")
for r in repo.list_actions(task_id):
    print(
        f"  动作 #{r['step_index']} {r['tool_name']:28} "
        f"risk={r['risk_level']:11} status={r['status']:18} approved_by={r['approved_by']}"
    )
print(f"  task_id 给你: {task_id}")
print("\n  登录后在【任务台】点这一行, 或在【财务专员】工作台看, 动作账本里就是上面这些。")
