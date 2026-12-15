/**
 * stores/conversation.ts — Zustand 对话历史状态
 *
 * 双通道同步策略:
 *   - 发送消息: 本地即时更新（乐观更新），后端在 SSE 完成后落库
 *   - 加载/删除: 走后端 API，刷新页面后历史不丢
 * 后端不可用时自动降级为纯本地模式
 */

import { create } from 'zustand'
import {
  getConversations,
  getConversation,
  deleteConversation as apiDeleteConversation,
  renameConversation as apiRenameConversation,
  pinConversation as apiPinConversation,
  createConversation as apiCreateConversation,
} from '../api/chat'
// ⭐⭐⭐ 8-H: 删会话时要判断"删掉的是不是我的" ⇒ 才知道该扣 mine_count 还是 others_count。
//   ⚠️ 无循环引用风险: stores/auth.ts 只依赖 zustand + api, 不反向依赖本 store。
import { useAuthStore } from './auth'

export interface Message {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  created_at: string
}

export interface Conversation {
  id: string
  title: string
  created_at: string
  updated_at: string
  message_count?: number
  messages: Message[]
  /**
   * ⭐ 会话归属 (2026-09-29): 侧栏据此分区显示"我的会话"与"其他用户"。
   * 后端 LEFT JOIN users 带出；孤儿会话(用户已删) owner_name 为 "(已删除用户)"。
   * 本地新建的会话没有这两个字段(undefined) —— 判定归属时要按"缺省即自己"处理。
   */
  owner_id?: string
  owner_name?: string
  /**
   * ⭐⭐⭐ 这条会话是**本地草稿**, 后端**还没有**这一行 (2026-10-30 批次 8-H)。
   *
   * 背景: 侧栏分组标题的括号里要写「我名下有多少条会话」, 而那个数来自后端
   * (mine_count, 不受分页限制)。但用户点「新建会话」时, 前端造的是
   * **只有本地 id** 的草稿 —— 后端要等第一条消息走完才建行
   * (或改名时才会建) ⇒ 那一刻后端的 mine_count **不含**它。
   * ⇒ 若标题只用后端数, 用户新建一条会话后**数字不变** ⇒ 又一处"显示与实际不符"。
   *
   * ⇒ 所以要给草稿**显式打标**: 计数 = 后端 mine_count + 仍带此标记的草稿数。
   * ⇒ 标记在**落库成功后**清掉 (rename 的 PUT / rename 的 fallback POST /
   *   flushPendingTitle 三条落库信号, 见各实现处) ⇒ 任何时候都不会重复计数。
   *
   * ⚠️ 它是**纯前端内存标记**, 刷新后草稿消失(现状如此), 不落库。
   */
  local_draft?: boolean
  /**
   * ⭐⭐⭐ 这条会话正**挂在诊断追问上**, 等用户补充信息 (2026-10-29 · D-8)。
   *
   *   后端在 interrupt() 真正执行时置位, 图跑完(没有挂起)时清零。
   *
   *   ⭐⭐ 为什么前端必须知道它 —— 这是 8-E 实测出来的真缺陷:
   *     HITL 的后端语义是"**pending ⇒ 下一条消息即 Command(resume)**",
   *     也就是"发到**这条会话**的下一条消息"会被当成"对追问的补充信息",
   *     而不是新问题。
   *     ⇒ 只要界面**自动选中**了这条挂起会话, 用户在**任何别的上下文**
   *       (员工工作台 / 换个话题)问的任何问题, 都会被后端吞成旧追问的回复
   *       ⇒ 提问消失, 助手重新答那条旧问题, 用户一脸懵。
   *   ⇒ 加载列表时**不自动选中**带这个标记的会话 (见 pickInitialConversationId)。
   */
  pending_interrupt?: boolean
  /**
   * ⭐ 置顶状态 (2026-12-15)。
   *
   * 后端落库 conversations.pinned；列表排序**置顶优先**（pinned DESC,
   * updated_at DESC）⇒ 刷新页面后置顶仍在、仍排最前。
   * 本地草稿没有这个字段（缺省 = 未置顶）。
   */
  pinned?: boolean
  /**
   * ⭐⭐ 待落库的**首次自动命名** (2026-10-29 浏览器级回归抓到的真实缺陷)。
   *
   *   症状: 用户发第一条消息后, 左栏里那条会话显示的是**首条消息的前 20 字**
   *   (addMessage 在内存里改的名), 但后端存的标题还是占位名"新对话" ——
   *   刷新一下, 标题就打回"新对话", 用户刚起的话题名**没了**。
   *
   *   根因: 命名规则只活在**前端内存**里, 从没发给后端。
   *   而后端 chat.py 里那两处 `ensure_conversation(..., title=message[:20])`
   *   看着像在命名, 其实是**空转** —— ensure_conversation 用 INSERT OR IGNORE,
   *   记录已存在就跳过, 标题永远不会被更新(请求入口处已经用默认标题建好行了)。
   *
   *   ⭐ 为什么不能"改完名就立刻 PATCH": 此刻后端**还没有这条会话**
   *   (它在请求开始、响应头发出之前才 ensure), 立刻 PATCH 会 404。
   *   ⇒ 记下 pendingTitle, 等服务端确认存在后再 flushPendingTitle 落库。
   */
  pendingTitle?: string
}

interface ConversationState {
  conversations: Conversation[]
  activeConversationId: string | null

  // 派生属性（通过 get() 计算而非存储）
  activeConversation: () => Conversation | null
  activeMessages: () => Message[]

  create: (title?: string) => Conversation
  setActive: (id: string) => void
  addMessage: (message: Message) => void
  appendToLastMessage: (content: string) => void
  replaceLastMessage: (content: string) => void
  /**
   * ⭐⭐⭐ 8-V: 往**指定会话**的最后一条 assistant 消息追加内容。
   *
   * 为什么需要"指定会话"这个参数 (而不是只有"当前会话"这一个落点):
   *   流式 token 的落点若由"写入时刻的当前选中会话"决定, 那么
   *   **用户在生成途中切到别的会话**, 这一轮剩下的 token 就会追加到
   *   **新会话**的最后一条消息上 ⇒ A 的回答写进了 B (内容污染 + A 丢答案)。
   *   ⇒ 落点必须由"**发起这一轮时**的会话 id"决定 —— 它在这一轮里是**常量**。
   */
  appendToMessageOf: (conversationId: string, content: string) => void
  /**
   * ⭐⭐⭐ 8-V: 替换**指定会话**的最后一条 assistant 消息 (safety 层改写回答)。
   * 理由同 appendToMessageOf —— replace 也必须落在这一轮所属的会话上。
   */
  replaceMessageOf: (conversationId: string, content: string) => void
  truncateFrom: (messageId: string) => void
  /** 首屏加载 (替换) / 追加下一页, 依据是否传 append */
  loadFromServer: (append?: boolean) => Promise<void>
  /** ⭐ 侧栏滚动到底部时加载下一页 (2026-09-29 分页) */
  loadMore: () => Promise<void>
  fetchMessages: (id: string) => Promise<void>
  remove: (id: string) => Promise<void>
  rename: (id: string, title: string) => Promise<void>
  /**
   * ⭐ 置顶 / 取消置顶 (2026-12-15)。
   * 乐观更新并重排（置顶优先），再持久化到 PUT /conversations/{id}/pin；
   * 本地草稿还没落库时先建行再置顶（与 rename 的 404 兜底同款）。
   */
  setPinned: (id: string, pinned: boolean) => Promise<void>
  /**
   * ⭐ 把"首次自动命名"落库 (2026-10-29 浏览器级回归抓到)。
   *   必须在**服务端确认这条会话已存在之后**调用 —— 后端在请求入口处
   *   (响应头发出之前) 才 ensure 出这一行, 早一步 PATCH 只会 404。
   *   落库失败时保留 pendingTitle, 下一次再试(不丢标题)。
   */
  flushPendingTitle: (id: string) => Promise<void>
  /**
   * ⭐⭐⭐ 8-H: 清掉某条会话的「本地草稿」标记 —— **落库成功后**必须调用。
   *
   * 为什么要有这个动作: 侧栏分组标题的数 = 后端 mine_count + 仍带草稿标记的条数。
   * 一旦这条会话真的进了后端, 后端的 mine_count 就已经算上它了
   * ⇒ 前端必须**同时**把草稿标记摘掉, 否则**被数两遍**。
   *
   * ⭐ 落库信号有三条, 三条都要清 (否则会漏):
   *   ① rename 的 PUT 成功 —— 后端本来就有这一行(之前发过消息)
   *   ② rename 的 fallback POST 成功 —— 用户只改名不发消息
   *   ③ flushPendingTitle 成功 —— 用户只发消息不改名
   */
  clearDraftFlag: (id: string) => void

  /**
   * ⭐⭐ 标记/取消标记某条会话的"挂起追问"态 (2026-10-29 · D-8)。
   *
   *   置位时机: 收到 SSE 的 interrupt 事件 (图真的挂起了)。
   *   清零时机: 收到 done 且 `interrupted` 不为真 (这一轮没有挂起)。
   *
   *   ⚠️ 为什么要有本地这一份: 后端列表接口也会带这个标记, 但那是**加载时**
   *     的快照 —— 用户刚被追问完, 侧栏上必须**立刻**出现"等你补充"的徽标,
   *     等下次刷新才出现 = 徽标在骗人。
   */
  setPending: (id: string, pending: boolean) => void

  /** ⭐ 分页状态 (2026-09-29) */
  total: number
  hasMore: boolean
  loadingMore: boolean
  /**
   * ⭐⭐⭐ 8-K: 当前**搜索词**（空 = 不搜索）。
   *
   * 为什么它住在 store 而不是组件里: 搜索是**服务端**的 ⇒
   * 「翻页的 offset」「这次请求带不带 q」都得知道它 ⇒
   * 放在组件里就会出现"store 不知道搜的是什么"。
   */
  searchQuery: string
  /**
   * ⭐⭐⭐ 8-K: 设置搜索词 —— **防抖**后重新拉列表。
   *
   * - 空搜索 ⇒ 拉回**未过滤**的列表(取消搜索);
   * - 非空 ⇒ 拉回**服务端过滤后**的命中集合。
   *
   * ⚠️ 与「本地草稿」的关系: 草稿还没落库 ⇒ **服务端不知道它**
   *   ⇒ 侧栏对它仍要做**客户端**过滤(见 Sidebar.tsx)。
   */
  setSearchQuery: (q: string) => void
  /**
   * ⭐⭐⭐ "我名下"的**总条数**与"别人名下"的**总条数** (2026-10-30 批次 8-H)。
   *
   * 为什么不能拿 `total` 当"我的会话"计数:
   *   · admin 的 `total` 是**全部可见行数**(含别人的), 不是"我的";
   *   · 普通用户的 `total` 只算 `user_id = ?` 的**严格**自己的,
   *     而产品口径是「**缺省即自己**」(无归属的也算自己的) ⇒ 两个口径不相等。
   * ⇒ 后端另给 `mine_count` / `others_count` (不受分页限制), 这里原样存着。
   *
   * ⚠️ **必须容忍字段缺失**: 后端没升级时这两个字段是 undefined
   *   ⇒ 侧栏退回"数已加载的那一页"的旧口径 (前端单独升级、后端没升的窗口期)。
   */
  mineCount?: number
  othersCount?: number

  /**
   * ⭐⭐⭐ 8-I: 我名下**正挂在诊断追问上**的会话总数（后端给，**不受分页限制**）。
   *
   * 为什么必须有它: 侧栏顶部横幅写「有 N 个对话在等你补充信息」。
   * 而挂起追问的会话**可能排在第一页之外**（列表按 `updated_at DESC`，分页上限 50）
   * ⇒ 前端只看**已加载的那一页** ⇒ 横幅会**整个不出现**
   * ⇒ 那条对话从此"半死不活" —— 而这个横幅存在的理由正是让它可见。
   *
   * ⚠️ **必须容忍字段缺失**: 后端没升级时是 undefined
   * ⇒ 侧栏退回"数已加载的那一页"的旧口径（前端先升、后端没升的窗口期）。
   */
  pendingCount?: number
  /**
   * ⭐⭐⭐ 8-I: 挂起会话的**摘要列表**（后端给，上限 20）。
   *
   * 为什么要有它（不只是给个数）: 横幅的「去补充」要**跳到**那条会话，
   * 而目标会话**可能不在已加载的列表里**
   * ⇒ `fetchMessages` 会因为"找不到这行"直接 return ⇒ 正文永远不拉
   * ⇒ 跳过去是**一片空白**。
   * ⇒ 有了这份摘要，前端就能把那一行**补进列表**，再切过去 ⇒ 不空白。
   */
  pendingConversations?: PendingConversationSummary[]

  /**
   * ⭐⭐⭐ 8-I: **服务器已经给了多少行** —— 它是**翻页游标**，不是"显示了几条"。
   *
   * ⚠️ 为什么不能直接用 `conversations.length`:
   *   8-I 会把"排在第一页之外的挂起会话"**补进列表**（否则「去补充」跳过去是空白）
   *   ⇒ `conversations.length` 会比服务器给的行数**多 1**
   *   ⇒ 翻页 offset 多 1 ⇒ **中间那一条会话被静默跳过**（用户永远看不到它）。
   *
   * ⭐⭐ 而"界面上显示了几条"**仍然**用 `conversations.length`:
   *   补进去的那条**确实在界面上** ⇒「已加载 51 / 71」是**真话**;
   *   若写成 50 ⇒ 用户看到 51 条却被告知「已加载 50」⇒ 又一处"显示与实际不符"。
   *   ⇒ 两个数**各管一件事**(一个是游标、一个是显示), 不能互相顶替。
   */
  serverRowsServed?: number

  /**
   * ⭐⭐⭐ 8-V: **本地已删除的会话 id** (护栏, 防"删掉的会话被复活")。
   *
   * 为什么需要它:
   *   `setActive` 会把「后端给的挂起会话摘要」**补进列表** (8-I 的机制,
   *   否则跳过去是一片空白)。而 remove() 只把 id 从 pendingConversations
   *   里剔掉 —— 但那份摘要要等到**下一次列表刷新**才更新 ⇒ 这中间
   *   用户点「去补充」⇒ 已删会话被重新塞回列表并选中 ⇒ **复活**。
   *
   * ⚠️ 为什么不在 remove() 里把 pendingConversations 整个清掉:
   *   那份摘要是**后端给的真值**(还有别的挂起会话), 清掉会误伤。
   *   ⇒ 这里只记"这些 id 被我删了" ⇒ 补行时跳过它们。
   *
   * ⭐ 生命周期: 列表刷新(loadFromServer)时清空 —— 那时后端的真值回来了,
   *   如果那条会话后端还在(删除失败), 它理应重新出现。
   */
  deletedIds?: string[]
}

/**
 * ⭐⭐⭐ 8-I: 挂起会话的摘要（后端给的最小形状）。
 *
 * ⚠️ 它必须**足够补成一条合法的 Conversation** —— 前端要把它补进列表,
 * 而 `Conversation` 需要 id/title/created_at/updated_at/messages。
 */
export interface PendingConversationSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
  message_count?: number
  pending_interrupt?: boolean
  owner_id?: string
}

function generateId(): string {
  return `conv_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
}

/** 每页会话数 — 与后端 list 接口默认 limit 一致 */
const PAGE_SIZE = 50

/**
 * ⭐⭐⭐ 8-K: 搜索的**防抖**间隔（毫秒）。
 *
 * 为什么要有防抖: 搜索改成**服务端**之后, 每次按键都是一次网络往返
 * ⇒ 不防抖就是"打一个字发一次请求" ⇒ 用户输入 5 个字 = 5 次请求。
 *
 * ⚠️ 为什么不能去掉防抖换成"回车才搜": 原来的搜索是**客户端**过滤,
 *   **输入即出结果** ⇒ 改成回车触发就是**交互退化**(用户会以为搜索坏了)。
 *   ⇒ 防抖是"保持即时感"与"不打爆后端"之间的折中。
 */
const SEARCH_DEBOUNCE_MS = 250

// ⭐ 模块级: 搜索防抖计时器 + 列表请求序号。
// ⚠️ 计时器放模块级 —— 与 office store 的"单一计时器"同款:
//   组件反复挂载/卸载时, 每个实例各建一个计时器 ⇒ 请求量翻 N 倍。
let searchTimer: ReturnType<typeof setTimeout> | null = null
// ⭐ 每次列表请求领一个号, 只有**最新**那个号的响应才允许落地。
//   ⚠️ 为什么必须: 防抖只能保证"同一串按键只发一次", 但**上一串**的请求
//   可能还在飞 ⇒ 慢响应后到 ⇒ 用**旧结果**覆盖**新结果**
//   ⇒ 界面上表现为"搜了新的, 却看到旧的命中"。
let listSeq = 0

/**
 * 消息计数: 正文已载入时以正文为准, 否则用后端快照。
 *
 * ⭐ 这是"消息条数"的唯一取值口径 (store 内部用它回填 `message_count`)。
 *   ⚠️ 2026-10-29: 原来的消费者是 TopBar 的"X 条消息"角标, 那个壳已随
 *      双模块 IA 重塑删除 ⇒ 现在没有界面直接读它, 但**口径本身仍然要留着**:
 *      `message_count` 是后端契约字段, 一旦哪处开始读它, 必须只有一个口径。
 *   两种状态各有权威来源, 混用就会出现"显示与实际不符":
 *     · messages 非空 → 正文就是全部, 长度**必须**权威。
 *       否则拉列表时的旧快照会把刚发/刚截断的轮次盖掉, 计数只增不减。
 *     · messages 为空 → 正文尚未按需载入 (列表接口不返回正文),
 *       此时长度恒为 0, 只能信后端给的 message_count。
 *   所以是"二选一", 不是"谁存在用谁" —— 后写一个 ?? 就等于让旧快照
 *   在正文已载入后继续生效, 那正是本 bug 的形态。
 */
function resolveMessageCount(conv: Conversation): number {
  return conv.messages.length > 0 ? conv.messages.length : (conv.message_count ?? 0)
}

/**
 * 供 UI 读取会话消息数的**唯一口径**。
 *
 * ⚠️ 不要在组件里自己写 `messages.length` 或 `message_count`:
 *   loadFromServer 会把 messages 置空(列表接口不返回正文), 于是直接数长度
 *   在"刚启动/刚切会话"时恒为 0 —— 这就是用户报的"上方 0 条消息与实际不符"。
 *   也不要用 `message_count ?? messages.length`: 正文已载入后旧快照仍会生效,
 *   计数只增不减。必须交给这个函数按"正文优先、空则用快照"判断。
 */
export function getMessageCount(conv: Conversation | undefined | null): number {
  return conv ? resolveMessageCount(conv) : 0
}

/**
 * ⭐⭐ 加载完会话列表后**该自动选中哪一条** (2026-10-29 · D-8 修法 A)。
 *
 *   规则: 已经选中的不动; 否则选**第一条不是挂起态**的会话。
 *
 *   ⭐⭐ 为什么"挂起态"必须被排除 —— 这是 8-E 浏览器级实测抓到的真缺陷:
 *     后端的 HITL 语义是"pending ⇒ 下一条消息走 Command(resume)",
 *     也就是**发到这条会话的下一条消息**会被当成"对追问的补充信息"。
 *     ⇒ 界面一旦自动选中挂起会话, 用户在别处(员工工作台/换个话题)问的
 *       任何问题都会被吞成旧追问的回复 ⇒ 提问消失, 助手重答旧问题。
 *     ⇒ 自动选中必须是**有意识地避开**挂起会话, 而不是碰巧选到。
 *
 *   ⚠️ 全都是挂起态时返回 null (**不**退回第一条):
 *     退回第一条等于把"吞消息"的坑重新打开; 而 null 会让发送流程
 *     **新建**一条会话 (见 stores/chat.ts::sendMessage), 新会话没有挂起态
 *     ⇒ 提问不会被吞。挂起的那条仍在侧栏里带徽标, 用户可以主动点回去。
 *
 *   ⭐ 抽成纯函数是为了能单独测: 它是这条修复里**唯一**的判定点,
 *     钉住它就够了 (不必为此把整个 store 拖进 jsdom)。
 */
export function pickInitialConversationId(
  current: string | null | undefined,
  incoming: Array<{ id: string; pending_interrupt?: boolean }>,
): string | null {
  if (current) return current
  const selectable = incoming.find((c) => !c.pending_interrupt)
  return selectable ? selectable.id : null
}

/**
 * ⭐⭐⭐ 8-K: 合并服务端行与**本地草稿**行。
 *
 * 为什么必须有这个函数: 8-K 把"搜索"从**客户端过滤**改成**服务端重载**,
 * 而重载的替换分支原本**只留服务端行** ⇒ **本地草稿被抹掉**。
 * ⇒ 后果有两个, 第二个是**数据丢失级**的:
 *   (a) 用户刚点的「新建会话」凭空从侧栏消失;
 *   (b) ⭐⭐ **正在流式输出**的那条会话若还没落库(仍是草稿态),
 *       用户的提问与助手的回答会**一起消失** ——
 *       草稿的 messages 只存在于内存里, 被替换掉就没了。
 *
 * ⚠️ 草稿**不占**服务器的窗口 ⇒ 不影响翻页游标 `serverRowsServed`
 *   (与 8-I「把 pending 会话补进列表」同款处理:
 *    补进去的行**不是**服务器给的行 ⇒ 游标不能算它)。
 *
 * ⚠️ 必须按 id **去重**: 草稿落库后若 `clearDraftFlag` 还没跑到,
 *   服务端行里已经有同一个 id ⇒ 会出现**两行同名会话**。
 */
function mergeDrafts(current: Conversation[], incoming: Conversation[]): Conversation[] {
  const incomingIds = new Set(incoming.map((c) => c.id))
  const drafts = current.filter((c) => c.local_draft === true && !incomingIds.has(c.id))
  // 草稿放最前: 它是用户**刚刚**做的动作(新建/正在聊) ⇒ 与"新建会话置顶"同款。
  // ⭐ 2026-12-15: 但**置顶的会话永远在最前**（置顶优先于草稿）。
  return sortPinnedFirst([...drafts, ...incoming])
}

/**
 * ⭐ 2026-12-15: 置顶优先的稳定分区排序（纯函数）。
 *
 * 规则只有一条: pinned === true 的排前面，其余保持原有相对顺序不变。
 * 为什么不做全量 updated_at 重排: 既有约定「草稿置顶」「改名/发消息只动那一条」
 * 都依赖原顺序；这里只做**稳定分区**，不破坏它们。
 */
export function sortPinnedFirst(conversations: Conversation[]): Conversation[] {
  if (conversations.every((c) => c.pinned !== true)) return conversations
  return [
    ...conversations.filter((c) => c.pinned === true),
    ...conversations.filter((c) => c.pinned !== true),
  ]
}

/**
 * ⭐ 2026-12-15: 置顶 / 取消置顶后的列表重排（纯函数）。
 *
 * · 置顶 ⇒ 提到整张列表最前（置顶区最前）
 * · 取消置顶 ⇒ 落回未置顶区，按 updated_at DESC 找到它的位置
 *   （与服务端 `pinned DESC, updated_at DESC` 同序 ⇒ 取消后不跳位）
 * ⚠️ 本地草稿仍在未置顶区最前（8-K 的既有约定）—— 它语义上是"刚新建"。
 */
export function reorderAfterPin(
  conversations: Conversation[],
  targetId: string,
  pinned: boolean,
): Conversation[] {
  const idx = conversations.findIndex((c) => c.id === targetId)
  if (idx < 0) return conversations
  const target = { ...conversations[idx], pinned }
  const rest = conversations.filter((c) => c.id !== targetId)
  if (pinned) return [target, ...rest]

  const pinnedRest = rest.filter((c) => c.pinned === true)
  const unpinnedRest = rest.filter((c) => c.pinned !== true)
  const drafts = unpinnedRest.filter((c) => c.local_draft === true)
  const others = unpinnedRest.filter((c) => c.local_draft !== true)
  const ts = new Date(target.updated_at || target.created_at || 0).getTime()
  const at = others.findIndex(
    (c) => new Date(c.updated_at || c.created_at || 0).getTime() < ts,
  )
  const insertAt = at < 0 ? others.length : at
  return [
    ...pinnedRest,
    ...drafts,
    ...others.slice(0, insertAt),
    target,
    ...others.slice(insertAt),
  ]
}

/**
 * ============================================================
 * 8-V: 消息写入的**两个落点原语** (纯函数, 可单独测)
 * ============================================================
 *
 * ⭐⭐⭐ 为什么把它们抽成纯函数而不是各写一份:
 *   "往某条会话的最后一条 assistant 消息追加/替换内容"是**一条规则**,
 *   而它现在有**两个消费点** (当前会话版 / 指定会话版)。
 *   ⇒ 规则只写一处 ⇒ 两个消费点共用 ⇒ 改一处两边都跟着改,
 *     不会出现"当前会话那份改了、指定会话那份忘了"的漂移。
 *
 * ⭐ 为什么落点必须能按会话 id 指定:
 *   流式 token 的落点若由"写入时刻的当前选中会话"决定, 用户在生成途中
 *   切到别的会话 ⇒ 这一轮剩下的 token 追加到**新会话**的最后一条消息上
 *   ⇒ A 的回答写进 B (内容污染 + A 丢答案)。
 *   ⇒ 落点由"发起这一轮时的会话 id"决定 —— 它在这一轮里是**常量**。
 */

/** 追加内容到指定会话的最后一条 assistant 消息 (不可变更新)。 */
export function appendToAssistantOf(
  state: { conversations: Conversation[] },
  conversationId: string | null | undefined,
  content: string,
): void {
  if (!content || !conversationId) return
  const conv = state.conversations.find((c) => c.id === conversationId)
  if (!conv || conv.messages.length === 0) return
  const last = conv.messages[conv.messages.length - 1]
  if (last.role !== 'assistant') return

  // ⭐⚠️ 必须**不可变更新**: 原地改 last.content 会让 messages 数组引用不变,
  //   ChatWindow 里 `useConversationStore(s => conv?.messages)` 的 selector
  //   用 Object.is 比较, 引用不变 → 判定"没变" → 不重渲染 → 打字机不动。
  //   (流式期间每 token 都会走到这里, 所以这不是风格问题而是功能性问题。)
  const nextLast: Message = { ...last, content: last.content + content }
  const nextMessages = [...conv.messages.slice(0, -1), nextLast]
  const nextConv: Conversation = { ...conv, messages: nextMessages }

  useConversationStore.setState({
    conversations: state.conversations.map((c) => (c === conv ? nextConv : c)),
  })
}

/** 替换指定会话的最后一条 assistant 消息内容 (safety 层改写回答)。 */
export function replaceAssistantOf(
  state: { conversations: Conversation[] },
  conversationId: string | null | undefined,
  content: string,
): void {
  if (!conversationId) return
  const conv = state.conversations.find((c) => c.id === conversationId)
  if (!conv || conv.messages.length === 0) return
  const last = conv.messages[conv.messages.length - 1]
  if (last.role !== 'assistant') return

  // 同样不可变 —— 理由见 appendToAssistantOf
  const nextLast: Message = { ...last, content }
  const nextMessages = [...conv.messages.slice(0, -1), nextLast]
  const nextConv: Conversation = { ...conv, messages: nextMessages }

  useConversationStore.setState({
    conversations: state.conversations.map((c) => (c === conv ? nextConv : c)),
  })
}

/**
 * ⭐⭐⭐ 8-V: 把一条会话**移到列表最前** (重命名 / 发消息后调用)。
 *
 * 为什么需要它 (D8「本地列表不按 updated_at DESC 重排」):
 *   服务端列表按 `updated_at DESC` 排序, 而**重命名**会把 `updated_at`
 *   顶到最新 (后端 rename_conversation 的 UPDATE 就写了 updated_at)
 *   ⇒ 服务端那边这条会话**排到第一**。
 *   而前端 rename / addMessage 只改内容、不动顺序 ⇒ 界面顺序与服务端不一致
 *   ⇒ 用户刷新一下, 列表**跳位**。
 *
 * ⭐ 为什么是"移到最前"而不是"全量按 updated_at 重排":
 *   · 全量重排会把**本地草稿**(还没落库, 服务端不知道它)也一起排 ——
 *     草稿的 updated_at 可能很旧 ⇒ 被排到中间 ⇒ 用户刚建的会话"沉底"。
 *   · 而"服务端排序键变了"这件事, 只会发生在**被操作的那一条**身上
 *     (改名 / 发了新消息 ⇒ 它的 updated_at 变了) ⇒ 只动那一条即可。
 *
 * ⚠️ 不动本地草稿的位置: 草稿的置顶是 8-K 的既有约定 (mergeDrafts 置顶),
 *   这里保持不变 ⇒ 只把**非草稿**的目标会话提到草稿之后的第一位。
 */
export function promoteConversation(
  conversations: Conversation[],
  targetId: string,
): Conversation[] {
  const idx = conversations.findIndex((c) => c.id === targetId)
  if (idx < 0) return conversations
  const target = conversations[idx]
  const rest = conversations.filter((c) => c.id !== targetId)
  // ⭐ 2026-12-15: 置顶会话被更新/改名 ⇒ 提到**置顶区最前**
  //   (置顶区内部也按最近更新在前，与服务端 pinned DESC, updated_at DESC 同序)。
  if (target.pinned === true) {
    return [target, ...rest]
  }
  // 非置顶目标: 排在**所有置顶会话 + 草稿之后**的第一位
  // (置顶会话永远最前；草稿置顶是 8-K 的既有约定)。
  const pinnedCount = rest.filter((c) => c.pinned === true).length
  const draftCount = rest.filter((c) => c.pinned !== true && c.local_draft === true).length
  const insertAt = pinnedCount + draftCount
  return [...rest.slice(0, insertAt), target, ...rest.slice(insertAt)]
}

export const useConversationStore = create<ConversationState>((set, get) => ({
  conversations: [],
  activeConversationId: null,
  // ⭐ 分页状态 (2026-09-29)
  total: 0,
  hasMore: false,
  loadingMore: false,
  // ⭐⭐⭐ 8-K: 搜索词(空 = 不搜索)
  searchQuery: '',

  // ⭐⭐⭐ 8-K: 设置搜索词 —— 防抖后重新拉列表。
  setSearchQuery: (q: string) => {
    set({ searchQuery: q })
    // ⚠️ 单一计时器: 每次都**清掉上一个** ⇒ 一串按键只发一次请求。
    if (searchTimer) clearTimeout(searchTimer)
    searchTimer = setTimeout(() => {
      searchTimer = null
      void get().loadFromServer(false)
    }, SEARCH_DEBOUNCE_MS)
  },
  // ⭐⭐⭐ 8-H: 后端给的按归属分组的总条数 (undefined = 后端还没给 ⇒ 退回旧口径)
  mineCount: undefined,
  othersCount: undefined,

  // 派生属性：当前活跃会话对象
  activeConversation: () => {
    const state = get()
    return state.conversations.find((c) => c.id === state.activeConversationId) ?? null
  },

  // 派生属性：当前活跃会话的消息列表
  activeMessages: () => {
    const state = get()
    const conv = state.conversations.find((c) => c.id === state.activeConversationId)
    return conv?.messages ?? []
  },

  create: (title) => {
    const conv: Conversation = {
      id: generateId(),
      title: title || '新对话',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      messages: [],
      // ⭐⭐⭐ 8-H: 这是**本地草稿**, 后端还没这一行 ⇒ 侧栏计数要单独把它算上
      local_draft: true,
    }
    set((state) => ({
      // ⭐ 2026-12-15: 新建草稿也遵守「置顶会话永远在最前」
      conversations: sortPinnedFirst([conv, ...state.conversations]),
      activeConversationId: conv.id,
      // 新建后列表多了一条, total 要跟着涨 —— 否则侧栏"共 N 条"与实际不符
      total: state.total + 1,
    }))
    return conv
  },

  setActive: (id) => {
    set((state) => {
      // ⭐⭐⭐ 8-I: 切到一条**不在已加载列表里**的会话时, 先把它**补进列表**。
      //
      //   为什么必须补:
      //     · `fetchMessages` 第一行是 `const conv = conversations.find(c => c.id === id);
      //       if (!conv || ...) return` ⇒ 找不到这行就**直接返回** ⇒ 正文永远不拉;
      //     · 而 `activeMessages` 是 `conversations.find(c => c.id === activeId)?.messages ?? []`
      //       ⇒ 那行不在列表里 ⇒ ChatWindow 渲染**空数组** ⇒ **跳过去是一片空白**。
      //   ⇒ 挂起追问的会话**常常排在第一页之外** ⇒ 这个坑是主路径, 不是边角。
      //
      //   ⭐ 为什么放在 `setActive` 里: 它是"切到某条会话"的**唯一入口**
      //   ⇒ 放这里 ⇒ 谁切都一样, 不会漏掉某条路径。
      //
      //   ⚠️ 只在**后端给了摘要**时才补(后端没升级 ⇒ 没有摘要 ⇒ 无从补);
      //      补的行放在**最前** ⇒ 用户点了"去补充"就能**看见**它。
      const known = state.conversations.some((c) => c.id === id)
      if (known) return { activeConversationId: id }
      // ⭐⭐⭐ 8-V: **已删除的会话不许被补回来**。
      //   补行的那份数据源是 pendingConversations (后端给的挂起会话摘要),
      //   而 remove() 只把 id 从 pendingConversations 里剔掉 —— 但那份摘要
      //   可能**在下一次列表刷新前**仍是旧的 ⇒ 若这里不设护栏,
      //   用户点「去补充」⇒ 已删会话被重新塞回列表并选中 ⇒ 复活。
      //   ⇒ 用一个"本地已删除 id"集合兜底 (刷新后自然清空)。
      if (state.deletedIds?.includes(id)) return { activeConversationId: id }
      const summary = state.pendingConversations?.find((p) => p.id === id)
      if (!summary) return { activeConversationId: id }
      const injected: Conversation = {
        id: summary.id,
        title: summary.title,
        created_at: summary.created_at,
        updated_at: summary.updated_at,
        message_count: summary.message_count,
        messages: [],
        pending_interrupt: true,
        owner_id: summary.owner_id,
      }
      return {
        activeConversationId: id,
        conversations: [injected, ...state.conversations],
      }
    })
  },

  addMessage: (message) => {
    const state = get()
    const conv = state.conversations.find((c) => c.id === state.activeConversationId)
    if (!conv) return

    const nextMessages = [...conv.messages, message]
    // ⭐ 同步计数: 发消息后正文长度才是最新的, 不更新的话计数会**停在
    //   loadFromServer 的旧快照**(刷新才纠正) —— 又一次"显示与实际不符"。
    const nextConv: Conversation = {
      ...conv,
      messages: nextMessages,
      updated_at: new Date().toISOString(),
      // 标题只在该会话还是占位标题时, 用首条用户消息自动命名
      title:
        conv.title === '新对话' && message.role === 'user'
          ? message.content.slice(0, 20) + (message.content.length > 20 ? '...' : '')
          : conv.title,
    }
    nextConv.message_count = resolveMessageCount(nextConv)

    // ⭐⭐ 记下"这个标题是自动命名出来的, 还没落库"(见 Conversation.pendingTitle)。
    //   命名规则只有这一处, 后端不再另算一份 —— 两份规则迟早漂。
    if (nextConv.title !== conv.title) {
      nextConv.pendingTitle = nextConv.title
    }

    set({ conversations: state.conversations.map((c) => (c === conv ? nextConv : c)) })
    // ⭐⭐⭐ 8-V: 发消息 ⇒ 服务端 updated_at 顶到最新 ⇒ 服务端列表里这条排第一
    //   ⇒ 本地也提到最前 (否则刷新后跳位)。见 promoteConversation 的说明。
    set({ conversations: promoteConversation(get().conversations, conv.id) })
  },

  appendToLastMessage: (content) => {
    appendToAssistantOf(get(), get().activeConversationId, content)
  },

  // ⭐⭐⭐ 8-V: 落点由**指定会话 id**决定 —— 见接口上的说明。
  appendToMessageOf: (conversationId, content) => {
    appendToAssistantOf(get(), conversationId, content)
  },

  replaceLastMessage: (content) => {
    replaceAssistantOf(get(), get().activeConversationId, content)
  },

  // ⭐⭐⭐ 8-V: 同上, replace 也必须落在这一轮所属的会话上。
  replaceMessageOf: (conversationId, content) => {
    replaceAssistantOf(get(), conversationId, content)
  },

  truncateFrom: (messageId) => {
    // Phase 5 可控性: 截断式重新生成/消息编辑 — 删除该消息及其后所有消息。
    // 修复旧"重新生成"追加式重发污染上下文的问题 (重新生成 = 截断到
    // 目标用户消息之前 + 重发, 本地即时生效; 服务端历史在刷新后合并)。
    const state = get()
    const conv = state.conversations.find((c) => c.id === state.activeConversationId)
    if (!conv) return
    const idx = conv.messages.findIndex((m) => m.id === messageId)
    if (idx < 0) return
    const nextMessages = conv.messages.slice(0, idx)
    // 截断后消息数变少, 必须同步计数, 否则只增不减
    const nextConv: Conversation = {
      ...conv,
      messages: nextMessages,
    }
    nextConv.message_count = resolveMessageCount(nextConv)
    set({
      conversations: state.conversations.map((c) => (c === conv ? nextConv : c)),
    })
  },

  loadFromServer: async (append = false) => {
    try {
      const state = get()
      // ⭐⭐⭐ 8-K: 本次请求带上的搜索词(空 = 不搜索)。
      //   ⚠️ 从 store 取, 不从参数取 —— 翻页(loadMore)也必须带**当前**的搜索词,
      //   否则"搜出来的第二页"会是未过滤的列表。
      const query = state.searchQuery.trim()
      // ⭐⭐⭐ 8-K: 领一个序号 —— 只有**最新**那个号的响应才允许落地。
      //   ⚠️ 为什么: 防抖只保证"同一串按键只发一次", 但**上一串**的请求可能还在飞
      //   ⇒ 慢响应后到 ⇒ 用**旧结果**覆盖**新结果**
      //   ⇒ 界面表现为"搜了新的, 却看到旧的命中"(与 office store 的轮询竞态同款)。
      const seq = ++listSeq
      // ⭐⭐⭐ 8-I: 翻页 offset 必须是「**服务器已经给了多少行**」,
      //   **不能**用 `state.conversations.length` ——
      //   8-I 会把"排在第一页之外的挂起会话"**补进列表**(否则「去补充」跳过去是空白)
      //   ⇒ conversations.length 会比服务器给的行数**多 1**
      //   ⇒ offset 多 1 ⇒ **中间那一条会话被静默跳过**(用户永远看不到它)。
      const offset = append ? (state.serverRowsServed ?? 0) : 0
      const data = await getConversations(PAGE_SIZE, offset, query)
      // ⭐ 过期响应**直接丢弃** —— 不 set 任何东西(与 office store 同款纪律)。
      if (seq !== listSeq) return
      const incoming = (data.conversations ?? []).map((c: any) => ({ ...c, messages: [] }))
      const total = data.total ?? 0
      // ⭐⭐⭐ 8-H: 后端给的按归属分组的**总条数**(不受分页限制)。
      //   undefined = 后端还没升级 ⇒ 侧栏退回"数已加载的那一页"的旧口径。
      const mineCount = typeof data.mine_count === 'number' ? data.mine_count : undefined
      const othersCount = typeof data.others_count === 'number' ? data.others_count : undefined
      // ⭐⭐⭐ 8-I: 挂起追问的**真总数**与**摘要列表**(不受分页限制)。
      //   undefined = 后端还没升级 ⇒ 横幅退回"数已加载的那一页"的旧口径。
      const pendingCount = typeof data.pending_count === 'number' ? data.pending_count : undefined
      const pendingConversations = Array.isArray(data.pending_conversations)
        ? (data.pending_conversations as PendingConversationSummary[])
        : undefined

      if (append) {
        // ⚠️ 追加必须走**不可变**更新: ChatWindow 用
        //   `useConversationStore(s => conv?.messages)` 订阅, Object.is 比较
        //   引用 —— 原地 push 会让 selector 认为"没变", 侧栏不刷新。
        set((s) => {
          // 去重: 后端按 updated_at 排序, 翻页期间若有新会话插入,
          // 两页可能出现同一条。重复 key 会让 React 列表渲染出错。
          const seen = new Set(s.conversations.map((c) => c.id))
          const fresh = incoming.filter((c: any) => !seen.has(c.id))
          return {
            conversations: [...s.conversations, ...fresh],
            total,
            // ⭐ 计数是**全量**的, 追加页时也要同步(后端重算过了)
            mineCount,
            othersCount,
            // ⭐⭐⭐ 8-I: 挂起数也是**全量**的 ⇒ 追加页时同样要同步
            pendingCount,
            pendingConversations,
            // ⭐⭐⭐ 8-I: 服务器**这一页给了多少行**(翻页游标)
            //   ⚠️ 按**服务器给的**算, 不能按去重后的 fresh.length:
            //   去重掉的只是"已经在列表里的行", 服务器那边的窗口
            //   **照样往前走了 incoming.length 行**
            //   ⇒ 用 fresh.length 会让游标落后 ⇒ 多请求一页(重复), 而不是漏。
            serverRowsServed: (s.serverRowsServed ?? 0) + incoming.length,
            hasMore: s.conversations.length + fresh.length < total,
          }
        })
        return
      }

      if (incoming.length) {
        set((state) => ({
          // ⭐⭐⭐ 8-K: 保留**本地草稿**行(服务端还不知道它们) ⇒ 见 mergeDrafts。
          conversations: mergeDrafts(state.conversations, incoming),
          // ⭐⭐ D-8: 不自动选中"挂起追问中"的会话 (理由见 pickInitialConversationId)
          activeConversationId: pickInitialConversationId(state.activeConversationId, incoming),
          total,
          mineCount,
          othersCount,
          // ⭐⭐⭐ 8-I: 挂起数/摘要也要同步(横幅要用)
          pendingCount,
          pendingConversations,
          // ⭐⭐⭐ 8-V: 列表已刷新 ⇒ 后端真值回来了 ⇒ 清掉"本地已删除"护栏
          //   (若那条会话后端还在(删除失败), 它理应重新出现)。
          deletedIds: [],
          // ⭐⭐⭐ 8-I: 这一页服务器给了多少行(下次翻页的游标)
          serverRowsServed: incoming.length,
          hasMore: incoming.length < total,
        }))
        // ⭐ 2026-12-16 评审修复: 自动选中的会话 (刷新首屏 / 重载回落) 从不经过
        //   onSelect ⇒ 正文从未拉取: 侧栏高亮着它, 主画布却渲染空态 (历史被藏)。
        //   补拉一次 —— fetchMessages 自带"已有正文就跳过"守卫, 已加载/流式中不受影响。
        const activeIdAfter = get().activeConversationId
        if (activeIdAfter) void get().fetchMessages(activeIdAfter)
      } else {
        // 空列表也要同步 total/hasMore, 否则侧栏会以为"还有更多"而一直转圈
        // ⚠️ 8-H: mineCount/othersCount **也要清**, 否则上一轮的陈旧计数会留在界面上
        // ⚠️ 8-I: pendingCount/pendingConversations 同理 —— 空列表时横幅不该还挂着
        // ⚠️⭐ 8-K: **草稿照样保留** —— 搜不到任何东西 ≠ 用户的草稿被删了
        set((state) => ({
          conversations: mergeDrafts(state.conversations, []),
          total: 0,
          hasMore: false,
          mineCount: undefined,
          othersCount: undefined,
          pendingCount: undefined,
          pendingConversations: undefined,
          serverRowsServed: 0,
          // ⭐⭐⭐ 8-V: 列表已刷新 ⇒ 清掉"本地已删除"护栏(同上面的理由)
          deletedIds: [],
        }))
      }
    } catch {
      console.warn('[Conversation] 后端不可用，使用本地模式')
    }
  },

  loadMore: async () => {
    const { hasMore, loadingMore, conversations } = get()
    // 并发保护: 滚动事件高频, 不加锁会连发多次请求导致重复条目
    if (!hasMore || loadingMore) return
    set({ loadingMore: true })
    try {
      await get().loadFromServer(true)
    } finally {
      set({ loadingMore: false })
    }
  },

  fetchMessages: async (id) => {
    const state = get()
    const conv = state.conversations.find((c) => c.id === id)
    if (!conv || conv.messages.length > 0) return
    try {
      const detail = await getConversation(id)
      // ⚠️ getConversation 的返回类型是 any ⇒ 必须**显式标注** msgs,
      //   否则下面 msgs.map((m) => ...) 的参数是隐式 any ⇒ tsc 报 TS7006。
      const msgs: Message[] = detail.messages ?? []
      // ⭐⭐⭐ 8-V: await 期间用户可能已经在**这个会话**里发了消息。
      //   那条消息比服务端这份快照**更新** ⇒ 这次"载入历史"绝不能把它抹掉
      //   (症状: 提问在界面上凭空消失 ⇒ 画布回到空态)。
      //
      //   ⭐ 为什么是**合并**而不是"整份覆盖"或"整份放弃":
      //     · 服务端快照 = 请求发出**那一刻**的历史 (旧的)
      //     · 本地消息   = 期间**新**产生的那几条 (更新的)
      //   ⇒ 写回 = 服务端历史 ++ 本地独有的那几条 (按 id 去重)
      //   ⇒ 既不丢新消息 (提问不消失), 也不把旧问答吃掉 (切回来还得看得到)。
      //   ⚠️ 按 id 去重是安全的: 本地消息用 generateMsgId() 的临时 id,
      //     服务端消息用真 id ⇒ 同一轮不会既本地又服务端各一份。
      //   ⚠️ 写回时必须重新读当前状态, 不用 await 之前抓的旧快照
      //     (旧快照里没有期间新产生的消息 ⇒ 覆盖即丢失)。
      const cur = get().conversations.find((c) => c.id === id)
      if (!cur) return
      const serverIds = new Set(msgs.map((m) => m.id))
      const localOnly = cur.messages.filter((m) => !serverIds.has(m.id))
      const merged = [...msgs, ...localOnly]
      // 正文载入后用**实际条数**回填 message_count。
      // ⚠️ 为什么必须回填: loadFromServer 的 message_count 是拉列表那一刻的
      //   快照, 而本会话在这期间可能刚发过消息。若不回填, 计数会停在
      //   旧快照数, 而气泡里渲染的却是 merged.length 条 —— 又一次对不上。
      //   不可变更新(理由同 appendToLastMessage)。
      const nextConv: Conversation = {
        ...cur,
        messages: merged,
        message_count: merged.length,
      }
      set({
        conversations: get().conversations.map((c) => (c === cur ? nextConv : c)),
      })
    } catch {
      // 加载失败保持空列表
    }
  },

  remove: async (id) => {
    try {
      await apiDeleteConversation(id)
    } catch {
      // 后端删除失败，本地仍删除
    }
    set((state) => {
      const target = state.conversations.find((c) => c.id === id)
      const conversations = state.conversations.filter((c) => c.id !== id)
      let activeConversationId = state.activeConversationId
      if (activeConversationId === id) {
        activeConversationId = conversations[0]?.id || null
      }
      // ⚠️ total 只在实际删掉一条时才减 —— 后端删除失败时本地仍删,
      //   若无条件 -1 会把计数减到负数/与实际不符。
      const removed = conversations.length !== state.conversations.length
      const total = removed ? Math.max(0, state.total - 1) : state.total

      // ⭐⭐⭐ 8-H: mine_count / others_count 是**后端给的真值**,
      //   删了一条之后它就**陈旧**了 ⇒ 侧栏标题会写"我的会话 (61)"而实际 60
      //   ⇒ 又一处"显示与实际不符"。这里就地扣减。
      // ⚠️ 两条纪律:
      //   ① **本地草稿不算**(它从来没进过后端的 mine_count —— 草稿是
      //      靠 draftCount 单独加的) ⇒ 删草稿不能扣 mine_count;
      //   ② mine_count/others_count 是 undefined 时**不要**动它
      //      (那种情况下侧栏用的是"数已加载列表"的旧口径, 会自动跟着变)。
      let mineCount = state.mineCount
      let othersCount = state.othersCount
      if (removed && target && target.local_draft !== true) {
        const myId = useAuthStore.getState().user?.id
        const isMine = !target.owner_id || target.owner_id === myId
        if (isMine) {
          if (typeof mineCount === 'number') mineCount = Math.max(0, mineCount - 1)
        } else if (typeof othersCount === 'number') {
          othersCount = Math.max(0, othersCount - 1)
        }
      }
      // ⭐⭐⭐ 8-V: 删一条挂起中的会话 ⇒ **横幅那一份状态也必须同步**。
      //   旧写法只动了"列表"这一份 (conversations / total / 计数),
      //   而横幅读的是**另一份** (pendingCount / pendingConversations)
      //   ⇒ 删完之后横幅还在, 数字还是 1, 目标还是那条**已被删除**的会话
      //   ⇒ 用户点「去补充」⇒ setActive 会把它**补回列表**(见 setActive)
      //   ⇒ 已删会话复活, 再发消息就被当成"对旧追问的回复"吞掉。
      //   ⇒ 这里把该 id 从 pendingConversations 里剔掉, 并把 pendingCount 减一。
      //   ⚠️ pendingCount 是**后端给的真总数**(不受分页限制) ⇒ 减一是"局部扣减",
      //      与 mineCount/othersCount 的就地扣减同款纪律(下次刷新自然被真值纠正)。
      const pendingConversations = state.pendingConversations?.filter((p) => p.id !== id)
      let pendingCount = state.pendingCount
      if (removed && target && target.pending_interrupt === true) {
        if (typeof pendingCount === 'number') pendingCount = Math.max(0, pendingCount - 1)
      }

      // ⭐⭐⭐ 8-V: 翻页游标要跟着收缩。
      //   serverRowsServed 是"服务器已经给了我们多少行" —— 服务端那边
      //   少了一行(我们删了它) ⇒ 继续用旧游标请求 offset=50, 服务端返回的
      //   是**第 51 行起** ⇒ **服务端第 50 行永远看不到**(用户永远看不到它)。
      //   ⇒ 删掉的若是**服务器下发过的行**(非本地草稿), 游标 -1。
      //   ⚠️ 本地草稿从没进过服务端的窗口 ⇒ 不能减。
      let serverRowsServed = state.serverRowsServed
      if (removed && target && target.local_draft !== true && typeof serverRowsServed === 'number') {
        serverRowsServed = Math.max(0, serverRowsServed - 1)
      }

      return {
        conversations,
        activeConversationId,
        total,
        mineCount,
        othersCount,
        pendingCount,
        pendingConversations,
        serverRowsServed,
        // ⭐⭐⭐ 8-V: 登记"这条被本地删了" ⇒ setActive 不会把它从
        //   pending 摘要里补回列表 (详见 deletedIds 的说明)。
        deletedIds: removed ? [...(state.deletedIds ?? []), id] : state.deletedIds,
        // 删完之后可能刚好装得下全部了, hasMore 要跟着收口
        hasMore: conversations.length < total,
      }
    })
    // ⭐ 2026-12-16 评审修复: 删掉当前会话后自动回落的新 active 同样没走
    //   onSelect ⇒ 正文从未拉取 (回落对象是列表行, messages 恒空)。补拉一次。
    const nextActive = get().activeConversationId
    if (nextActive && nextActive !== id) void get().fetchMessages(nextActive)
  },

  rename: async (id, title) => {
    // ⭐ 乐观更新: 本地**先**改, 再 PATCH 后端。
    //   原来 set 放在 await 之后 ⇒ 界面要等一个往返才变名; 而那个窗口里
    //   用户发消息, addMessage 会看到旧标题(还是占位名)并把它自动命名盖掉 ——
    //   用户刚改好的名字被一条消息吃掉。
    //   ⚠️ 清掉 pendingTitle: 用户手动起的名是**权威**, 不该再被自动命名接管。
    set((state) => ({
      conversations: state.conversations.map((c) =>
        c.id === id ? { ...c, title, pendingTitle: undefined } : c,
      ),
    }))
    // ⭐⭐⭐ 8-V: 重命名 ⇒ 服务端 updated_at 顶到最新 ⇒ 服务端列表里这条排第一
    //   ⇒ 本地也提到最前 (否则刷新后跳位)。见 promoteConversation 的说明。
    set({ conversations: promoteConversation(get().conversations, id) })
    try {
      await apiRenameConversation(id, title)
      // ⭐⭐⭐ 8-H: PUT 成功 ⇒ 后端**已经有**这一行 ⇒ 它不再是"本地草稿"
      //   (草稿标记要清, 否则侧栏会把它在"后端 mine_count"之外再数一遍)
      get().clearDraftFlag(id)
    } catch {
      // ⚠️⚠️ 会话**还没落库**时(本地新建的草稿, 后端要等第一条消息才建行),
      //   PUT /conversations/{id}/title 必然 404。
      //   旧写法把这个异常吞掉 ⇒ 用户改的名字**刷新后就没了**, 而且界面
      //   上看不出任何异常(改名的"成功"是本地乐观更新给的假象)。
      //   ⇒ 404 时改成"先把它建出来"(带本地 id), 名字才有落点。
      try {
        await apiCreateConversation(title, id)
        // ⭐⭐⭐ 8-H: 落库成功 ⇒ 草稿标记清掉(同上)
        get().clearDraftFlag(id)
      } catch {
        // 后端不可用: 保持本地更新(本 store 的乐观更新哲学), 不阻断交互
        // ⚠️ 8-H: 落库失败 ⇒ **保留** local_draft 标记 ⇒ 侧栏照旧把它算作
        //   "我的一条会话"(它确实在列表里), 且不会被重复计数。
      }
    }
  },

  /**
   * ⭐⭐ 标记/取消标记"挂起追问"态 (2026-10-29 · D-8)。见接口上的说明。
   */
  setPending: (id, pending) => {
    if (!id) return
    set((state) => ({
      conversations: state.conversations.map((c) =>
        c.id === id ? { ...c, pending_interrupt: pending } : c,
      ),
    }))
  },

  /**
   * ⭐ 置顶 / 取消置顶 (2026-12-15)
   *
   * 乐观更新: 本地**先**改 pinned 并重排（否则界面要等一个往返才变），
   * 再 PUT 持久化。与 rename 同款兜底: 本地草稿后端还没有这一行 ⇒
   * PUT 404 ⇒ 先 POST 建行（带本地 id），再 PUT 置顶。
   */
  setPinned: async (id, pinned) => {
    set((state) => ({
      conversations: reorderAfterPin(state.conversations, id, pinned),
    }))
    try {
      await apiPinConversation(id, pinned)
    } catch {
      try {
        const conv = get().conversations.find((c) => c.id === id)
        await apiCreateConversation(conv?.title || '新对话', id)
        get().clearDraftFlag(id)
        await apiPinConversation(id, pinned)
      } catch {
        // 后端不可用: 保持本地乐观状态（本 store 的乐观更新哲学），不阻断交互
      }
    }
  },

  /**
   * ⭐⭐ 首次自动命名落库 (2026-10-29 浏览器级回归抓到的真实缺陷)。
   *
   *   修的是这个: 用户发第一条消息 → 左栏显示"首条消息前 20 字"(本地改名),
   *   但后端存的还是占位名"新对话" ⇒ **刷新一下, 话题名就没了**。
   *
   *   为什么不能直接在 addMessage 里改名: 那一刻后端**还没有这条会话**
   *   (它在请求入口处、响应头发出之前才 ensure 出来), 立刻 PATCH 会 404,
   *   而 rename() 吞掉异常只改本地 ⇒ 标题照样丢。
   *   ⇒ 名字先记在 pendingTitle, 等响应头到达(服务端已建好行)再 flush。
   *
   *   失败时**保留** pendingTitle: 下一次发消息还会再试, 不让标题悄悄丢。
   */
  flushPendingTitle: async (id) => {
    const conv = get().conversations.find((c) => c.id === id)
    if (!conv?.pendingTitle) return
    try {
      await apiRenameConversation(id, conv.pendingTitle)
      set((state) => ({
        conversations: state.conversations.map((c) =>
          c.id === id ? { ...c, pendingTitle: undefined } : c,
        ),
      }))
      // ⭐⭐⭐ 8-H: PATCH 成功 ⇒ 服务端**已确认这一行存在**
      //   (这正是 flushPendingTitle 的存在前提) ⇒ 它不再是本地草稿了
      //   ⇒ 草稿标记要清, 否则侧栏会把它在"后端 mine_count"之外再数一遍。
      get().clearDraftFlag(id)
    } catch {
      // 落库失败: 保留 pendingTitle, 下轮再试
      // ⚠️ 8-H: 同样**保留** local_draft 标记(会话确实还没进后端)
    }
  },

  /**
   * ⭐⭐⭐ 8-H: 清掉「本地草稿」标记 —— 落库成功后调用。
   *
   * ⚠️ 用**不可变**更新(和其它 set 一样): ChatWindow 用
   *   `useConversationStore(s => conv?.messages)` 订阅, Object.is 比较引用
   *   ⇒ 原地改会被认为"没变", 侧栏不刷新。
   */
  clearDraftFlag: (id) => {
    set((state) => {
      const target = state.conversations.find((c) => c.id === id)
      // ⭐⭐⭐ 8-H: 草稿**转正**的那一刻, 两份数必须**交接上** ——
      //   后端从这一刻起把这条算进 mine_count 了, 而我们缓存的 mine_count
      //   还是**加载那一刻**的 ⇒ 不 +1 的话侧栏标题 = 旧总数 + 0
      //   ⇒ **比实际少 1**(8-H 自己的实现引入的: 计数从"数已加载列表"
      //   换成"后端总数 + 草稿数"之后, 转正确实要把这两份数接上)。
      // ⚠️ 判据必须是「**清之前**它是不是草稿」, 不是「有没有调用过清标记」——
      //   本来就是服务端来的会话(标记本就是 undefined)时后端早就算上它了
      //   ⇒ 再 +1 就**多**了一条。
      const wasDraft = target?.local_draft === true
      return {
        conversations: state.conversations.map((c) =>
          c.id === id ? { ...c, local_draft: undefined } : c,
        ),
        mineCount:
          wasDraft && typeof state.mineCount === 'number' ? state.mineCount + 1 : state.mineCount,
      }
    })
  },
}))