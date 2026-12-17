#!/usr/bin/env python
"""「**包自带写工具**（审批链载体）」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
这一族守卫最容易「看起来能用、其实不成立」：

  · 风险档被改成 READ ⇒ 写操作**静默放行**（审批链形同虚设，而且没人报错）；
  · 风险档**两份**（包声明一份、传输配置一份）⇒ 漂到 READ 就静默放行；
  · 岗位绑定被放宽/收紧错位 ⇒ 「绑给岗位」变成空话；
  · 脚本不落盘 ⇒ 效果层证据不存在 ⇒ 审批回归「批后有工单」那条断言**假绿**；
  · 状态文件落进**包目录** ⇒ 运行产物污染版本控制的资产。

本脚本对**产品代码**（`app/agent/tools/toolbinding.py` / `app/agent/actions/risk.py`）、
**包清单**（`packs/equipment_ops/pack.yaml`）与**包自带脚本**
（`packs/equipment_ops/tools/work_order_ops_server.py` /
`packs/equipment_ops/tools/equipment_server.py`）做真实变异：
改 → 跑守卫 → 必须变红 → 还原。

⚠️ S6 清账更新：旧 `packs/it_support` 已删除、写工具改为 `work_order_ops`
   ⇒ 锚点与用例名同步到 `packs/equipment_ops` 与当前守卫
   `tests/tasks/test_pack_write_tool_guard.py`。

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` + `packs/` 到
    临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_pack_write_tool_red.py [--in-place] [--only 0,1]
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

TARGET_FILE = "tests/tasks/test_pack_write_tool_guard.py"
BINDING_REL = "app/agent/tools/toolbinding.py"
RISK_REL = "app/agent/actions/risk.py"
PACK_YAML_REL = "packs/equipment_ops/pack.yaml"
WRITE_SCRIPT_REL = "packs/equipment_ops/tools/work_order_ops_server.py"
READ_SCRIPT_REL = "packs/equipment_ops/tools/equipment_server.py"


def _node(cls: str, name: str) -> str:
    return f"{cls}::{name}"


#: 每条变异：(名称, 目标文件, [(原文, 替换), ...], 期望变红的用例)
MUTATIONS = [
    (
        "包侧：写 server 的风险档被改成 READ（写操作静默放行）",
        PACK_YAML_REL,
        [(
            "      description: 检修工单 / 报警确认 / 停机复机与升负荷指令（写操作，经 ActionBus 双闸+领域校验闸）\n"
            "      risk: WRITE\n",
            "      description: 检修工单 / 报警确认 / 停机复机与升负荷指令（写操作，经 ActionBus 双闸+领域校验闸）\n"
            "      risk: READ\n",
        )],
        _node("TestWriteServerDeclaration", "test_pack_declares_the_write_server"),
    ),
    (
        "产品侧：传输配置忽略包声明的风险档（两份风险档漂移）",
        BINDING_REL,
        [(
            '        "env": env,\n        "risk": decl.risk,\n',
            '        "env": env,\n        "risk": "READ",  # 变异: 忽略包声明的风险档\n',
        )],
        _node("TestWriteServerDeclaration", "test_transport_config_carries_the_same_risk"),
    ),
    (
        "产品侧：EXTERNAL 不再需要审批（风险闸失效）",
        RISK_REL,
        [(
            "APPROVAL_REQUIRED: frozenset[RiskLevel] = frozenset({RiskLevel.EXTERNAL, RiskLevel.DESTRUCTIVE})\n",
            "APPROVAL_REQUIRED: frozenset[RiskLevel] = frozenset({RiskLevel.DESTRUCTIVE})  "
            "# 变异: EXTERNAL 不再需要审批\n",
        )],
        _node("TestWriteServerDeclaration", "test_external_risk_requires_approval"),
    ),
    (
        "包侧：只读 server 被顺手改成 EXTERNAL（平白制造审批）",
        PACK_YAML_REL,
        [(
            "      description: 设备台账 / 测点 / 时序读数 / 报警 / 工单的只读白名单查询\n"
            "      risk: READ\n",
            "      description: 设备台账 / 测点 / 时序读数 / 报警 / 工单的只读白名单查询\n"
            "      risk: EXTERNAL\n",
        )],
        _node("TestWriteServerDeclaration", "test_read_servers_stay_read"),
    ),
    (
        "包侧：写工具不再绑定动作（缺 action 的写类调用会被领域闸拒绝）",
        PACK_YAML_REL,
        [(
            "        - name: create_work_order\n"
            "          description: 创建设备检修工单\n"
            "          permission: equipment:operate\n"
            "          action: create_work_order\n",
            "        - name: create_work_order\n"
            "          description: 创建设备检修工单\n"
            "          permission: equipment:operate\n",
        )],
        _node("TestWriteServerDeclaration", "test_every_write_tool_binds_an_action_and_permission"),
    ),
    (
        "产品侧：工具规格合并时不升风险（动作 EXTERNAL 被 server WRITE 盖平）",
        BINDING_REL,
        [(
            '        action_risk = (act or {}).get("risk") or decl.risk\n'
            "        merged = stricter_risk(decl.risk, action_risk)\n",
            "        action_risk = decl.risk  # 变异: 不看动作声明的风险档\n"
            "        merged = stricter_risk(decl.risk, action_risk)\n",
        )],
        _node("TestWriteServerDeclaration", "test_merged_tool_specs_escalate_stricter_action_risk"),
    ),
    (
        "包侧：检修工程师不再绑定写工具",
        PACK_YAML_REL,
        [(
            "    instructions: |\n"
            "      写操作必须先核对设备状态与领域约束，再提交审批。\n"
            "    tools: [equipment_data, ontology_semantic, mechanism_rules, work_order_ops]\n",
            "    instructions: |\n"
            "      写操作必须先核对设备状态与领域约束，再提交审批。\n"
            "    tools: [equipment_data, ontology_semantic, mechanism_rules]\n",
        )],
        _node("TestWriteServerBinding", "test_maintenance_engineer_and_lead_bind_the_write_server"),
    ),
    (
        "包侧：诊断专家也被绑上写工具（越权写）",
        PACK_YAML_REL,
        [(
            "    instructions: |\n"
            "      诊断结论必须区分实测值与规则判定，并标注单位与对齐映射状态。\n"
            "    tools: [equipment_data, ontology_semantic, mechanism_rules]\n",
            "    instructions: |\n"
            "      诊断结论必须区分实测值与规则判定，并标注单位与对齐映射状态。\n"
            "    tools: [equipment_data, ontology_semantic, mechanism_rules, work_order_ops]\n",
        )],
        _node("TestWriteServerBinding", "test_diagnostician_and_verifier_have_no_write_tool"),
    ),
    (
        "产品侧：未知智能体也拿到全部领域工具",
        BINDING_REL,
        [(
            "    if agent is None:\n"
            "        # 未知/已下线的智能体 ⇒ 保守：不给领域工具\n"
            "        return ()\n",
            "    if agent is None:\n"
            "        return tuple(declared)  # 变异: 未知身份也给工具\n",
        )],
        _node("TestWriteServerBinding", "test_unknown_agent_gets_no_domain_tools"),
    ),
    (
        "包侧：脚本路径写错（脚本不存在）",
        PACK_YAML_REL,
        [(
            "          - tools/work_order_ops_server.py\n",
            "          - tools/work_order_ops_server_missing.py\n",
        )],
        _node("TestWriteServerBinding", "test_script_ships_inside_the_pack"),
    ),
    (
        "脚本侧：写工具被删掉（脚本成空壳）",
        WRITE_SCRIPT_REL,
        [(
            "def create_work_order(",
            "def _create_work_order(",
        )],
        _node("TestWriteServerBinding", "test_script_defines_the_write_tools"),
    ),
    (
        "脚本侧：包脚本 import 产品代码（包不能整体搬走）",
        WRITE_SCRIPT_REL,
        [(
            "import json\nimport os\n",
            "import json\nimport app.config  # 变异: 包脚本 import 产品代码\nimport os\n",
        )],
        _node("TestWriteServerBinding", "test_script_is_self_contained"),
    ),
    (
        "脚本侧：只读 server 里出现写 SQL",
        READ_SCRIPT_REL,
        [(
            'if __name__ == "__main__":\n    srv.run()\n',
            'if __name__ == "__main__":\n    _ = "INSERT INTO work_orders(id) VALUES (\'x\')"  # 变异: 只读脚本带写 SQL\n    srv.run()\n',
        )],
        _node(
            "TestReadOnlyBoundary",
            "test_read_server_script_has_no_write_sql[equipment_data]",
        ),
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
    """复制一份可运行的 backend 到临时目录（工作树不动）。

    ⚠️ `packs/` 在**仓库根**（不是 backend 下）⇒ 副本里也放在根下，
    否则 IT 包找不到（红因会指向"路径缺失"而不是被测性质）。
    """
    tmp = Path(tempfile.mkdtemp(prefix="slice3_packwrite_"))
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
    print("「包自带写工具（审批链载体）」守卫 自证红探针")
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

    def _target(rel_path: str) -> Path:
        return (root.parent / rel_path) if rel_path.startswith("packs/") else (root / rel_path)

    try:
        for name, rel_path, edits, case in mutations:
            path = _target(rel_path)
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
                code, out = _run(case, cwd, TARGET_FILE)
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
            p = _target(rel_path)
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
    print(f"✅ {len(mutations)} 条「包自带写工具」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
