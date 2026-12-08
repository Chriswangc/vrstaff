"""
================================================================
模块名: api/profile.py
作用: 资料接口 —— 当前**领域包**的展示文案与受理信息下发
================================================================
设计思路:
  1. 为什么需要这个端点?
     空态的欢迎语与推荐词此前**写死在前端**:
       - `ChatWindow.tsx` 的 `SUGGESTIONS` 4 条里 3 条是故障排查
       - 欢迎语 description 直接列了 4 个意图名
     这与当初"意图中文名"被判为前端第二真相源是**同一类问题**: 换域之后,
     界面还在用旧领域的措辞说旧领域的话, 而且**没有任何报错**。
     现在它们从**领域包**派生, 前端只负责渲染。

  2. ⭐ 切片 1：真相源从 DomainProfile（Python 画像）换成**领域包**
     （`app/packs/`）。旧画像随旧编排一起删除。
     ⇒ 端点形状对前端**一字不变**（`welcome` + `suggestions`），
       换掉的只是数据来源 ⇒ 前端零改动。

  3. 端点形状刻意保持"一屏够用":
     只返回空态要用的两块, 不做通用 meta 端点。理由: 端点越通用, 越容易被
     后续各种"顺手加个字段"塞成垃圾桶; 而"展示层文案该进包"这件事,
     由 loader 的启动期校验兜底(AGENTS.md §8.2), 不需要端点自己再校验一遍。

  4. 要认证吗? 要。
     与 api/weknora.py 保持一致(那里的读端点全部 Depends(get_current_user))。
     且空态只在登录后出现(App.tsx 有 user 门禁), 所以认证不改变可见性,
     只是不引入一个"无认证也能读领域配置"的例外。
================================================================
"""

from fastapi import APIRouter, Depends

from app.api.deps import UserContext, get_current_user
from app.packs.runtime import get_active_pack

router = APIRouter(prefix="/api/profile", tags=["profile"])


@router.get("")
def get_domain_view(_: UserContext = Depends(get_current_user)):
    """返回空态展示文案（欢迎语 + 快捷推荐词），全部派生自**当前领域包**。

    ⭐ 规约决策 79：资料接口同时下发包的标识 / 名称 / 简介 / 欢迎区 /
      是否启用图谱 / 转人工受理组与热线工时 —— 这些都是"这个包长什么样"的
      事实，不该由前端猜。
    """
    pack = get_active_pack()
    transfer = pack.safety.transfer
    return {
        "welcome": {
            "title": pack.welcome_title,
            "description": pack.welcome_description,
        },
        # ⭐ 推荐词由**包**声明（welcome.suggested_questions）——
        #   旧实现是"每个有 subagent 承接的意图各出一条引导问题"，
        #   那个派生规则随意图机制一起退役。
        "suggestions": [
            {"key": q, "intent": "", "label": q} for q in pack.suggested_questions
        ],
        # ---- 决策 79 的其余字段 ----
        "pack": {
            "id": pack.id,
            "name": pack.name,
            "description": pack.description,
            "graph_enabled": pack.graph_enabled,
        },
        "transfer": {
            "hotline": transfer.hotline,
            "hours": transfer.hours,
            "groups": [
                {"id": g.id, "name": g.name, "when": g.when} for g in transfer.groups
            ],
        },
    }
