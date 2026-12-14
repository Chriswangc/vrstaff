/**
 * api/chat.ts — 对话 + 反馈 API
 * 改用 api/client.ts 的 request() — 自动加 Authorization header + 401 自动 refresh.
 * SSE chat 调用在 stores/chat.ts 用 fetchStream 走 query token.
 */

import { request } from './client'

/** 获取对话列表（分页）
 *
 * ⭐ 2026-09-29: 加 limit/offset。原实现一次性拉全量 —— 生产库被测试数据
 * 堆到 478 条时，admin 每次登录都要拉全量、前端侧栏全量渲染。
 *
 * ⚠️ 返回体新增 `total`（同一过滤条件下的总数）与每条的 `owner_id`/`owner_name`
 *    —— 前端靠后者区分"我的会话"与"其他用户的会话"（侧栏分区展示）。
 *
 * ⭐⭐ 2026-10-30 批次 8-H: 返回体再加 `mine_count` / `others_count`
 *    —— **按归属分组的总条数**，**不受分页限制**。
 *    ⭐ 为什么 `total` 不够用：admin 的 `total` 是**全部可见行数**（含别人的），
 *      不是"我的"；普通用户的 `total` 只算严格自己的，而产品口径是「缺省即自己」
 *      ⇒ 两种角色下 `total` 都不能直接当"我的会话"计数。
 *    ⚠️ 两个字段是**可选**的：后端没升级时为 undefined ⇒ 前端退回旧口径。
 *
 * ⭐⭐⭐ 2026-10-30 批次 8-I: 返回体再加 `pending_count` / `pending_conversations`
 *    —— 「有 N 个对话在等你补充信息」的那个 N，以及**能跳过去**的摘要。
 *    ⭐ 为什么 `total` 也不够用：挂起追问的会话**可能排在第一页之外**
 *      （列表按 updated_at DESC，分页上限 50）⇒ 前端只看**已加载的那一页**
 *      ⇒ 横幅会**整个不出现** ⇒ 那条对话从此"半死不活"。
 *    ⚠️ 两个字段同样是**可选**的：后端没升级时为 undefined ⇒ 前端退回旧口径。
 */
export async function getConversations(limit = 50, offset = 0, q = '') {
  // ⭐⭐⭐ 8-K: 搜索走**服务端**。
  //   旧实现是前端对**已加载的那一页**(≤50)做客户端过滤 ⇒ 第一页之外的会话搜不到
  //   ⇒ 用户以为对话丢了(探针实测: 第一页 50 行里含关键字的标题 **0** 条)。
  //   ⚠️ q 必须 encodeURIComponent: 用户可能搜 "报销/2024" 这种带斜杠的词
  //   ⇒ 不转义会把 URL 拆坏、参数丢失 ⇒ 搜索"静默失效"。
  const query = q.trim() ? `&q=${encodeURIComponent(q.trim())}` : ''
  return request<{
    conversations: any[]
    total: number
    mine_count?: number
    others_count?: number
    /** ⭐⭐⭐ 8-I: 我名下**挂起追问**的会话总数（不受分页限制） */
    pending_count?: number
    /** ⭐⭐⭐ 8-I: 挂起会话的摘要列表（跳过去用；上限 20，pending_count 才是真总数） */
    pending_conversations?: Array<{
      id: string
      title: string
      created_at: string
      updated_at: string
      message_count?: number
      pending_interrupt?: boolean
      owner_id?: string
    }>
  }>(`/conversations?limit=${limit}&offset=${offset}${query}`)
}

/**
 * 新建对话
 *
 * ⭐ 可带 id (2026-10-29 浏览器级回归抓到的真实缺陷):
 *   前端的"新建会话"是**本地草稿** —— 它自己生成 id, 而后端要等第一条消息
 *   走完才落库 ⇒ 在那之前给会话改名, PUT /conversations/{id}/title 必然 404,
 *   而 rename() 吞掉异常 ⇒ 用户改的名字**刷新后就没了**。
 *   ⇒ 带上本地 id 把它真正建出来, 改名才有落点。
 */
export async function createConversation(title?: string, id?: string) {
  return request<{ id: string; title: string; created_at: string }>('/conversations', {
    method: 'POST',
    body: JSON.stringify({ title: title || '新对话', ...(id ? { id } : {}) }),
  })
}

/** 获取对话详情 */
export async function getConversation(id: string) {
  return request<any>(`/conversations/${id}`)
}

/** 删除对话 */
export async function deleteConversation(id: string) {
  return request<{ deleted: boolean }>(`/conversations/${id}`, {
    method: 'DELETE',
  })
}

/** 重命名对话 */
export async function renameConversation(id: string, title: string) {
  return request<{ ok: boolean; id: string; title: string }>(`/conversations/${id}/title`, {
    method: 'PUT',
    body: JSON.stringify({ title }),
  })
}

/**
 * ⭐ 置顶 / 取消置顶 (2026-12-15)
 *
 * 落库 conversations.pinned ⇒ 刷新页面后置顶仍在。
 * 列表排序 pinned DESC, updated_at DESC ⇒ 置顶会话永远排最前。
 */
export async function pinConversation(id: string, pinned: boolean) {
  return request<{ ok: boolean; id: string; pinned: boolean }>(`/conversations/${id}/pin`, {
    method: 'PUT',
    body: JSON.stringify({ pinned }),
  })
}

/** 提交反馈 */
export async function submitFeedback(
  messageId: string,
  rating: 'up' | 'down',
  comment?: string,
) {
  return request<{ received: boolean }>('/feedback', {
    method: 'POST',
    body: JSON.stringify({ message_id: messageId, rating, comment }),
  })
}
