/**
 * ============================================================
 * 对话空态: 员工工作台不得沿用通用领域文案 (2026-10-03)
 * ============================================================
 *
 * 事故形态: 打开「财务专员」的对话框, 欢迎语写着
 * "VRstaff 企业知识助手 / 知识查询 · 业务流程 · 故障排查 · 工单服务",
 * 推荐词是「支付网关有哪些核心功能?」「订单支付流程是怎样的?」。
 * 与用户报的"问财务专员能干什么, 她答我是企业内部知识库助手"
 * 是**同一个病**: 通用人设盖住了岗位身份。
 *
 * 只测 resolveEmptyState(纯函数) —— 渲染整个 ChatWindow 需要 mock
 * XStream + 整条 antd 链, 成本高且脆, 而这里要守的是一条**判定**。
 */

import { describe, it, expect } from 'vitest'
import { resolveEmptyState } from '../src/components/chatEmptyState'
import type { EmployeeItem } from '../src/api/tasks'

const DOMAIN_WELCOME = {
  title: 'VRstaff 企业知识助手',
  description: '基于企业内部文档的智能问答 — 知识查询 · 业务流程 · 故障排查 · 工单服务',
}
const DOMAIN_SUGGESTIONS = [
  { key: 'q1', intent: 'business', label: '支付网关有哪些核心功能？' },
  { key: 'q2', intent: 'business', label: '订单支付流程是怎样的？' },
]

function employee(over: Partial<EmployeeItem> = {}): EmployeeItem {
  return {
    employee_id: 'finance',
    display_name: '财务专员',
    title: '财务专员',
    node: 'finance_employee',
    handoff_targets: ['hr_assistant', 'it_support'],
    description: '报销/发票/结算/预算口径',
    avatar: 'finance',
    capabilities: [{ name: '财务系统 (demo)', risk: 'EXTERNAL' }] as EmployeeItem['capabilities'],
    duties: [
      '解答报销审核标准: 哪些能报、额度多少、需要哪些票据',
      '发票合规校验: 抬头 / 税号 / 类别是否合规, 不合规怎么补',
      '办理离职结算: 工资 / 报销尾款 / 社保公积金的结算流程',
    ],
    ...over,
  }
}

describe('通用对话: 沿用领域文案, 行为一字未变', () => {
  it('没有员工时原样返回领域文案', () => {
    const s = resolveEmptyState(undefined, DOMAIN_WELCOME, DOMAIN_SUGGESTIONS)
    expect(s.fromEmployee).toBe(false)
    expect(s.welcome).toEqual(DOMAIN_WELCOME)
    expect(s.suggestions).toEqual(DOMAIN_SUGGESTIONS)
  })
})

describe('员工工作台: 只能说这位员工的话', () => {
  it('⭐ 欢迎语换成员工自己的名字与职责', () => {
    const s = resolveEmptyState(employee(), DOMAIN_WELCOME, DOMAIN_SUGGESTIONS)
    expect(s.fromEmployee).toBe(true)
    expect(s.welcome?.title).toBe('财务专员')
    expect(s.welcome?.description).toBe('报销/发票/结算/预算口径')
  })

  it('⭐ IT 域文案一个字都不许漏进员工空态', () => {
    // 这是本文件存在的理由。回归形态极其具体: 财务专员的对话框里
    // 冒出"支付网关", 用户会以为这位财务专员管支付网关。
    const s = resolveEmptyState(employee(), DOMAIN_WELCOME, DOMAIN_SUGGESTIONS)
    const blob = JSON.stringify(s)
    for (const leak of ['企业知识助手', '支付网关', '故障排查', '工单服务', '订单支付']) {
      expect(blob, `员工空态泄漏了领域文案: ${leak}`).not.toContain(leak)
    }
  })

  it('推荐词来自岗位职责', () => {
    const s = resolveEmptyState(employee(), DOMAIN_WELCOME, DOMAIN_SUGGESTIONS)
    expect(s.suggestions).toHaveLength(3)
    expect(s.suggestions[0].label).toContain('报销审核标准')
    expect(s.suggestions[0].key).toBe('duty-0')
  })

  it('⭐ 员工没有 duties 时**留空**, 不回落 IT 域推荐词', () => {
    // 宁可空着: 在员工对话框里摆别家领域的推荐词, 比什么都不摆更糟 ——
    // 它会让用户以为这位员工管那些事。
    const s = resolveEmptyState(employee({ duties: [] }), DOMAIN_WELCOME, DOMAIN_SUGGESTIONS)
    expect(s.suggestions).toEqual([])
    expect(JSON.stringify(s.suggestions)).not.toContain('支付网关')
  })

  it('duties 字段缺失(老后端)也不回落领域推荐词', () => {
    const s = resolveEmptyState(employee({ duties: undefined }), DOMAIN_WELCOME, DOMAIN_SUGGESTIONS)
    expect(s.suggestions).toEqual([])
    expect(s.fromEmployee).toBe(true)
  })

  it('description 为空时回落 title, 再空才给占位', () => {
    const a = resolveEmptyState(employee({ description: '' }), DOMAIN_WELCOME, DOMAIN_SUGGESTIONS)
    expect(a.welcome?.description).toBe('财务专员')
    const b = resolveEmptyState(
      employee({ description: '', title: '' }),
      DOMAIN_WELCOME,
      DOMAIN_SUGGESTIONS,
    )
    expect(b.welcome?.description).toBeTruthy()
    expect(b.welcome?.description).not.toContain('知识查询')
  })

  it('⭐ 五个员工的空态互不相同', () => {
    const ids = ['it_support', 'hr_assistant', 'finance', 'sales', 'ops']
    const rendered = ids.map((id) =>
      JSON.stringify(
        resolveEmptyState(
          employee({ employee_id: id, display_name: id, description: `${id} 的职责` }),
          DOMAIN_WELCOME,
          DOMAIN_SUGGESTIONS,
        ),
      ),
    )
    expect(new Set(rendered).size).toBe(ids.length)
  })
})
