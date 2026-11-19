/**
 * preview/fixture.ts — 预览用的观测端点夹具（B3 口径）
 *
 * ⚠️ 与 tests/autonomyPanel.test.tsx 的夹具**同源同数**: 预览看到的
 *    就是用例断言的那组数 ⇒ 截图与断言不会各说各话。
 */

import type { AutonomySnapshot } from '../src/api/autonomy'

export const SNAPSHOT_FIXTURE: AutonomySnapshot = {
  watchdog: {
    degraded: false,
    events: [
      {
        task_id: 'task_abc',
        from_status: 'EXECUTING',
        to_status: 'FAILED',
        reason: '执行停滞超 900s, 判失败并新建重试子任务',
        created_at: '2026-11-02T03:04:05+00:00',
        title: '修打印机',
        source: 'manual',
      },
    ],
  },
  trigger: {
    degraded: false,
    funnel: {
      received: 128,
      prefilter_passed: 74,
      prefilter_rejected: 54,
      llm_accepted: 31,
      llm_pending: 12,
      llm_rejected: 29,
      task_created: 27,
      task_create_failed: 4,
      skipped_other: 2,
      skipped: 85,
    },
  },
  speculative: {
    degraded: false,
    tasks: [
      {
        task_id: 'task_spec1',
        title: '[投机] 打印服务器连不上, 试着把驱动回滚到上一个稳定版本',
        status: 'PENDING',
        employee_id: 'it_support',
        conversation_id: 'c1',
        created_at: '2026-11-02T03:00:00+00:00',
        is_active: true,
      },
    ],
    counters: {
      created_total: 1,
      judge_hit: 1,
      judge_miss: 1,
      judge_hit_rate: 0.5,
    },
    delivery: {
      implemented: false,
      referenced_count: null,
      note: '投机结果的交付链尚未实现 ⇒ 引用数未知(不是 0)',
    },
    read_policy: {
      employee_ids: ['it_support'],
      usable: false,
      allowed_tools: [],
      blocked_reason:
        '员工 it_support 名下没有 READ 档 MCP server(现有: workspace_server(WRITE)、shell_server(DESTRUCTIVE)) ⇒ 投机只读预跑拿到的每个工具都会被投机 READ 闸 DENY, 跑不出结果',
      risk_counts: {
        it_support: { READ: 0, WRITE: 1, EXTERNAL: 0, DESTRUCTIVE: 1 },
      },
      servers: [
        { employee_id: 'it_support', id: 'workspace_server', risk: 'WRITE' },
        { employee_id: 'it_support', id: 'shell_server', risk: 'DESTRUCTIVE' },
      ],
      degraded: false,
    },
  },
  switches: {
    degraded: false,
    values: {
      'super_agent.watchdog': true,
      'super_agent.trigger': true,
      'super_agent.speculative': true,
      'super_agent.context_budget': false,
    },
  },
  patrol: {
    scheduler_enabled: false,
    loop_alive: false,
    running: false,
    last_patrol_at: null,
    last_patrol_produced: null,
    last_patrol_detail: {},
    switches_on: ['super_agent.speculative'],
    blockers: [
      '巡检未运行: super-agent 机制的共同前置是「巡检在跑」（TASK_SCHEDULER_ENABLED 未开或调度协程未运行）⇒ 已开启的机制不会生效',
    ],
    degraded: false,
  },
}
