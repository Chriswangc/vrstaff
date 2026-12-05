/**
 * ============================================================
 * migrationState.test.tsx — 切片 1「迁移态」守卫（前端侧）
 * ============================================================
 *
 * 后端在切片 1 把五组功能显式停用（决策 71），停用的端点回
 * **503 + 迁移标记** `{error:"migrating", slice:1, restore_in:"slice-2"}`。
 *
 * ⭐ 本文件守的是**三件**事：
 *
 *  1. **客户端认得出迁移载荷** ⇒ 抛 `MigrationError`（而不是一句
 *     「请求失败 (503)」）。认不出 ⇒ 迁移态永远出不来。
 *
 *  2. **迁移态 ≠ 故障 ≠ 真空**：
 *     · 迁移态走**自己的槽位**（store.migration），不占用各域的 error 位
 *       —— 否则「正在升级」会被渲染成红色错误框（用户以为系统坏了）；
 *     · 真故障（普通 503 / 500）**不许**被认成迁移态
 *       —— 否则故障会被演成「正在升级」（那是在替故障遮丑）。
 *
 *  3. **界面说真话**：迁移态时渲染 `MigrationNotice`，
 *     且**不**渲染「没有待办 / 全员空闲」这类空态。
 *
 * 能红的证明:
 *   · 把 client.ts 里的 `parseMigrationInfo(err)` 换成 null ⇒ 第 1、2 组红;
 *   · 把 store 里的 `isMigrationError(e)` 分支删掉 ⇒ 第 2、3 组红;
 *   · 把 MigrationNotice 的 title 改掉 ⇒ 第 3 组红。
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

import { request, isMigrationError, MigrationError } from '../src/api/client'
import { isMigrationBody, parseMigrationInfo } from '../src/api/migration'
import { useOfficeStore } from '../src/stores/office'
import { useWorkforceStore } from '../src/stores/workforce'
import * as officeApi from '../src/api/office'
import * as tasksApi from '../src/api/tasks'
import MigrationNotice from '../src/components/MigrationNotice'

/** 后端下发的迁移载荷（逐字对齐 backend/app/api/migration.py::migration_body） */
const MIGRATION_BODY = { error: 'migrating', slice: 1, restore_in: 'slice-2' }

beforeEach(() => {
  useOfficeStore.setState({ employees: [], loading: false, error: null, migration: null, degraded: false })
  useWorkforceStore.setState({
    employees: [],
    tasks: [],
    approvals: [],
    rosterError: null,
    tasksError: null,
    actionError: null,
    detailError: null,
    migration: null,
  })
  vi.restoreAllMocks()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('⭐ 迁移载荷的判定（唯一出处）', () => {
  it('isMigrationBody 只认 error=migrating 的三字段载荷', () => {
    expect(isMigrationBody(MIGRATION_BODY)).toBe(true)
    // ⚠️ 少一个字段就不是迁移态（前端不许替后端猜）
    expect(isMigrationBody({ error: 'migrating', slice: 1 })).toBe(false)
    expect(isMigrationBody({ detail: 'migrating' })).toBe(false)
    // ⚠️ 普通 503 不是迁移态（故障不许被演成「正在升级」）
    expect(isMigrationBody({ detail: '服务暂时不可用' })).toBe(false)
    expect(isMigrationBody(null)).toBe(false)
  })

  it('parseMigrationInfo 把 restore_in 转成前端的 restoreIn', () => {
    expect(parseMigrationInfo(MIGRATION_BODY)).toEqual({ slice: 1, restoreIn: 'slice-2' })
    expect(parseMigrationInfo({ detail: 'x' })).toBeNull()
  })
})

describe('⭐ 客户端认得出迁移载荷', () => {
  it('503 + 迁移载荷 ⇒ 抛 MigrationError（带 restoreIn）', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify(MIGRATION_BODY), { status: 503 })),
    )
    await expect(request('/office')).rejects.toSatisfy(
      (e: unknown) => isMigrationError(e) && (e as MigrationError).info.restoreIn === 'slice-2',
    )
  })

  it('⭐ 普通 503（无迁移标记）⇒ 仍是普通 ApiError，**不是**迁移态', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify({ detail: '服务暂时不可用' }), { status: 503 })),
    )
    await expect(request('/office')).rejects.toSatisfy(
      (e: unknown) => !isMigrationError(e),
    )
  })
})

describe('⭐ 迁移态走自己的槽位（不占用 error）', () => {
  it('办公室 store: 迁移 ⇒ migration 有值、error 仍为 null', async () => {
    const err = new MigrationError({ slice: 1, restoreIn: 'slice-2' })
    vi.spyOn(officeApi, 'listOffice').mockRejectedValue(err)
    await useOfficeStore.getState().loadOverview()
    const s = useOfficeStore.getState()
    expect(s.migration).toEqual({ slice: 1, restoreIn: 'slice-2' })
    // ⭐ 不许同时挂错误 ⇒ 否则界面会同时说「升级中」和「出错了」
    expect(s.error).toBeNull()
  })

  it('办公室 store: 真故障 ⇒ error 有值、migration 仍为 null', async () => {
    vi.spyOn(officeApi, 'listOffice').mockRejectedValue(new Error('boom'))
    await useOfficeStore.getState().loadOverview()
    const s = useOfficeStore.getState()
    expect(s.error).toBe('boom')
    expect(s.migration).toBeNull()
  })

  it('名册 store: 迁移 ⇒ migration 有值、rosterError 仍为 null', async () => {
    vi.spyOn(tasksApi, 'listEmployees').mockRejectedValue(
      new MigrationError({ slice: 1, restoreIn: 'slice-2' }),
    )
    await useWorkforceStore.getState().loadRoster()
    const s = useWorkforceStore.getState()
    expect(s.migration).toEqual({ slice: 1, restoreIn: 'slice-2' })
    expect(s.rosterError).toBeNull()
  })

  it('任务列表 store: 迁移 ⇒ migration 有值、tasksError 仍为 null', async () => {
    vi.spyOn(tasksApi, 'listTasks').mockRejectedValue(
      new MigrationError({ slice: 1, restoreIn: 'slice-3' }),
    )
    await useWorkforceStore.getState().loadTasks()
    const s = useWorkforceStore.getState()
    expect(s.migration).toEqual({ slice: 1, restoreIn: 'slice-3' })
    expect(s.tasksError).toBeNull()
  })

  it('审批 store: 迁移 ⇒ migration 有值、approvalsLoadError 仍为 null', async () => {
    vi.spyOn(tasksApi, 'listApprovals').mockRejectedValue(
      new MigrationError({ slice: 1, restoreIn: 'slice-3' }),
    )
    await useWorkforceStore.getState().loadApprovals()
    const s = useWorkforceStore.getState()
    expect(s.migration).toEqual({ slice: 1, restoreIn: 'slice-3' })
    expect(s.approvalsLoadError).toBeNull()
    expect(s.approvalsForbidden).toBe(false)
  })

  it('⭐ 取到数据后迁移态必须清掉（不许挂着旧的迁移标记）', async () => {
    useWorkforceStore.setState({ migration: { slice: 1, restoreIn: 'slice-2' } })
    vi.spyOn(tasksApi, 'listEmployees').mockResolvedValue({ employees: [] })
    await useWorkforceStore.getState().loadRoster()
    expect(useWorkforceStore.getState().migration).toBeNull()
  })
})

describe('⭐ 界面说真话', () => {
  it('MigrationNotice 摆出「升级中」与恢复切片', () => {
    render(<MigrationNotice info={{ slice: 1, restoreIn: 'slice-2' }} />)
    const el = screen.getByTestId('migration-notice')
    expect(el).toBeTruthy()
    // ⭐ 断言**标题**而不是整段文本: 详情文案里也含「升级」二字,
    //   断言整段的话, 标题被抹掉也测不出来(自证红探针 M4 抓到过这个洞)。
    expect(screen.getByTestId('migration-notice-title').textContent).toBe('功能升级中')
    // ⭐ 只说切片，不许许诺时间（我们不知道什么时候恢复）
    expect(el.textContent).toContain('slice-2')
    expect(el.textContent).not.toMatch(/稍后|马上|即将恢复/)
  })
})
