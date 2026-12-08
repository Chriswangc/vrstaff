/**
 * ============================================================
 * autonomyContractParity.test.ts — 前端 TS 类型 与 后端「自主运行」契约**同源**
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
 *   ⇒ 本守卫把两个文件**机械地**比一次。
 *
 * ⚠️⭐ **2026-12-07 切片 3（规约决策 39）：这条守卫换了对象**
 *   「事件入口只留一条：webhook 验签 + 事件去重 → 建任务；LLM 二筛与投机执行删除」
 *   ⇒ Trigger 收件箱与二筛**整族退场** ⇒ `app/tasks/trigger_inbox.py` 已删除
 *   ⇒ 「后端漏斗桶 ⊆ 前端 TriggerFunnel」这条**判据本身**不再成立
 *   （后端已**不产出**任何桶）。
 *
 *   ⇒ 新的同源判据（**退役口径**）:
 *     ① 后端 `_trigger_funnel()` 必须说「已退役」：retired=True + 空漏斗 + 理由
 *        —— 理由是**空漏斗**与「一条都没进」的分界（前端要照着显示）。
 *     ② 前端类型必须**声明** `retired` / `reason`（不然前端读不到退役态）。
 *     ③ 前端面板必须**渲染**退役提示（不许把退役画成一堆 0）。
 *
 *   ⚠️ 为什么还要留着这条守卫（而不是删掉）：
 *     「退役」是一句**跨语言**的口径 —— 后端说退役、前端画成「漏斗全零」，
 *     就是在替系统说假话。而跨语言的口径漂移**没有任何单侧测试能发现**。
 *
 * ⚠️ 为什么用"读源码 + 正则"而不是"打真实后端":
 *   前端用例不连后端（CI 里没有库）⇒ 只能静态比。
 *   代价: 后端把返回写成变量/推导表达式时这里会漏判 ⇒ 那时本守卫会报
 *   "取不到" ⇒ 人工确认一次即可, 不会假绿（宁可红, 不可漏）。
 */

import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const FRONTEND_TS = join(__dirname, '..', 'src', 'api', 'autonomy.ts')
const FRONTEND_PANEL = join(__dirname, '..', 'src', 'components', 'AutonomyPanel.tsx')
const BACKEND_PY = join(__dirname, '..', '..', 'backend', 'app', 'api', 'autonomy.py')

/** 后端 `_trigger_funnel()` 那一段源码。 */
function backendTriggerFunnelSource(): string {
  const py = readFileSync(BACKEND_PY, 'utf-8')
  const start = py.indexOf('def _trigger_funnel(')
  expect(start, '后端 autonomy.py 里没有 _trigger_funnel').toBeGreaterThan(-1)
  const next = py.indexOf('\ndef ', start + 1)
  return py.slice(start, next > 0 ? next : py.length)
}

describe('Trigger 段的「退役」口径 前后端同源', () => {
  it('后端: retired=True + 空漏斗 + 理由（空漏斗 ≠ 一条都没进）', () => {
    const src = backendTriggerFunnelSource()
    expect(src, '后端 _trigger_funnel 没有说 retired').toMatch(/["']retired["']\s*:\s*True/)
    expect(src, '后端 _trigger_funnel 的漏斗必须为空').toMatch(/["']funnel["']\s*:\s*\{\s*\}/)
    expect(src, '退役必须给出理由（前端要照着显示）').toMatch(/["']reason["']\s*:\s*"/)
  })

  it('前端: 类型必须声明 retired / reason（不然读不到退役态）', () => {
    const src = readFileSync(FRONTEND_TS, 'utf-8')
    expect(src).toMatch(/retired\?:\s*boolean/)
    expect(src).toMatch(/reason\?:\s*string/)
  })

  it('前端: 面板必须渲染退役提示（不许把退役画成漏斗全零）', () => {
    const src = readFileSync(FRONTEND_PANEL, 'utf-8')
    expect(src, '面板没有退役分支').toMatch(/triggerRetired/)
    expect(src, '面板没有退役提示的 testid').toMatch(/autonomy-trigger-retired/)
  })
})
