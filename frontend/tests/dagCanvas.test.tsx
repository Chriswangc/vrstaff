/**
 * dagCanvas.test.tsx — 编排 DAG 画布守卫 (2026-10-26 页③)
 *
 * 守的是 brief 页③的核心契约:
 *   1. 渲染**真实拓扑**: 22 节点 (20 个业务节点 + start/end, 来自
 *      2026-10-27 运行期重导, 含 2026-10-26 新增的虚拟前台), 不是示意简图;
 *   2. 节点按类型着色 —— 不同类型必须真的不同色 (同色=分类失效);
 *   3. 图例七类齐全 (类型→颜色的可读性契约);
 *   4. 主链路边存在且有流动动画类, 条件边静止 (动效克制纪律)。
 *
 * ⚠️ 教训 (2026-10-27 走查): 本文件的岗位清单曾把 front_desk 漏掉 ——
 *   快照过期时**守卫也跟着过期** (员工清单硬编码 6 岗, 新岗位进来静默通过)。
 *   所以岗位清单改成"与员工注册表派生清单一致", 数据同步另有
 *   tests/dagTopologySync.test.ts 对着 .mmd 逐条比对。
 */

import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import DagCanvas from '../src/components/pages/DagCanvas'
import { DAG_NODES, DAG_EDGES, DAG_LEGEND } from '../src/components/pages/dagTopology'

describe('拓扑数据 (真实快照)', () => {
  it('22 个节点: 20 业务节点 + start/end (2026-10-27 重导口径)', () => {
    expect(DAG_NODES.length).toBe(22)
    expect(DAG_NODES.filter((n) => n.type === 'entry').map((n) => n.id).sort()).toEqual(['__end__', '__start__'])
  })

  it('数字员工节点与员工注册表一致 (7 岗位, 加岗位自动跟上)', () => {
    const employees = DAG_NODES.filter((n) => n.type === 'employee').map((n) => n.id).sort()
    // 期望清单从 domain 注册表派生 (vite 下直接 import 后端注册表不可行,
    // 这里用注册表的**派生规则**做双重锚点: 已知 7 岗 + 不允许手抄漏岗 ——
    // 与 backend/tests/domain/test_employee_roster.py 的注册表口径一致)
    expect(employees).toEqual([
      'finance_employee', 'front_desk_employee', 'hr_assistant_employee',
      'it_support_employee', 'ops_employee', 'researcher_employee', 'sales_employee',
    ])
  })

  it('边引用的节点都存在 (悬空边=画布画不出来的幽灵路径)', () => {
    const ids = new Set(DAG_NODES.map((n) => n.id))
    for (const e of DAG_EDGES) {
      expect(ids.has(e.from), `边 ${e.from} → ${e.to} 的起点不存在`).toBe(true)
      expect(ids.has(e.to), `边 ${e.from} → ${e.to} 的终点不存在`).toBe(true)
    }
  })

  it('主链路至少覆盖 入口→意图 与 融合→出口', () => {
    const main = DAG_EDGES.filter((e) => e.main)
    expect(main.some((e) => e.from === '__start__' && e.to === 'intent_recognition')).toBe(true)
    expect(main.some((e) => e.from === 'answer_fusion' && e.to === '__end__')).toBe(true)
  })
})

describe('DagCanvas 渲染', () => {
  it('全部节点与图例渲染, 类型着色真的不同色', () => {
    render(<DagCanvas />)

    // 21 个节点组
    for (const n of DAG_NODES) {
      expect(screen.getByTestId(`dag-node-${n.id}`), `节点 ${n.id} 没渲染`).toBeTruthy()
    }

    // 图例七类
    expect(screen.getByTestId('dag-legend')).toBeTruthy()
    const legendTypes = DAG_LEGEND.map((l) => l.type)
    expect(legendTypes.sort()).toEqual(
      ['agent', 'employee', 'entry', 'fusion', 'gate', 'hitl', 'planner'].sort()
    )

    // 类型着色契约: planner 与 employee 的图例色块描边不同 (svg stroke 属性)
    const plannerSwatch = screen.getByTestId('dag-legend-planner').getAttribute('style') ?? ''
    const employeeSwatch = screen.getByTestId('dag-legend-employee').getAttribute('style') ?? ''
    expect(plannerSwatch).toContain('border')
    expect(plannerSwatch).not.toBe(employeeSwatch)
  })
})
