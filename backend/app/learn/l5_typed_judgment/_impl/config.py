"""
================================================================
模块名: learn/l5_typed_judgment/_impl/config.py
作用: 判定层教学副本的配置对象 — 只含判定层自己用到的开关
级别: L5 结构化判定 (判定层自足副本)

对应 SPEC: 判定层配置面 (JUDGMENT_* 开关族)
对比课程: L5.05 l5_05_confidence_gating (开关与降级演示)

设计思路:
  1. 为什么教学包要自带一份配置?
     → 判定层**整体搬进教学包** (specs/anthropic-alignment-refactor-spec.md:
        切片 1 删除 "判定层（搬进教学包）") ⇒ 教学包必须能脱离产品层独立跑。
        产品侧的 app/config.py 不在搬移范围内 (它服务整个产品), 所以这里
        自带一份**只含判定层字段**的配置。
  2. ⭐ 字段名与取值**照抄**产品侧 app/config.py:
     → 两份配置的字段名一旦漂移, 教学文档里写的开关名就会对不上真实配置;
        取值漂移则会让"教学里说的门限"与"实际跑的门限"不是同一个数字。
  3. ⚠️ JUDGMENT_ENABLED 默认 False, 且**不从环境变量读取**:
     → 产品侧有一条硬闸: "阈值未回填 ⇒ 构造期硬拒绝打开判定开关"
        (app/config.py::_guard_judgment_not_backfilled)。本副本不复制那条
        构造期校验, 因此更不能从环境变量偷偷把开关打开 —— 否则等于绕过
        了那条语义 (占位阈值一旦生效, 路由会被没校准的数字改写且无报错)。
        想在教学里演示真实调用, 请直接构造 DecisionClient 并显式传参。
  4. DASHSCOPE_API_KEY 允许从环境变量读取:
     → 只影响"有没有 key"这一个事实, 不影响任何阈值/路由语义, 因此可以放行。

LangChain/LangGraph 抽象映射:
  - 本模块是判定层的配置面, 对应 LangChain 侧的
    runnable_config / 客户端构造参数 —— 都在构造期定死, 不在运行期漂移
  - 与 app.config 的关系: 产品侧那份服务整个产品, 教学包这份只服务判定层,
    两边字段名一致是为了让教学文档里的开关名对得上真实配置

运行方式:
  python -m app.learn.l5_typed_judgment._impl.config   # 打印当前配置

================================================================
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    """
    判定层教学副本的配置。

    用法与产品侧一致: `from ..._impl.config import settings` → `settings.XXX`。
    """

    # ========== 总开关 ==========
    # ⚠️ 默认 False 且**不受环境变量影响** —— 见模块 docstring 设计思路 3。
    JUDGMENT_ENABLED: bool = False

    # ========== 传输层参数 (照抄 app/config.py) ==========
    # ⚠️ 端点三段式: {WorkspaceId}.cn-beijing.maas.aliyuncs.com + /compatible-mode/v1/systemone
    #    只写到 /compatible-mode/v1 会 404 —— 那是 OpenAI 兼容基址, 不是 System One 端点。
    JUDGMENT_ENDPOINT: str = (
        "https://ws-h541hh4dj5xhyyr6.cn-beijing.maas.aliyuncs.com"
        "/compatible-mode/v1/systemone"
    )
    # ⚠️ 模型是 preview 别名, 无版本号可钉 —— 换版本只改这里, 之后必须重跑基准。
    JUDGMENT_MODEL: str = "decision-model-preview"
    JUDGMENT_TIMEOUT: float = 10.0
    JUDGMENT_MAX_RETRIES: int = 2  # 仅针对 429 / 5xx; 400/422 视为代码 bug 不重试
    # 官方建议单请求问题数 <= 16 (延迟随问题数近线性增长)
    JUDGMENT_MAX_QUESTIONS_PER_CALL: int = 16
    # 无 key 时走 fixture 回放而非报错, 让教学层与单测离线可跑
    JUDGMENT_OFFLINE: bool = True
    # 录制模式: 有 key 时真实调用并把响应存档到 data/decision_fixtures/
    JUDGMENT_RECORD: bool = False

    # ========== 各切入点独立开关 (总开关关闭时它们一律无效) ==========
    JUDGMENT_INTENT_ENABLED: bool = False
    JUDGMENT_RAG_GATE_ENABLED: bool = False
    JUDGMENT_GUARDRAIL_ENABLED: bool = False
    JUDGMENT_JUDGE_ENABLED: bool = False
    JUDGMENT_TOOL_DISPATCH_ENABLED: bool = False
    # 段落门控只对重排后前 N 段打分 — 8 段 = 8 次请求, 是 RPM 预算的主要消耗方
    JUDGMENT_RAG_GATE_TOP_N: int = 8

    # ========== 凭证 ==========
    # ⚠️ 安全: key 只从环境变量注入, 不在源码硬编码。
    DASHSCOPE_API_KEY: str = field(
        default_factory=lambda: os.environ.get("DASHSCOPE_API_KEY", "")
    )


settings = Settings()
