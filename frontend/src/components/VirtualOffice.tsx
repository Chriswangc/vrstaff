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
 */

import { useEffect, useMemo } from 'react'
import { Empty } from 'antd'
import OfficeDeskCard from './OfficeDeskCard'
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
    // 骨架形状对齐真实工位卡(活动条 + 头像 + 两行字)
    return (
      <div className="office-page">
        <div className="office-grid">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <div
              key={i}
              className="office-desk"
              style={{
                ['--stagger' as string]: i,
                padding: 'var(--space-4)',
                background: 'var(--bg-subtle)',
                border: '1px solid var(--border-default)',
                borderRadius: 'var(--radius-lg)',
              }}
            >
              <div className="skeleton" style={{ height: 3, marginBottom: 12 }} />
              <div style={{ display: 'flex', gap: 12, marginBottom: 'var(--space-3)' }}>
                <div className="skeleton" style={{ width: 48, height: 48, flexShrink: 0 }} />
                <div style={{ flex: 1, paddingTop: 2 }}>
                  <div className="skeleton" style={{ width: '58%', height: 16, marginBottom: 8 }} />
                  <div className="skeleton" style={{ width: '42%', height: 12 }} />
                </div>
              </div>
              <div className="skeleton" style={{ width: '72%', height: 12 }} />
            </div>
          ))}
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
          <div className="office-subtitle">
            {employees.length} 位员工在册 ·
            {employees.filter((e) => e.work_state === 'running').length} 人在执行 ·
            {employees.filter((e) => e.work_state === 'awaiting_approval').length} 人等审批 ·
            {employees.filter((e) => e.work_state === 'queued').length} 人排队
          </div>
        </div>
        {/* ⭐ degraded 显式摆出来 —— 判据不可信时不能装作一切正常 */}
        {degraded && (
          <span className="office-degraded-banner" data-testid="office-degraded">
            状态数据不完整 —— 当前显示的是"状态未知"，不是"空闲"
          </span>
        )}
      </div>

      {/* ⭐ 卡序 = employee_id 字典序(与名册一致)。工位是固定座位,
          人不该因为忙就换位置 —— 位置跳变会让"盯着某个人看"失效。 */}
      <div className="office-grid">
        {employees.map((e: OfficeEmployee) => (
          <OfficeDeskCard key={e.employee_id} employee={e} onOpen={selectEmployee} />
        ))}
      </div>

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
