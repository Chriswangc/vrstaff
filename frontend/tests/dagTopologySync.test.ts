/**
 * dagTopologySync.test.ts — 前端 DAG 投影与真图 dump 逐条同步
 *
 * 守的性质 (2026-10-27 走查实测缺陷):
 *   dagTopology.ts 是 2026-10-24 的 dump 投影, 2026-10-26 新增第 7 岗
 *   front_desk_employee 后**没人重导** —— 编排画布少一个员工节点, 页面
 *   头部还写着"20 节点", 没有任何测试变红 (dagCanvas 的员工清单也是
 *   硬编码 6 岗, 守卫跟着快照一起过期)。
 *
 *   本文件把同步变成机械比对: dagTopology.ts 的节点/边集合必须与
 *   deliverables 的 .mmd dump **逐条一致**。再出现"加了员工忘了重导",
 *   这里有两条路变红: ① mmd 与 ts 不一致; ② dump 文件本身过期
 *   (backend 侧另有 mtime 检查, 见下)。重导方式:
 *     cd backend && python scripts/dev/dump_supervisor_topology.py
 *   然后把新 mmd 的节点/边投影进 dagTopology.ts。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import { DAG_NODES, DAG_EDGES } from '../src/components/pages/dagTopology'

const MMD_PATH = resolve(
  __dirname,
  '../../deliverables/engineering-assurance/langgraph-supervisor-topology-2026-10-24.mmd',
)

interface MmdEdge {
  from: string
  to: string
  main: boolean
}

function parseMmd(): { nodes: Set<string>; edges: MmdEdge[] } {
  const text = readFileSync(MMD_PATH, 'utf-8')
  const nodes = new Set<string>()
  const edges: MmdEdge[] = []
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim().replace(/;$/, '').trim()
    // 节点声明: id(id) / __start__([...]):::first
    const nodeDecl = line.match(/^(\w+)(?:\(|\(\[)/)
    if (nodeDecl) {
      nodes.add(nodeDecl[1])
      continue
    }
    // 边: A --> B | A -.-> B | A -. &nbsp;x&nbsp; .-> B (带标签的条件边,
    //   mermaid 在 "-." 与 ".->" 之间插标签, 且两侧都可能有空格)
    const edge = line.match(/^(\w+)\s+(-\.->|-->|-\.\s*&nbsp;\w+&nbsp;\s*\.->)\s+(\w+)$/)
    if (edge) {
      edges.push({ from: edge[1], to: edge[3], main: edge[2] === '-->' })
    }
  }
  return { nodes, edges }
}

const edgeKey = (e: { from: string; to: string; main?: boolean }) => `${e.from}->${e.to}:${!!e.main}`

describe('dagTopology.ts ↔ 真图 dump 同步', () => {
  const { nodes: mmdNodes, edges: mmdEdges } = parseMmd()

  it('dump 文件里真的解析出了节点与边 (解析器失明=守卫假绿)', () => {
    expect(mmdNodes.size).toBeGreaterThanOrEqual(22)
    expect(mmdEdges.length).toBeGreaterThanOrEqual(62)
  })

  it('节点集合与 mmd 完全一致 (多一个少一个都是投影漂移)', () => {
    const tsNodes = new Set(DAG_NODES.map((n) => n.id))
    expect([...tsNodes].sort()).toEqual([...mmdNodes].sort())
  })

  it('边集合 (含 main 标记) 与 mmd 完全一致', () => {
    const tsKeys = new Set(DAG_EDGES.map(edgeKey))
    const mmdKeys = new Set(mmdEdges.map(edgeKey))
    const missing = [...mmdKeys].filter((k) => !tsKeys.has(k))
    const extra = [...tsKeys].filter((k) => !mmdKeys.has(k))
    expect(missing, `前端缺边 (dump 有、投影没有): ${missing.join(', ')}`).toEqual([])
    expect(extra, `前端多边 (投影有、dump 没有): ${extra.join(', ')}`).toEqual([])
  })

  it('员工节点数与 mmd 里的员工节点一致 (加岗位必经此处)', () => {
    const mmdEmployees = [...mmdNodes].filter((id) => id.endsWith('_employee')).sort()
    const tsEmployees = DAG_NODES.filter((n) => n.type === 'employee').map((n) => n.id).sort()
    expect(tsEmployees).toEqual(mmdEmployees)
  })
})
