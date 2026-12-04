/**
 * ============================================================
 * globalTeardown.ts — E2E 全局清理
 * ============================================================
 *
 * ⚠️⚠️ 为什么必须**单独一个文件**(2026-10-19 实测踩到):
 *   之前 globalTeardown 与 globalSetup 写在**同一个文件**里, 于是那个文件同时
 *   拥有 default 导出(= setup)与 globalTeardown 命名导出。Playwright 在**清理
 *   阶段**加载这个文件时, 挑中的是它的 **default 导出** —— 也就是把 setup
 *   又跑了一遍。
 *   症状极具欺骗性:
 *     · 所有用例都通过了(23 passed / 7 skipped)
 *     · 紧接着报一条与任何用例都无关的错: "1 error was not a part of any test"
 *     · 而那条错来自 setup 里的前置检查(端口被占用) —— 因为 setup 第一遍
 *       起的那个后端还在, 第二遍自然撞上自己的端口
 *   看起来像"端口检查写得太严", 真因却是**清理阶段把 setup 又执行了一次**。
 *   拆成两个文件后, setup 文件只有 default 导出、teardown 文件只有一个导出,
 *   两者不再互相冒名顶替。
 *
 * ⚠️⚠️ teardown 文件必须导出**单个 default 函数**:
 *   Playwright 对 globalTeardown 文件的要求是"export a single function",
 *   写成命名导出 `export async function globalTeardown()` 会被拒:
 *     "e2e\globalTeardown.ts: file must export a single function."
 *   对照 globalSetup: 它是 **default** 导出。同一套规则, 两边都用 default。
 *
 * ⚠️ 清理要做的两件事:
 *   1. 调 globalSetup 挂在 globalThis 上的 teardown 钩子(它负责删临时目录)
 *   2. stopAll(): 结束隔离后端与假 LLM 子进程
 *      ⚠️ 这里用的是 process.kill(SIGTERM) —— 在 Windows 上, 卡在内核 I/O 里的
 *         进程**收不到**这个信号(实测), 端口会一直被占着。globalSetup 里已经有
 *         端口前置检查, 那种情况会**明确报错并给出 PID**, 而不是静默打到旧进程。
 */

import { existsSync, readFileSync } from 'node:fs'
import { stopAll, BACKEND_LOG_PATH } from './globalSetup'

/**
 * 把隔离后端日志的尾部打进测试输出。
 *
 * ⭐ 为什么需要它 (2026-10-20 加):
 *   失败现场里最有价值的一段话往往来自**后端自己** ——
 *   "faqs 集合检索失败（跳过）"、"向量召回失败，降级为纯 BM25"、
 *   "嵌入模型加载失败或超时"。这些都走 logger, 不走 print,
 *   而之前后端的 stdout/stderr 只进 globalSetup 的内存变量,
 *   **只在健康检查失败时打印** —— 于是"用例红了但后端明明有话说"时,
 *   那段话被整个丢掉了, 只能靠读源码 + 挖 trace 反推(实测十几分钟)。
 *
 *   判据: 只在日志里出现 ERROR/CRITICAL/Traceback 时才打,
 *   否则每次跑都刷一屏无意义的 WARNING 噪声, 真正出事时反而看不见。
 */
function printBackendLogTail(): void {
  try {
    if (!existsSync(BACKEND_LOG_PATH)) return
    const text = readFileSync(BACKEND_LOG_PATH, 'utf-8')
    if (!text.trim()) return
    const lines = text.split(/\r?\n/)
    const hit = lines.some((l) => /ERROR|CRITICAL|Traceback/i.test(l))
    if (!hit) return
    console.log('\n[pw-e2e] ===== 隔离后端日志尾部（失败相关） =====')
    console.log(lines.slice(-80).join('\n'))
    console.log('[pw-e2e] ===== 后端日志尾部结束 =====\n')
  } catch {
    // 读不到就算了, 不影响结论
  }
}

export default async function globalTeardown(): Promise<void> {
  const teardown = (globalThis as any).__PW_E2E_TEARDOWN__
  if (teardown) await teardown()
  // 兜底: 即使 globalSetup 中途抛错, 也要确保不留孤儿进程
  stopAll()
  printBackendLogTail()
}
