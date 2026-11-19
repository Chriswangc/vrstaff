/**
 * ============================================================
 * autonomyContractParity.test.ts — 前端 TS 类型 与 后端漏斗桶**同源**
 * ============================================================
 *
 * 守的是什么（2026-11-19 后端批次 B3 踩出来的坑）:
 *
 *   后端 B3 给 `funnel_counts()` 加了两个桶（`task_create_failed` / `skipped_other`）,
 *   并**修正**了两个既有桶的取值口径。
 *   ⚠️ 前端 `src/api/autonomy.ts` 的 `TriggerFunnel` 接口是**手写**的 ——
 *     后端加桶 / 改口径, 前端**不会**变红 ⇒ 前端会拿着旧的桶名去画图,
 *     而面板是"说真话"的最后一道防线 ⇒ 口径漂移 = 面板开始说假话。
 *
 *   ⇒ 本守卫把两个文件**机械地**比一次:
 *     后端 `funnel_counts()` 返回的每一个键, 前端接口都必须声明。
 *
 * ⚠️ 方向是 **后端 ⊆ 前端**, ��是反过来:
 *   前端可以**多**声明（还没合并的后端版本 ⇒ 那些桶是"未知" ⇒ 显示「—」）,
 *   但**不能少**声明（少 = 前端看不见后端给的桶 = 面板漏项）。
 *
 * ⚠️ 为什么用"读源码 + 正则"而不是"打真实后端":
 *   前端用例不连后端（CI 里没有库）⇒ 只能静态比。
 *   代价: 后端把返回写成变量/推导表达式时这里会漏判 ⇒ 那时本守卫会报
 *   "取不到桶" ⇒ 人工确认一次即可, 不会假绿（宁可红, 不可漏）。
 */

import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const FRONTEND_TS = join(__dirname, '..', 'src', 'api', 'autonomy.ts')
const BACKEND_PY = join(__dirname, '..', '..', 'backend', 'app', 'tasks', 'trigger_inbox.py')

/** 前端 `TriggerFunnel` 接口里声明的键。 */
function frontendFunnelKeys(): string[] {
  const src = readFileSync(FRONTEND_TS, 'utf-8')
  const start = src.indexOf('export interface TriggerFunnel')
  expect(start, '前端 api/autonomy.ts 里没有 TriggerFunnel 接口').toBeGreaterThan(-1)
  const body = src.slice(start, src.indexOf('\n}', start))
  const keys: string[] = []
  const re = /^\s*([A-Za-z_][A-Za-z0-9_]*)\??:/gm
  let m: RegExpExecArray | null
  while ((m = re.exec(body)) !== null) {
    // 跳过注释行（`/** ... */` 里的冒号不是声明）
    const line = body.slice(0, m.index).split('\n').pop() ?? ''
    if (line.trim().startsWith('*') || line.trim().startsWith('//')) continue
    keys.push(m[1])
  }
  return keys
}

/** 后端 `funnel_counts()` 返回字典里的键。 */
function backendFunnelKeys(): string[] {
  const py = readFileSync(BACKEND_PY, 'utf-8')
  const fnStart = py.indexOf('def funnel_counts(')
  expect(fnStart, '后端 trigger_inbox.py 里没有 funnel_counts').toBeGreaterThan(-1)
  const retIdx = py.indexOf('return {', fnStart)
  expect(retIdx, 'funnel_counts 里没找到 return {').toBeGreaterThan(-1)
  // ⚠️ 必须**只取这一个字典**: 用花括号配对截断 ⇒ 不能往后读到文件末尾
  //    (文件尾部的 __main__ 自检块里有 '{"accept": true, "reason": "r"}' 这类 JSON,
  //     正则扫全文会把它当成"桶" ⇒ 假红)。
  let depth = 0
  let end = -1
  for (let i = retIdx + 'return '.length; i < py.length; i += 1) {
    const ch = py[i]
    if (ch === '{') depth += 1
    else if (ch === '}') {
      depth -= 1
      if (depth === 0) {
        end = i
        break
      }
    }
  }
  expect(end, '没找到 return 字典的收尾花括号').toBeGreaterThan(-1)
  const ret = py.slice(retIdx, end)
  const keys: string[] = []
  const re = /"([a-z_]+)":/g
  let m: RegExpExecArray | null
  while ((m = re.exec(ret)) !== null) keys.push(m[1])
  return keys
}

describe('前端漏斗类型 与 后端漏斗桶 同源', () => {
  it('后端 funnel_counts 的每个桶, 前端 TriggerFunnel 都声明了', () => {
    const backend = backendFunnelKeys()
    const frontend = frontendFunnelKeys()
    expect(backend.length, '没解析出后端桶名 —— 解析逻辑坏了(守卫会假绿)').toBeGreaterThan(0)
    expect(frontend.length, '没解析出前端键名 —— 解析逻辑坏了(守卫会假绿)').toBeGreaterThan(0)
    const missing = backend.filter((k) => !frontend.includes(k))
    expect(
      missing,
      `后端 funnel_counts 返回了前端没声明的桶: ${missing.join(', ')}\n`
        + '  ⇒ 面板会漏掉这些桶（前端看不见 = 说不了真话）',
    ).toEqual([])
  })

  it('B3 的两个新桶前端已声明（B3 合并前显示「—」, 合并后显示真值）', () => {
    const frontend = frontendFunnelKeys()
    expect(frontend).toContain('task_create_failed')
    expect(frontend).toContain('skipped_other')
  })

  it('⚠️ 两个新桶必须是**可选**的（B3 未合并时缺失 = 未知, 不是 0）', () => {
    const src = readFileSync(FRONTEND_TS, 'utf-8')
    expect(src).toMatch(/task_create_failed\?:/)
    expect(src).toMatch(/skipped_other\?:/)
  })
})
