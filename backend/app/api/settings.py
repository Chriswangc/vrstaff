"""
================================================================
模块名: settings.py
作用: 运行时开关 API —— 管理页「自主运行开关」区的后端
      （specs/super-agent-alignment-spec.md §2 总开关契约）。
级别: Super-agent 架构对齐 批次 1
对应 SPEC: specs/super-agent-alignment-spec.md
对应测试: tests/tasks/test_settings_store.py + tests/api/test_settings_api.py

Public API:
  GET /api/settings          全量开关（含各机制说明）
  PUT /api/settings/{key}    写单个开关（键白名单校验, 白名单外 400）
================================================================
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import settings_store
from app.api.deps import UserContext, require_permission
from app.config import settings

router = APIRouter(prefix="/api/settings", tags=["settings"])

#: 每个开关的管理页说明文案（键 → 说明）。与 SUPER_AGENT_SWITCH_KEYS 同源校验:
#: 守卫钉住「键清单里每个键都有说明」, 防止加开关忘配文案。
#:
#: ⚠️ 2026-12-06 切片 1: `super_agent.speculative`（投机执行）随旧编排退役，
#:   机制已不存在 ⇒ 连同它的说明一起摘掉（假旋钮比不展示更误导）。
#: ⚠️ 2026-12-07 切片 3: `super_agent.trigger`（Trigger 两级过滤）随决策 39
#:   一起退役 —— 事件入口只留一条（webhook 验签 + 去重 → 建任务），
#:   LLM 二筛与收件箱删除 ⇒ 这个开关**零读者** ⇒ 同款摘除。
SWITCH_DESCRIPTIONS: dict[str, str] = {
    "super_agent.watchdog": "任务看门狗：巡检轮检测卡死/连续失败任务并重试或死信",
    "super_agent.context_budget": "上下文长度预算：检索上下文超预算时折叠为可展开清单",
}


class SwitchUpdateRequest(BaseModel):
    value: bool


@router.get("")
def get_settings(
    _: UserContext = Depends(require_permission("user:manage")),
) -> dict:
    switches = settings_store.get_all_switches()
    return {
        "switches": [
            {
                "key": key,
                "value": switches.get(key, False),
                "description": SWITCH_DESCRIPTIONS.get(key, ""),
            }
            for key in settings.SUPER_AGENT_SWITCH_KEYS
        ],
        "cache_ttl_seconds": settings.SETTINGS_CACHE_TTL_SECONDS,
    }


@router.put("/{key}")
def update_setting(
    key: str,
    req: SwitchUpdateRequest,
    _: UserContext = Depends(require_permission("user:manage")),
) -> dict:
    if key not in settings.SUPER_AGENT_SWITCH_KEYS:
        # 400 而不是 404: 键不是"资源不存在", 是"请求引用了不存在的配置项"
        raise HTTPException(status_code=400, detail=f"Unknown setting key: {key}")
    ok = settings_store.set_switch(key, req.value)
    if not ok:  # pragma: no cover - 与上一行同判据, 双保险
        raise HTTPException(status_code=400, detail=f"Unknown setting key: {key}")
    return {"key": key, "value": req.value}
