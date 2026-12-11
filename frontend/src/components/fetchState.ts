/**
 * ============================================================
 * fetchState.ts — 「取不到」与「没有」是两件事 (批次 8-T)
 * ============================================================
 *
 * ⭐⭐ 为什么要有这一层:
 *   「列表为空」有**两种**截然不同的原因 ——
 *     · 真的没有 (这个员工确实没交办过任务)
 *     · 没取到   (请求挂了 / 后端降级了)
 *   把它们渲染成同一句话, 就是在**说谎**:
 *   最贵的一次是「任务列表取不到 ⇒ 显示『还没有交办过任务』+『点交办任务派第一个活』」
 *   ⇒ 用户以为这个员工是闲的, 于是**再派一单** —— 而真相是列表根本没加载出来。
 *
 * ⭐⭐⭐ 为什么是**共享层**而不是各视图各写一句:
 *   仓库纪律: **同一规则的 N 个消费点 ⇒ 规则只写一处**。
 *   本仓库里这条规则本来就有**做对了**的先例:
 *     · VirtualOffice: 「这不是"大家都没在干活" —— 是没取到数据。」
 *     · WorkforceView 的审批中心: 403 与 500 分流, 空态文案被挡住。
 *   ⇒ 规则**已经存在**, 只是散在各处、有的地方漏了。
 *   ⇒ 本模块把这条规则**收成一处**: `fetchPhase()` 是唯一的判定入口。
 *
 * ⭐ 判定优先级 (为什么是这个顺序):
 *   error > loading > degraded > empty > ready
 *   · error 在最前: 请求已经失败了, 此时显示「正在取…」是撒谎。
 *   · degraded 在 empty 之前: 降级时数据是**空的**, 但那个空是**算不出来**的空,
 *     不是「它没有」。顺序反了 ⇒ 又回到"数据库故障被读成这人从没干过活"。
 *
 * ⭐ 为什么 `degraded` 单独成一个相位 (而不是并进 error):
 *   error = 前端知道出错了(有错误信息, 能重试);
 *   degraded = 后端**主动说**"这批数据算不出来"(它还在跑, 只是算不了)。
 *   两者的界面动作不同: error 给「重试」, degraded 给「说明」。
 */

export type FetchPhase = 'loading' | 'error' | 'degraded' | 'empty' | 'ready'

/**
 * ⭐⭐ 「算不出来」的标记 (批次 8-AA)。
 *
 * 为什么是**问号**: 本仓库已经有一套「未知」的语言 ——
 *   办公室页的 unknown 徽标 (OfficeDesk.tsx) 就是一支问号,
 *   它的注释写着「unknown: 问号 = "算不出来"」。
 *   ⇒ 复用它, 别再造第二个「未知」的样子。
 *
 * ⭐⭐ 为什么**必须有**这个标记(而不是让徽标空着):
 *   徽标空着 = 与「真的是 0」**完全一样** ⇒ 用户读成"没有待批"
 *   ⇒ 而真相是"接口挂了, 待批数算不出来" ⇒ 审批被**静默跳过**。
 *   ⇒ 「取不到」必须有**自己的写法**, 而且必须**显眼**。
 */
export const UNKNOWN_COUNT_LABEL = '?'

/** ⭐ 问号徽标的默认提示 (领域可以覆盖成自己的话, 例如「待审批数取不到」)。 */
export const UNKNOWN_COUNT_TITLE = '取不到'

export interface FetchInput {
  /** 请求在飞 */
  loading?: boolean
  /** 前端已知的失败 (请求挂了 / 403 / 500) */
  error?: string | null
  /** 后端**主动说**这批数据算不出来 (降级)。与 error 不同: 它还在跑。 */
  degraded?: boolean
  /** 数据点个数 —— 用来判「真的没有」 */
  count?: number
}

/**
 * ⭐ 唯一的判定入口。**任何**要渲染"空态"的视图都必须走它。
 *
 * ⚠️ 判据必须住在**共享模块**里 (不与某个测试文件同生共死):
 *   否则某个视图"自己写了一份判断", 规则就又散出去了。
 */
export function fetchPhase(input: FetchInput): FetchPhase {
  if (input.error) return 'error'
  if (input.loading) return 'loading'
  if (input.degraded) return 'degraded'
  if (input.count === 0) return 'empty'
  return 'ready'
}

/**
 * ⭐⭐⭐ 「还没取到这个数」的占位 (批次 8-AB)。
 *
 * ⚠️ 它与 {@link UNKNOWN_COUNT_LABEL} ('?') 是**两个不同的状态**, 不许混用:
 *   · '—' = **还没取到 / 还在取 / 算不出来** ⇒ 没有数可显示
 *   · '?' = **取过了, 但取挂了** ⇒ 有话可说, 用户该知道并可以重试
 *   ⇒ 两者混成一个 ⇒ 就回到了 §172 说的那个坑:
 *     「没取过」与「取不到」分不开 ⇒ 用户读不出区别。
 */
export const NOT_FETCHED_COUNT_LABEL = '—'

/**
 * ⭐⭐⭐ 计数在页签/徽标里的**三态写法** (批次 8-AB) —— **唯一**出处。
 *
 * ⭐⭐⭐ 为什么要有它 (实测缺陷, 不是推演):
 *   两处页签标签各自写了一份判断, 两份都写错了:
 *     · 员工工作台「任务 (0)」: store 失败时把 total **清零**却仍记着 scope
 *       ⇒ 纯函数两个条件都过 ⇒ 返回 0 ⇒ 标签写「任务 (0)」
 *       ⇒ 而**同一块面板**的正文正在说「取不到这份数据」
 *       ⇒ **同一屏两句话互相打架** ⇒ 用户读成"这个员工没有任务"
 *       ⇒ 于是**再派一单** —— 正是 8-T 当初要消灭的那个后果。
 *     · 任务台「任务台 (0)」: 标签只判 `phase === 'error'`,
 *       于是**加载中**显示 store 的初始值 0 ⇒ "还没取过"被渲染成"真的是 0"。
 *   ⇒ 根因与 8-AA 的 AA1 同款: **失败时把 count 清零**, 而消费点只判口径不判失败。
 *
 * ⭐⭐⭐ 三态各是什么:
 *   · error    ⇒ '?'  —— 取到了但取挂了(必须说出来, 用户要能重试)
 *   · loading  ⇒ '—'  —— 还在取(还没有数)
 *   · degraded ⇒ '—'  —— 算不出来(后端主动降级)
 *   · count 为 null ⇒ '—' —— 还没取过 / 口径不匹配(不是这个集合的数)
 *   · 其它      ⇒ N   —— 真的是这个数(0 也是真话)
 *
 * ⚠️ **规则只写这一处** —— 两个页签都调它 ⇒ 以后新增消费点不会再各写一份。
 */
export interface CountLabelInput {
  /** 这个数的值; `null` = 还没取到(口径不匹配 / 还没加载) */
  count: number | null
  /** 这批数据的相位 —— 共享判定 `fetchPhase()` 的产物 */
  phase: FetchPhase
}

export function countLabel(input: CountLabelInput): string {
  if (input.phase === 'error') return UNKNOWN_COUNT_LABEL
  if (input.phase === 'loading') return NOT_FETCHED_COUNT_LABEL
  if (input.phase === 'degraded') return NOT_FETCHED_COUNT_LABEL
  if (input.count === null) return NOT_FETCHED_COUNT_LABEL
  return String(input.count)
}

/**
 * ⭐ 文案的**唯一出处**。
 *
 * ⚠️ 为什么要把文案也收在一处:
 *   「取不到」这句话如果各视图各写一遍, 迟早出现"一半说取不到, 一半说没有"。
 *   守卫要断言的就是**这一份文案**, 不是各视图的字面量。
 *
 * ⚠️ 措辞的要点: 必须**否定掉「没有」这个读法** ——
 *   光说「取不到」不够, 用户可能仍读成"那就是没有"。
 *   「不是「没有」—— 是没取到。」把两种读法明确劈开。
 */
export const FETCH_NOTICE = {
  error: {
    title: '取不到这份数据',
    hint: '不是「没有」—— 是没取到。',
    action: '重试',
  },
  degraded: {
    title: '这部分算不出来',
    hint: '不是「没有」—— 是没算出来。',
  },
} as const

/**
 * ⭐⭐ 消费点登记表 —— **谁必须遵守这条规则**的单一真相源。
 *
 * 为什么要有这张表:
 *   守卫要能回答两个方向的问题 ——
 *     ① 表里列的, 真的用了共享判定吗? (不能只是"提到过")
 *     ② **表外**的, 有没有偷偷长出一个新的空态声明? (清单 ≠ 覆盖)
 *   ⇒ 表必须住在**产品模块**里, 不能住在某个测试文件里 ——
 *     否则测试文件一改, 规则就跟着没了。
 */
export interface FetchStateConsumer {
  /** 相对 frontend/src 的路径 (守卫按这个定位文件) */
  file: string
  /** 人读的标签 (给人看, 不断言) */
  label: string
  /**
   * 这处的失败信号从哪来:
   * · 'error'    —— 前端 store 里已经有 error (请求挂了)
   * · 'degraded' —— 后端主动降级, 载荷里有 degraded 标志
   */
  kind: 'error' | 'degraded'
}

export const FETCH_STATE_CONSUMERS: FetchStateConsumer[] = [
  { file: 'components/EmployeeWorkspace.tsx', label: '员工工作台 · 任务页签 / 动作账本', kind: 'error' },
  { file: 'components/EmployeesRoster.tsx', label: '员工名册 · 卡片阵', kind: 'error' },
  {
    file: 'components/ChiefHome.tsx',
    label: '主管 · 首页 · 团队速览',
    kind: 'error',
  },
  { file: 'components/OfficeEmployeeDrawer.tsx', label: '办公室 · 员工详情抽屉', kind: 'degraded' },
  { file: 'components/pages/OrchestrationPage.tsx', label: '编排页 · 动作账本审计流水', kind: 'error' },
  { file: 'components/WorkforceView.tsx', label: '任务台 · 任务表', kind: 'error' },
  { file: 'components/ExtensionManager.tsx', label: '设置区 · 扩展源列表', kind: 'error' },
  { file: 'components/DocumentManager.tsx', label: '文档抽屉 · 文档总表', kind: 'error' },
  { file: 'shell/DocumentRailGroup.tsx', label: '左栏 · 文档分组列表', kind: 'error' },
  { file: 'components/RoleManager.tsx', label: '管理台 · 角色表', kind: 'error' },
  { file: 'components/UserManager.tsx', label: '管理台 · 用户表', kind: 'error' },
  { file: 'components/TeamManager.tsx', label: '管理台 · 团队表', kind: 'error' },
  { file: 'components/pages/ObservabilityPage.tsx', label: '观测页 · trace 汇总', kind: 'degraded' },
  {
    // ⭐ 自定义工作流模式: 编排页「工作流」页签的列表 ——
    //   列表取不到 ⇒ 必须明说「取不到」, 不能说成「还没有工作流」。
    file: 'components/pages/WorkflowsPanel.tsx',
    label: '编排页 · 工作流列表',
    kind: 'error',
  },
  {
    // ⭐ 2026-11-23 批次 P2-5: 「最近运行」列表 —— 后端 degraded 时返回
    //   `{traces: [], degraded: true}` ⇒ 与「一次都没跑过」在数据上完全一样 ⇒
    //   必须明说「取不到」(批次 8-T 同款纪律)。
    file: 'components/RecentRunsPanel.tsx',
    label: '观测页 · 最近运行列表',
    kind: 'degraded',
  },
  { file: 'components/LlmCostPanel.tsx', label: '观测页 · FinOps 成本面板', kind: 'degraded' },
  { file: 'components/DashboardView.tsx', label: '概览大盘 · 图谱统计', kind: 'degraded' },
  { file: 'components/MessageDock.tsx', label: '通知 FAB · 忙碌员工读屏文案', kind: 'error' },
  {
    file: 'components/NotificationDrawer.tsx',
    label: '通知抽屉 · 员工动态区段',
    kind: 'error',
  },
  {
    // Super-agent 批次 6: 自主运行面板三块数据源各自独立 degraded
    file: 'components/AutonomyPanel.tsx',
    label: '观测页 · 自主运行面板',
    kind: 'degraded',
  },
  {
    // Super-agent 批次 6: 管理页开关区(请求失败显示「取不到」, 不渲染假空表)
    file: 'components/AutonomySwitches.tsx',
    label: '管理页 · 自主运行开关区',
    kind: 'error',
  },
  {
    // ⭐ 2026-12-10 本体模块: 本体是 AO 的**旁路服务** ⇒ 「AO 没配 / 不可达」
    //   是常态, 不是异常 ⇒ 这三处必须明说「取不到」, 不许说成「没有术语」。
    file: 'components/OntologyView.tsx',
    label: '本体 · 术语表与状态条',
    kind: 'error',
  },
  {
    file: 'components/OntologyGraph.tsx',
    label: '本体 · 语义图',
    kind: 'error',
  },
  {
    file: 'components/OntologyDataSource.tsx',
    label: '本体 · 数据源（连接 / 快照 / 分区）',
    kind: 'error',
  },
  {
    file: 'components/OntologyDetailBody.tsx',
    label: '本体详情抽屉 · 术语正文',
    kind: 'error',
  },
]

/**
 * ⭐⭐⭐ 空态声明的**豁免表** —— 用了 `<Empty`/`emptyText` 但**不适用**本规则的。
 *
 * 为什么必须有这张表 (而不是"扫到就要求"):
 *   反向守卫的价值在"**不许偷偷长出一个新的空态声明**"(清单 ≠ 覆盖)。
 *   但有些空态**本来就不该**按本规则办 ——
 *     · 失败态**本身就是**那个 `<Empty>` (例如"trace 数据不可用")
 *     · 那个空态**不是**关于数据的断言 (例如"等待执行"、"左侧选一个任务")
 *     · 那个组件**故意** local-first (后端不可用时用本地数据)
 *   ⇒ 这些必须**显式登记 + 写清理由**。
 *
 * ⚠️ 豁免必须**写理由**: 空理由等于没登记 ⇒ 守卫会把它当成漏网。
 */
export interface FetchStateExemption {
  /** 相对 frontend/src 的路径 */
  file: string
  /** 为什么这处不适用「取不到 ≠ 没有」这条规则 (必填, 空字符串视为无效登记) */
  reason: string
}

export const FETCH_STATE_EXEMPT_EMPTY_FILES: FetchStateExemption[] = [
  { file: 'components/fetchState.ts', reason: '本规则自己的判定与文案真相源' },
  { file: 'components/FetchNotice.tsx', reason: '本规则自己的渲染出口' },
  // ⭐ 2026-11-19 批次 UX-v4 F-07: antdTheme 里出现 `emptyTextPadding` ——
  //   那是 antd 的**组件 token 键名**(Empty 组件的内边距), 不是本规则的空态声明。
  //   ⇒ 登记为豁免, 免得守卫把"token 键名"当成"向用户断言数据状态"。
  {
    file: 'theme/antdTheme.ts',
    reason: '本文件是 antd token 映射表; `emptyTextPadding` 是 antd 的 token 键名, 不是空态声明',
  },
  // ⭐ 2026-11-07 批次 F1: PageEmpty 是「真空态」的两级渲染出口 —— 它自己
  //   不做任何数据判定（判定在各消费点的 fetchPhase / fetchPhase === 'empty'）,
  //   与 FetchNotice 同款豁免理由: 渲染出口, 不是断言点。
  { file: 'components/PageEmpty.tsx', reason: '真空态渲染出口 —— 判定在各消费点, 不在此处' },
  {
    // ⭐⭐⭐ 2026-12-09: 「计划步骤」卡（任务台 + 员工工作台共用一份组件）。
    //   它声明了空态（`emptyText: '没有步骤'`）⇒ 必须登记, 否则反向守卫红。
    //   ⭐ 为什么**豁免**而不是登记为消费点:
    //   计划步骤**随任务行一起到达**（`plan_json` 在任务对象里）⇒
    //   **没有独立接口** ⇒ 不存在「取不到」这个状态 ⇒ 「没有步骤」= 真的没有。
    //   ⚠️ 但「计划字段坏了」是另一回事 ⇒ 卡里**单独**渲染「计划读不出来」
    //   （parsePlanSteps 返回可判别的两种结果）⇒ 故障不会被说成「没有」。
    file: 'components/PlanStepsCard.tsx',
    reason:
      '计划步骤随任务行一起到达（plan_json 在任务对象里）⇒ 没有独立接口 ⇒ "没有步骤" = 真的没有，不存在"取不到"；坏字段单独渲染「计划读不出来」',
  },
  { file: 'App.tsx', reason: '失败态本身就是这个 Empty (应用级错误页)' },
  { file: 'components/CitationQualityPanel.tsx', reason: '空态写的是「引用数据不可用」—— 已经是失败态' },
  { file: 'components/LlmCostPanel.tsx', reason: '已登记为消费点' },
  { file: 'components/GraphView.tsx', reason: '空态是 <Empty description={error}> —— 失败态本身' },
  { file: 'components/DocumentDetailPanel.tsx', reason: '空态是「找不到这份文档」/「正在导入中」—— 不是空集合的断言' },
  // ⭐⭐⭐ 批次 8-AA: NotificationDrawer 从**豁免表**挪进**消费点表** ——
  //   以前它只把「待我审批」的失败挡住了(8-F 已做对), 但「员工动态」区段
  //   在**名册**取不到时仍然说「名册轮询里没有员工在推进任务」
  //   ⇒ 把「取不到」演成了「没有」⇒ 现在它走共享判定, 不再需要豁免。
  { file: 'components/OfficeEmployeeDrawer.tsx', reason: '已登记为消费点' },
  { file: 'components/ThinkingProcess.tsx', reason: '空态是「等待执行」—— 不是数据断言' },
  { file: 'components/TraceRunDrawer.tsx', reason: 'error 分支在前, 表只在有 span 时渲染' },
  { file: 'components/VirtualOffice.tsx', reason: '概览失败有独立错误分支, 空态被挡住 (办公室页已做对)' },
  { file: 'components/Sidebar.tsx', reason: '会话 store 故意 local-first: 后端不可用时用本地数据, 空列表是真的空' },
]

/**
 * ⭐⭐⭐ 「用数据长度做渲染门控」的文件登记表 (批次 8-Y)。
 *
 * ⭐⭐⭐ 为什么要有这张表 (反向守卫的**盲区**):
 *   上面那张豁免表管的是**显式**空态声明 —— `<Empty>` / `emptyText`。
 *   但还有一种**隐式**空态: `{X.length > 0 && …}` ——
 *   请求挂了的时候整块**消失**, 页面上既没有「取不到」也没有「没有」。
 *   ⇒ 用户看到的不是"假话", 是**沉默**: 连"有这一节"都不知道,
 *     更不知道是接口挂了。
 *   ⇒ 而 `unregisteredEmptyFiles` 只扫 `<Empty`/`emptyText` ⇒ **完全看不见它**。
 *
 *   实测 (8-Y): 主管首页的团队速览就是这种写法 ⇒ 名册接口一挂,
 *   页面静默地把「团队」这一节吞掉 (而名册页会明说「取不到」⇒ 两种口径)。
 *
 * ⭐ 为什么**记处数**而不只是记文件:
 *   只记文件 ⇒ 同一个文件里**新长出**一处隐式空态, 守卫看不见。
 *   记处数 ⇒ 数量变了就是"又长出一处" ⇒ 守卫立刻红。
 *   ⇒ 这与变异注册表的「锚点必须恰好命中 1 次」是同一个思路。
 */
export interface FetchStateLengthGate {
  /** 相对 frontend/src 的路径 */
  file: string
  /** 这处用长度做门控的**处数** —— 数量变了就是"又长出一处" */
  occurrences: number
  /** 为什么这处可接受 (必填, 空字符串视为无效登记) */
  reason: string
}

export const FETCH_STATE_LENGTH_GATED_FILES: FetchStateLengthGate[] = [
  {
    file: 'components/ChatWindow.tsx',
    occurrences: 1,
    reason: '领域推荐词区: profile 取不到就不渲染 —— D6 认可「少一块引导好过说错话」(stores/profile.ts)',
  },
  {
    file: 'components/ChiefHome.tsx',
    occurrences: 1,
    reason: '常见问题区: 同 ChatWindow。⭐ 团队区**已经改走 fetchPhase** —— 取不到时明说「取不到」+ 给重试, 不再是隐式空态',
  },
  {
    file: 'components/DocumentPermissionModal.tsx',
    occurrences: 2,
    reason: '权限名单子集 (visibleTo / hiddenFrom): 门控的是**子集**不是主数据',
  },
  {
    file: 'components/EmployeeActivityBar.tsx',
    occurrences: 1,
    reason: '动作流水来自**前端流式事件**(不是独立接口) ⇒ "没有动作"就是真的没有, 不存在"取不到"这个状态',
  },
  {
    file: 'components/EmployeesRoster.tsx',
    occurrences: 1,
    reason: '主管卡的「可转交」名单子集 —— 名册本身取不到时整页走 FetchNotice(已登记为消费点)',
  },
  {
    file: 'components/GraphView.tsx',
    occurrences: 1,
    reason: '节点详情里的邻居子集; GraphView 的失败态本身就是 <Empty description={error}> (已在豁免表)',
  },
  {
    file: 'components/OfficeEmployeeDrawer.tsx',
    occurrences: 2,
    reason: '「可转交」/「职责」子集; 抽屉正文有 degraded 提示 (已登记为消费点 + 豁免表)',
  },
  {
    file: 'components/TraceRail.tsx',
    occurrences: 1,
    reason: '引用来源子集 —— ⚠️ 它把"后端没下发 sources"说成了"没有引用来源" ⇒ 登记为**欠账**(8-Y 不在 chat 族范围内, 只登记不修)',
  },
  {
    // ⭐ 2026-11-19 批次 UX-v4 D组: 巡检「阻塞条」按 blockers 条数门控。
    //   ⇒ 空 = **前置满足**(不是取不到); 巡检源降级时本段已走 FetchNotice +
    //   布尔字段显示「取不到」⇒ 不是沉默的失败。
    // ⚠️ 合并裁定（技术总监 2026-11-20 00:50）: UX-v4 主批与 UX-v4-B3 契约支
    //   **各登记了同一条**(components/AutonomyPanel.tsx, occurrences: 1) ⇒ 只留一条,
    //   取契约支的措辞（多了"降级时走 FetchNotice ⇒ 不沉默"这一句）。
    //   两条指向同一个组件的同一段门控, 不是两处不同消费点 ⇒ 不是"跨文件共享"。
    file: 'components/AutonomyPanel.tsx',
    occurrences: 1,
    reason: '巡检阻塞条: blockers 为空 = 前置满足(不是"取不到"); 巡检源降级时该段走 FetchNotice + 布尔字段显示「取不到」⇒ 不沉默',
  },
]
