/**
 * ============================================================
 * shell/StationRailGroup.tsx — 左栏「工位」分组
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑 (SPEC §3.3 / R6-Q1)。
 *
 * ⭐ 组内顺序是用户定的:
 *   1. **办公室场景** (组首) —— 虚拟员工模块的默认画布
 *   2. **主管**          —— 编排者门面 (常见问题 / 团队速览)
 *   3. **7 个员工位**     —— 名册数据渲染, 带忙闲状态点
 *   4. **全部员工**       —— 名册卡阵 (工位组的展开形态)
 *
 * ⭐ 工位是**固定座位**: 顺序 = employee_id 字典序, 前端**故意不重排** ——
 *   人不该因为忙就换位置, 位置跳变会让"盯着某个人看"失效。
 *   (与 OfficeScene 的纪律同款。)
 */

import { AppstoreOutlined, BankOutlined, SolutionOutlined } from '@ant-design/icons'
import { RailItem } from './RailGroup'
import { EmployeeAvatar } from '../components/EmployeeAvatar'
import StatusDot from '../components/StatusDot'
import { useWorkforceStore } from '../stores/workforce'
import type { View } from '../views'

interface Props {
  view: View
  activeEmployeeId: string | null
  collapsed: boolean
  onNavigate: (v: View) => void
  onOpenEmployee: (employeeId: string) => void
}

export default function StationRailGroup({
  view,
  activeEmployeeId,
  collapsed,
  onNavigate,
  onOpenEmployee,
}: Props) {
  const employees = useWorkforceStore((s) => s.employees)

  if (collapsed) {
    return (
      <>
        <RailItem
          collapsed
          label="办公室场景"
          icon={<BankOutlined />}
          active={view === 'office'}
          onClick={() => onNavigate('office')}
          testId="rail-office-collapsed"
        />
        <RailItem
          collapsed
          label="主管"
          icon={<SolutionOutlined />}
          active={view === 'chief'}
          onClick={() => onNavigate('chief')}
          testId="rail-chief-collapsed"
        />
        {employees.map((e) => (
          <RailItem
            key={e.employee_id}
            collapsed
            label={e.display_name}
            icon={<EmployeeAvatar employeeId={e.avatar || e.employee_id} size={20} title={e.display_name} />}
            active={view === 'workspace' && activeEmployeeId === e.employee_id}
            onClick={() => onOpenEmployee(e.employee_id)}
            testId={`rail-employee-${e.employee_id}`}
          />
        ))}
      </>
    )
  }

  return (
    <>
      <RailItem
        label="办公室场景"
        icon={<BankOutlined />}
        active={view === 'office'}
        onClick={() => onNavigate('office')}
        testId="rail-office"
      />
      <RailItem
        label="主管"
        icon={<SolutionOutlined />}
        active={view === 'chief'}
        onClick={() => onNavigate('chief')}
        testId="rail-chief"
      />

      <div className="rail-divider" aria-hidden="true" />

      {employees.map((e) => (
        <RailItem
          key={e.employee_id}
          label={e.display_name}
          icon={<EmployeeAvatar employeeId={e.avatar || e.employee_id} size={20} title={e.display_name} />}
          active={view === 'workspace' && activeEmployeeId === e.employee_id}
          tail={
            // ⭐⭐ 2026-10-31 批次 8-U: 状态点表示的是 **running**(真在推进)。
            //   此前用 `status === 'busy'`(有非终态任务) ⇒ 一个**卡在审批闸上**
            //   的人被点成"运行中"的绿灯 —— 而办公室页写的是「等审批」。
            //   ⇒ 口径分裂。现在读**后端同一个判据**的 work_state。
            //   ⚠️ busy/idle 未推导(undefined)时不显示状态点 —— 不猜。
            e.work_state === 'running' ? <StatusDot state="running" size={7} /> : null
          }
          onClick={() => onOpenEmployee(e.employee_id)}
          testId={`rail-employee-${e.employee_id}`}
        />
      ))}

      <div className="rail-divider" aria-hidden="true" />

      <RailItem
        label="全部员工"
        icon={<AppstoreOutlined />}
        active={view === 'employees'}
        onClick={() => onNavigate('employees')}
        testId="rail-employees"
      />
    </>
  )
}
