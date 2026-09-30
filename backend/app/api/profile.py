"""
================================================================
模块名: api/profile.py
作用: 领域展示文案下发 —— 空态欢迎语 + 快捷推荐词
================================================================
设计思路:
  1. 为什么需要这个端点?
     空态的欢迎语与推荐词此前**写死在前端**:
       - `ChatWindow.tsx` 的 `SUGGESTIONS` 4 条里 3 条是故障排查
       - 欢迎语 description 直接列了 4 个意图名
     这与当初"意图中文名"被判为前端第二真相源是**同一类问题**: 换域之后,
     界面还在用旧领域的措辞说旧领域的话, 而且**没有任何报错**。
     现在它们从 DomainProfile 派生, 前端只负责渲染。

  2. ⭐ 端点形状刻意保持"一屏够用":
     只返回空态要用的两块, 不做通用 meta 端点。理由: 端点越通用, 越容易被
     后续各种"顺手加个字段"塞成垃圾桶; 而"展示层文案该进 profile"这件事,
     由 loader 的启动期校验兜底(AGENTS.md §8.2), 不需要端点自己再校验一遍。

  3. 推荐词**由后端派生**而不是前端维护列表长度:
     `[s for s in profile.intents if s.node and s.sample_question]`
     —— node 非空 = 有 subagent 承接 = 这个意图"问得出来"。
     loader 保证每个 node 非空的意图都必须填 sample_question, 所以这里
     永远不会悄悄少一条。前端只管渲染返回的数组。

  4. 要认证吗? 要。
     与 api/weknora.py 保持一致(那里的读端点全部 Depends(get_current_user))。
     且空态只在登录后出现(App.tsx 有 user 门禁), 所以认证不改变可见性,
     只是不引入一个"无认证也能读领域配置"的例外。
================================================================
"""

from fastapi import APIRouter, Depends

from app.api.deps import UserContext, get_current_user

# ⚠️ 刻意起别名: 路由函数不能也叫 get_profile, 否则与 loader 的同名函数
#    在本模块内混用, 极易调错对象（一个返回 DomainProfile，一个返回 dict）
from app.domain.loader import get_profile as load_domain_profile

router = APIRouter(prefix="/api/profile", tags=["profile"])


@router.get("")
def get_domain_view(_: UserContext = Depends(get_current_user)):
    """返回空态展示文案（欢迎语 + 快捷推荐词），全部派生自 DomainProfile。"""
    p = load_domain_profile()
    return {
        "welcome": {
            "title": p.welcome_title,
            "description": p.welcome_description,
        },
        # ⭐ 派生而非声明: 有 subagent 承接的意图各出一条引导问题。
        #   loader 已保证这些意图都填了 sample_question(§8.2), 所以
        #   这里不会出现"少一条"而没人知道的情况。
        "suggestions": [
            {"key": s.id, "intent": s.id, "label": s.sample_question}
            for s in p.intents
            if s.node and s.sample_question
        ],
    }
