/**
 * ============================================================
 * VirtualOffice.tsx — 虚拟办公室 (全局态势页)
 * ============================================================
 *
 * 为什么要有这一页:
 *   员工名册是一份**清单** —— 你看得到"有谁", 看不出"他们在干什么"。
 *   办公室是同一批人的**态势** —— 一屏扫过去就知道谁在跑、谁卡着等人批、
 *   谁排着队。名册回答"有谁", 办公室回答"此刻"。
 *
 * ⭐ 三条纪律:
 *   1. **失败 ≠ 全员空闲**: 概览拉不到就显式报错, 绝不渲染成六个"空闲"
 *      工位 —— 那会把一次数据库故障说成"大家都没干活"。
 *   2. **状态未知 ≠ 空闲**: 后端判据不可信时下发 unknown, 这里显示
 *      "状态未知"。这两条是同一个原则的两个方向。
 *   3. **轮询只在挂载期间**: startPolling/stopPolling 挂在 useEffect 的
 *      清理函数上 —— 离开这个视图就不再轮询, 回来再重新开始。
 *
 * ⚠️ 这里**不请求 /api/employees**: 办公室需要的一切都由 /api/office
 *   一次返回。侧栏的 30s 名册轮询拉的是另一个端点, 两者不重叠。
 *
 * ⭐ 为什么上方是"公告板"而不是一排标签:
 *   公告板是**真实 HTML 文本** —— 可以选中、可以读屏、可以复制。
 *   它回答的是"此刻全局是什么情况", 与每个工位头顶的状态是两件事。
 * ============================================================
 */

import { useEffect, useMemo } from 'react'
import { Empty } from 'antd'
import OfficeScene, { OFFICE_ROW_MODIFIERS } from './OfficeScene'
import OfficeEmployeeDrawer from './OfficeEmployeeDrawer'
import { useOfficeStore } from '../stores/office'
import type { OfficeEmployee } from '../api/office'

export default function VirtualOffice() {
  const employees = useOfficeStore((s) => s.employees)
  const loading = useOfficeStore((s) => s.loading)
  const error = useOfficeStore((s) => s.error)
  const degraded = useOfficeStore((s) => s.degraded)
  const selectedEmployeeId = useOfficeStore((s) => s.selectedEmployeeId)
  const detail = useOfficeStore((s) => s.detail)
  const loadingDetail = useOfficeStore((s) => s.loadingDetail)
  const detailError = useOfficeStore((s) => s.detailError)
  const loadOverview = useOfficeStore((s) => s.loadOverview)
  const selectEmployee = useOfficeStore((s) => s.selectEmployee)
  const startPolling = useOfficeStore((s) => s.startPolling)
  const stopPolling = useOfficeStore((s) => s.stopPolling)

  // ⭐ 轮询生命周期: 挂载开始, 卸载停止。
  //   startPolling 内部幂等, 所以 StrictMode 的双挂载不会堆出两个定时器。
  useEffect(() => {
    startPolling()
    return () => stopPolling()
  }, [startPolling, stopPolling])

  // employee_id -> 展示名, 供抽屉把转交目标 id 解析成名字。
  const nameOf = useMemo(() => {
    const map = new Map(employees.map((e) => [e.employee_id, e.display_name]))
    return (id: string) => map.get(id) ?? id
  }, [employees])

  // ⭐ 公告板上的四个计数。⭐ 统计口径与后端一致:
  //   "等审批"数的是**主状态为 awaiting_approval 的人**, 与每个工位
  //   头顶的徽标同源 —— 公告板与工位不许给出两个不同的答案。
  const counts = useMemo(
    () => ({
      running: employees.filter((e) => e.work_state === 'running').length,
      pending: employees.filter((e) => e.work_state === 'awaiting_approval').length,
      queued: employees.filter((e) => e.work_state === 'queued').length,
    }),
    [employees],
  )

  // ⭐ 概览失败 → 显式错误态。**不渲染"全员空闲"**。
  if (error && employees.length === 0) {
    return (
      <div className="office-page">
        <Empty
          style={{ padding: '80px 24px' }}
          description={
            <span style={{ color: 'var(--text-secondary)' }}>
              取不到办公室的实时状态
              <br />
              <span style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-sm)' }}>
                {error}
              </span>
              <br />
              <span style={{ color: 'var(--text-tertiary)', fontSize: 'var(--text-sm)' }}>
                这不是"大家都没在干活" —— 是没取到数据。
              </span>
            </span>
          }
        />
      </div>
    )
  }

  if (loading && employees.length === 0) {
    // 骨架的形状对齐真实场景: 一面墙 + 三排工位。
    // ⭐ 骨架工位**不带** data-testid / .office-desk ——
    //   否则"有几个工位"的断言会被骨架占位。
    return (
      <div className="office-page">
        <div className="office-scene">
          <div className="office-room">
            <div className="office-room-wall office-room-wall-skeleton" />
            <div className="office-room-floor">
              <div className="office-desks">
                {OFFICE_ROW_MODIFIERS.map((modifier) => (
                  <div key={modifier} className={`office-desk-row office-desk-row-${modifier}`}>
                    {[0, 1, 2].map((col) => (
                      <div key={col} className="office-desk-cell office-desk-skeleton">
                        <div className="office-desk-stage">
                          <div className="skeleton" style={{ width: '100%', height: '100%' }} />
                        </div>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    )
  }

  if (employees.length === 0) {
    return (
      <div className="office-page">
        <Empty
          style={{ padding: '80px 24px' }}
          description={
            <span style={{ color: 'var(--text-secondary)' }}>
              名册里还没有员工。
              <br />
              员工由后端 <code style={{ color: 'var(--brand-text)' }}>app/domain/employees_profiles/</code>{' '}
              的 profile 声明注册。
            </span>
          }
        />
      </div>
    )
  }

  return (
    <div className="office-page">
      <div className="office-header">
        <div>
          <h1 className="office-title">虚拟办公室</h1>
          <div className="office-subtitle">实时态势 · 每 10 秒刷新一次</div>
        </div>
        {/* ⭐ degraded 显式摆出来 —— 判据不可信时不能装作一切正常 */}
        {degraded && (
          <span className="office-degraded-banner" data-testid="office-degraded">
            状态数据不完整 —— 当前显示的是"状态未知"，不是"空闲"
          </span>
        )}
      </div>

      {/* ⭐ 公告板: 全局汇总。真实 HTML 文本(可选中/可读屏), 不用 antd Tag。 */}
      <div className="office-hud" data-testid="office-hud">
        <span className="office-hud-item">
          <span className="office-hud-value">{employees.length}</span> 位员工在册
        </span>
        <span className="office-hud-sep" aria-hidden="true">
          ·
        </span>
        <span className="office-hud-item office-hud-item-running">
          <span className="office-hud-value">{counts.running}</span> 人在执行
        </span>
        <span className="office-hud-sep" aria-hidden="true">
          ·
        </span>
        <span className="office-hud-item office-hud-item-pending">
          <span className="office-hud-value">{counts.pending}</span> 人等审批
        </span>
        <span className="office-hud-sep" aria-hidden="true">
          ·
        </span>
        <span className="office-hud-item office-hud-item-queued">
          <span className="office-hud-value">{counts.queued}</span> 人排队
        </span>
      </div>

      {/* ⭐ 卡序 = employee_id 字典序(与名册一致)。工位是固定座位,
          人不该因为忙就换位置 —— 位置跳变会让"盯着某个人看"失效。 */}
      <OfficeScene employees={employees as OfficeEmployee[]} onOpen={selectEmployee} />

      <OfficeEmployeeDrawer
        detail={detail}
        loading={loadingDetail}
        error={detailError}
        nameOf={nameOf}
        onClose={() => selectEmployee(null)}
        onRetry={() => {
          if (selectedEmployeeId) void selectEmployee(selectedEmployeeId)
        }}
      />
    </div>
  )
}
