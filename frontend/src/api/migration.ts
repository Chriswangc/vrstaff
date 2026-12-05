/**
 * ============================================================
 * api/migration.ts — 切片 1 的「迁移态」契约（前端侧）
 * ============================================================
 *
 * ⭐ 后端在切片 1 把五组功能显式停用（决策 71），停用的端点回
 *   **503 + 迁移标记** `{error:"migrating", slice:1, restore_in:"slice-2"}`。
 *   前端据此进**迁移态** —— 明确告诉用户「这个功能正在升级」，
 *   而不是弹一个错误框、或把空列表渲染成「没有待办」。
 *
 * ⭐ 为什么载荷是**扁平三字段**（而不是 FastAPI 默认的 `{"detail": {...}}`）：
 *   它是**对外契约**（前端据此判断「这是迁移，不是故障」）⇒ 前端少剥一层。
 *   后端的唯一构造点在 `backend/app/api/migration.py::migration_body`。
 *
 * ⚠️ 判定必须**精确**：只有 `error === "migrating"` 才算迁移态。
 *   别的 503（真故障）仍然是故障 ⇒ 绝不能把故障演成「正在升级」。
 *
 * ⚠️ 本模块**不 import client.ts**：`MigrationError` 继承 `ApiError`，
 *   而 `client.ts` 又要用本模块的判定函数去抛它 ⇒ 两边互 import 会成环
 *   （类继承在模块求值期就要求父类已定义 ⇒ 环一成立就是运行期 TypeError）。
 *   ⇒ 本模块只放**载荷契约**（纯数据 + 纯函数），
 *     错误类 `MigrationError` 住在 HTTP 层 `client.ts`。
 */

/** 迁移载荷里的 `error` 取值 —— **唯一**的判定依据 */
export const MIGRATION_ERROR = 'migrating'

/** 后端下发的迁移标记（字段名按后端载荷原样，改了要两边一起改） */
export interface MigrationBody {
  error: string
  slice: number
  restore_in: string
}

/** 前端内部用的迁移信息（把后端的下划线字段名转成前端习惯） */
export interface MigrationInfo {
  /** 当前切片号 */
  slice: number
  /** 这个功能在哪个切片恢复（'slice-2' / 'slice-3'） */
  restoreIn: string
}

/**
 * 这个响应体是不是迁移标记？
 * ⭐ 纯函数，且是**判定迁移态的唯一出处** ——
 *   调用方不该自己写 `body.error === 'migrating'`（那种写法散落 N 处 = 迟早有一处漏）。
 */
export function isMigrationBody(body: unknown): body is MigrationBody {
  if (!body || typeof body !== 'object') return false
  const b = body as Record<string, unknown>
  return (
    b.error === MIGRATION_ERROR &&
    typeof b.slice === 'number' &&
    typeof b.restore_in === 'string'
  )
}

/** 迁移载荷 → 前端内部形状（不是迁移载荷就返回 null） */
export function parseMigrationInfo(body: unknown): MigrationInfo | null {
  if (!isMigrationBody(body)) return null
  return { slice: body.slice, restoreIn: body.restore_in }
}

/**
 * 迁移态的一句话说明（**唯一**的文案出处）。
 * ⚠️ 不写死「稍后就好」这种许诺 —— 我们**不知道**什么时候恢复，
 *   只知道在哪个切片恢复 ⇒ 只说切片，不说时间。
 */
export function migrationText(info: MigrationInfo): string {
  return `这个功能正在升级中（切片 ${info.slice}），将在 ${info.restoreIn} 恢复。`
}
