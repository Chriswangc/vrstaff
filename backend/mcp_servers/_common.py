"""
================================================================
模块名: mcp_servers/_common.py (演示用 mock MCP 服务器的公共层)
作用: 领域状态(JSON 文件)的读写助手 —— 四个领域 server 共用
级别: 数字员工重构 · 领域能力补全(计划 P1 ⑦ "各自 MCP server")
对应 SPEC: specs/task-action-spec.md §5

设计思路:
  1. 为什么状态落 JSON 文件而不是内存?
     → 演示主线是"员工提交报销 → 审批 → 重放执行"。审批等待可能跨
       进程重启(server 是按需拉起的 stdio 子进程), 内存状态一重启就丢,
       于是"动作执行了"与"业务库里查得到"对不上 —— L3 任务完成度
       (工单已建且字段正确)就没法断言了。文件状态让每次 server 拉起
       都能看到上一轮的写入。
  2. 为什么用 MCP_STATE_DIR 环境变量?
     → 测试要把状态写到临时目录, 演示用缺省目录。⭐ 但注意: mcp SDK 的
       stdio 启动给子进程的是**净化环境**(只继承白名单变量), 普通塞进
       os.environ 的变量传不到 server —— 必须经 extensions.config 的
       "env" 字段(SDK 把它合并到净化环境之上)。tests/actions/
       test_demo_mcp_servers.py 走的就是 config.env 注入。
  3. 为什么只有 WRITE/EXTERNAL 档的 server 才真正写状态?
     → 风险档语义(计划 §2.3): READ 是只读。ops_server 全部工具只读,
       它根本没有 save 调用 —— 语义一致性由工具作者自律 + 档位声明共同保证。

运行方式:
  各 server 由 extensions 表的 config{"command","args"} 拉起(经
  scripts/dev/seed_demo_workforce.py 种子), 不手工运行。
================================================================
"""

import json
import os
from pathlib import Path

#: 状态目录。测试用 MCP_STATE_DIR 指到临时目录; 演示缺省落在包内 state/。
STATE_DIR = Path(os.environ.get("MCP_STATE_DIR") or Path(__file__).resolve().parent / "state")


def state_path(domain: str) -> Path:
    return STATE_DIR / f"{domain}.json"


def load_state(domain: str) -> dict:
    """读领域状态。文件不存在/损坏一律回空 dict —— server 是演示组件,
    起步状态永远是"空业务库", 不能因为旧文件损坏而拉不起来。"""
    p = state_path(domain)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(domain: str, data: dict) -> None:
    """原子写(临时文件 + replace): 写一半被 kill 不会留下半个 JSON。"""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    p = state_path(domain)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
