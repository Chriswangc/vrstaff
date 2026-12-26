"""
================================================================
模块名: app/packs/models.py
作用: 领域包的**只读**数据模型（纯数据结构，无 I/O、无校验）
================================================================
设计思路:
  1. 为什么与 loader 分开?
     loader 做 I/O + 校验，models 只描述"一个包长什么样"。
     分开后，**测试可以直接构造 Pack 对象**去测消费方（合规层、内核、
     工具），不必在磁盘上摆一个包目录 —— 这也是"纯函数接缝"的本意。

  2. ⭐ 全部 frozen dataclass:
     包是**启动期加载一次的只读配置**。任何请求期修改都会造成跨会话串味
     （AGENTS.md 关心的那类静默故障）。

  3. ⭐⭐ 字段纪律 —— **每个字段必须说清谁读它**:
     加一个没人读的字段 = 僵尸配置（看起来是配置，实际没人验证，
     改了毫无反应，两份慢慢漂移）。这是 ADR-0003 踩过同款坑的教训。
     本模块的每个字段都在 docstring 里写了读取方。

  4. ⚠️ 刻意**不含**：检索参数（top_k / RRF k）、图拓扑、I/O 参数。
     那些是内核常量或工程调优，塞进来会让"换领域"变成"重写整个系统"。
================================================================
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

# ============================================================
# 提示条款（合规层的唯一真相源）
# ============================================================


@dataclass(frozen=True)
class Notice:
    """一条"某条件下必须附上的话"。

    ⚠️ `id` 必须唯一 —— 合规层按内容判定幂等时用它做去重键。

    读取方：
    · `app/agent/kernel/safety.py`（合规层）：always 的逐答案保证 + when 的关键词兜底
    · `app/agent/validation/output_check.py`（出口校验）：常驻条款复核与条件条款追加
    · `app/evaluation/pack_golden.py`（评估）：条款覆盖率判据
    """

    id: str
    text: str
    #: True = 每条对外答案都必带；False = 命中 keywords 才带
    always: bool = True
    #: 条件条款的关键词（always=False 时有效）
    keywords: tuple[str, ...] = ()
    #: 条件条款的自然语言条件（写进系统提示，期望模型自己附上）
    when: str = ""


@dataclass(frozen=True)
class RedactionRule:
    """一条脱敏规则：正则 + 掩码。

    读取方：`app/packs/redaction.py`（启动期编译 + 自检）、
            `app/agent/kernel/safety.py`（应用）、`app/agent/kernel/graph.py`（编译缓存）
    """

    name: str
    pattern: str
    #: 掩码。固定串（如 "***"）或含 `{0}` 的模板（原文分组 0 被替换掉）
    mask: str = "***"


@dataclass(frozen=True)
class RedactionSpec:
    """脱敏规则集 + 必须被脱敏的测试向量。

    ⚠️ `must_mask` 是**契约**，不是注释：启动期逐条验证，有一条没被脱敏
    就拒绝启动（ADR-0006 决定 4）。这让"隐私承诺"从 YAML 里的一句话
    变成启动期兑现的行为。

    读取方：`app/packs/redaction.py`、`app/agent/kernel/safety.py`
    """

    rules: tuple[RedactionRule, ...] = ()
    must_mask: tuple[str, ...] = ()
    #: 脱敏发生后应当附上的**条款 id**（指向 `SafetySpec.notices` 里的一条）。
    #:
    #: ⭐ 为什么用 id 而不是再写一份文案：条款文本的真相源是 `notices`。
    #:   脱敏说明如果另写一份，两处会漂 —— 而"答案里说了要脱敏、实际没脱"这种
    #:   不一致**没有任何报错**（承重墙级别的静默失效）。
    notice_id: str = ""


@dataclass(frozen=True)
class TransferGroup:
    """一个转人工受理组。

    读取方：`app/agent/kernel/safety.py`（转人工文案）、`app/agent/kernel/prompt.py`
    """

    id: str
    name: str
    #: 什么情况下转给这个组（自然语言，写进系统提示）
    when: str = ""


@dataclass(frozen=True)
class TransferSpec:
    """转人工的受理组、热线与工时。

    读取方：`app/agent/kernel/safety.py`、`app/agent/kernel/prompt.py`
    """

    keywords: tuple[str, ...] = ()
    #: "本轮没解决"的信号词（匹配**答案**）。
    #:
    #: ⭐ 为什么与 `keywords` 分成两份：
    #:   · `keywords` = 用户**明确要求转人工**的措辞（匹配问题）
    #:   · `unresolved_keywords` = 答案**表示没答上来**的措辞（匹配答案）
    #:   两者语义相反，混成一份就会出现"用户问『怎么联系运维』被判成未解决"
    #:   或"答案里说『未找到』却没触发转人工"。
    unresolved_keywords: tuple[str, ...] = ()
    hotline: str = ""
    hours: str = ""
    groups: tuple[TransferGroup, ...] = ()
    #: 转人工时对外说的那段话（承重墙：转人工路径也必带合规声明）
    handoff_text: str = ""


@dataclass(frozen=True)
class SafetySpec:
    """包的安规声明。

    读取方：`app/agent/kernel/safety.py`、`app/agent/validation/output_check.py`、
            `app/agent/kernel/prompt.py`、`app/evaluation/pack_golden.py`
    """

    notices: tuple[Notice, ...] = ()
    redaction: RedactionSpec = field(default_factory=RedactionSpec)
    transfer: TransferSpec = field(default_factory=TransferSpec)
    #: 保密提示：命中 keywords 即附 notice
    confidential: tuple[str, ...] = ()
    confidential_notice: str = ""

    @property
    def always_notices(self) -> tuple[Notice, ...]:
        """常驻条款（每条对外答案都必带）。

        ⭐ 放在 SafetySpec 上而不是 Pack 上 —— 条款属于安规，
        放在 Pack 上会让"包.always_notices"与"包.safety.always_notices"
        两个入口都能拿到同一份数据，而其中一个迟早不更新。
        """
        return tuple(n for n in self.notices if n.always)

    @property
    def conditional_notices(self) -> tuple[Notice, ...]:
        """条件条款（命中 keywords 才带）。"""
        return tuple(n for n in self.notices if not n.always)


# ============================================================
# 智能体名册（多智能体：主管 + 专家）
# ============================================================


#: 智能体角色取值（出厂只有这两档）
AGENT_ROLES: tuple[str, ...] = ("supervisor", "specialist")


@dataclass(frozen=True)
class AgentSpec:
    """包里声明的一个智能体（主管或专家子 agent）。

    读取方：
    · `app/agent/kernel/prompt.py`（按角色/职责渲染系统提示）
    · `app/agent/tools/toolbinding.py` / `app/agent/tools/pack_tools.py`（工具子集裁剪）
    · `app/agent/orchestration/runtime.py`（分派白名单 / 深度 / 预算）
    """

    id: str
    name: str
    #: supervisor = 主管（唯一对外入口，可分派）；specialist = 专家（不可再分派）
    role: str = "specialist"
    title: str = ""
    description: str = ""
    #: 角色人设（覆盖/补充系统提示）
    persona: str = ""
    duties: tuple[str, ...] = ()
    instructions: str = ""
    #: 绑定的工具来源（server id；空 = 不绑定领域工具）
    tools: tuple[str, ...] = ()
    #: 可委派的专家 id 白名单（仅 supervisor 有意义；空 = 不可分派）
    can_dispatch: tuple[str, ...] = ()
    #: 单 agent 工具步上限（0 = 用全局 settings 默认）
    max_tool_steps: int = 0


# ============================================================
# 工具声明
# ============================================================


@dataclass(frozen=True)
class ToolDecl:
    """一个 MCP server 对外暴露工具的**语义声明**（包清单 `tools[].tools[]`）。

    读取方：
    · `app/agent/tools/toolbinding.py`（风险合并 / 权限 / 动作绑定）
    · `app/agent/tools/mcp_client.py`（ActionRequest 填 action_id/permission）
    · `app/agent/validation/action_gate.py`（领域校验闸按 action 求值）

    ⚠️ 写类工具必须声明 `action`（引用 ontology.yaml 的动作 id）；
       未声明 action 的写类调用在 ActionBus 领域闸被拒（fail-closed）。
    """

    name: str
    description: str = ""
    input_schema: Mapping[str, Any] = field(default_factory=dict)
    output_schema: Mapping[str, Any] = field(default_factory=dict)
    #: RBAC 权限码（如 equipment:read / equipment:operate）
    permission: str = ""
    #: 引用的本体动作 id（写类工具必填）
    action: str = ""
    #: 动作审批口径（auto | required；空 = 按风险档判定）
    approval: str = ""


@dataclass(frozen=True)
class McpServerDecl:
    """包里声明的一个 MCP server。

    读取方：`app/agent/tools/mcp_client.py`（工具发现）、`app/agent/tools/toolbinding.py`
    """

    id: str
    name: str = ""
    description: str = ""
    #: 风险档（server 级）：READ / WRITE / EXTERNAL / DESTRUCTIVE
    risk: str = "READ"
    #: stdio 传输：命令与参数
    command: str = ""
    args: tuple[str, ...] = ()
    #: 环境变量映射：值只从进程环境取，模型不可填
    env: Mapping[str, str] = field(default_factory=dict)
    #: http 传输的地址（http 模式用）
    url: str = ""
    #: 本 server 的工具语义清单（name/description/权限/动作绑定）
    tools: tuple[ToolDecl, ...] = ()

    @property
    def tool_map(self) -> Mapping[str, ToolDecl]:
        return MappingProxyType({t.name: t for t in self.tools})


# ============================================================
# 知识与图谱
# ============================================================


@dataclass(frozen=True)
class KnowledgeSpec:
    """知识来源。

    ⚠️ `docs` 是**相对包目录**的路径；`graph` 不写就不启用图谱。
    """

    docs: str = ""
    graph_schema: str = ""
    graph_seed: str = ""
    #: 机理规则文件（相对包根；阈值 / 公式 / 故障树，见 app/knowledge/mechanism.py）
    mechanism: str = ""


# ============================================================
# 本体（旁路部署的 Auto Ontology）
# ============================================================


@dataclass(frozen=True)
class OntologySpec:
    """包对 L2 本体契约的声明。

    ⚠️ 契约文件是运行时唯一真相源；AO 连接配置不进运行期（仅离线初稿导入用）。
    """

    #: L2 本体契约文件（相对包根；缺省 ontology.yaml）
    contract: str = ""


# ============================================================
# 顶层
# ============================================================


@dataclass(frozen=True)
class Pack:
    """一个领域包的完整声明（只读）。

    ⚠️ `id` 决定**存储命名空间**（向量集合名 / BM25 路径 / 库文件名 /
    图谱 pack_id 谓词）⇒ 它必须与包目录里的任何字面量都对得上，
    且**不允许**含路径分隔符（否则能写到别的目录里去）。

    读取方：几乎所有切片 1 的新模块。
    """

    id: str
    name: str
    description: str = ""
    persona: str = ""
    welcome_title: str = ""
    welcome_description: str = ""
    suggested_questions: tuple[str, ...] = ()
    knowledge: KnowledgeSpec = field(default_factory=KnowledgeSpec)
    safety: SafetySpec = field(default_factory=SafetySpec)
    #: 本体声明（缺省 = 这个垂类不用本体）
    ontology: OntologySpec = field(default_factory=OntologySpec)
    agents: tuple[AgentSpec, ...] = ()
    builtin_tools: tuple[str, ...] = ()
    mcp_servers: tuple[McpServerDecl, ...] = ()
    eval_golden_set: str = ""
    #: 包的**根目录绝对路径**（loader 填的运行时事实，不是清单里的声明）
    root: str = ""

    @property
    def agent_ids(self) -> tuple[str, ...]:
        return tuple(a.id for a in self.agents)

    @property
    def supervisor_agent(self) -> AgentSpec | None:
        """主管 agent（role=supervisor；缺省取第一个）。"""
        for a in self.agents:
            if a.role == "supervisor":
                return a
        return self.agents[0] if self.agents else None

    @property
    def specialist_ids(self) -> tuple[str, ...]:
        sup = self.supervisor_agent
        if sup is None:
            return ()
        return tuple(a.id for a in self.agents if a.id != sup.id)

    def agent(self, agent_id: str) -> AgentSpec | None:
        for a in self.agents:
            if a.id == agent_id:
                return a
        return None

    @property
    def notice_ids(self) -> tuple[str, ...]:
        return tuple(n.id for n in self.safety.notices)

    @property
    def always_notices(self) -> tuple[Notice, ...]:
        """常驻条款（代理到 `safety.always_notices`）。

        ⚠️ 这是**代理**，不是第二份数据 —— 两处各存一份的话，
        迟早有一处不更新，而"每条答案都带的条款"漏了不会有任何报错。
        """
        return self.safety.always_notices

    @property
    def conditional_notices(self) -> tuple[Notice, ...]:
        """条件条款（代理到 `safety.conditional_notices`）。"""
        return self.safety.conditional_notices

    @property
    def graph_enabled(self) -> bool:
        """是否启用图谱。**不声明图谱的包不连 Neo4j 也能启动**（ADR-0006 决定 7）。"""
        return bool(self.knowledge.graph_schema)

    @property
    def mcp_server_map(self) -> Mapping[str, McpServerDecl]:
        return MappingProxyType({s.id: s for s in self.mcp_servers})


# ============================================================
# 校验错误
# ============================================================


@dataclass(frozen=True)
class FieldError:
    """一条字段级错误。

    ⚠️ `field` 必须指向**具体字段路径**（如 `safety.notices[0].text`）——
    "哪个字段、期望什么、实际是什么"三件齐全，实施人员才知道该改哪一行。
    """

    field: str
    message: str

    def __str__(self) -> str:
        return f"{self.field}: {self.message}"


@dataclass(frozen=True)
class PackErrors:
    """包不合法时的错误集合。

    ⚠️ 领域画像类配置**不参与静默降级**（ADR-0006 决定 2）——
    这个对象被返回而不是抛异常，是为了**一次报全部错误**；
    调用方（启动流程）必须把它当成致命错误处理。
    """

    field_errors: tuple[FieldError, ...] = ()
    pack_id: str = ""

    def __bool__(self) -> bool:
        return bool(self.field_errors)

    def __str__(self) -> str:
        head = f"包 {self.pack_id or '?'} 校验失败（{len(self.field_errors)} 项）"
        if not self.field_errors:
            return head
        return head + ":\n  - " + "\n  - ".join(str(e) for e in self.field_errors)


class PackLoadError(RuntimeError):
    """包加载期不可恢复的错误（文件不存在 / 不是 YAML / 清单不合法）。

    ⭐ 为什么它住在 `models` 而不是 `loader`：
       `redaction.py` 也需要抛它（脱敏自检失败 ⇒ 拒绝启动），
       而 `loader` 与 `redaction` 互相 import 会成环。
       ⇒ 异常类放在**纯数据层**（models 无任何 I/O 依赖），
         两个模块都从这里取，**同一个类对象**。

    ⚠️⚠️ 为什么"同一个类对象"很重要（实测踩出来的）：
       `tests/conftest.py` 会在每个测试前**清掉 `app.*` 模块并重新导入**
       （为了让 SQLite 隔离生效）。于是：
       · 测试文件**顶层** import 的 `PackLoadError` 是**旧类**
       · 产品代码**函数内** lazy import 拿到的是**新类**
       ⇒ `pytest.raises(PackLoadError)` 抓不住，症状是"守卫莫名其妙红，
         而单独跑又绿"。异常类放在不会被重载出两份的层，
       并且测试**在函数内 import**，两边才是同一个类。
    """
