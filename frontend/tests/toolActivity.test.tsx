/**
 * ============================================================
 * toolActivity.test.tsx — 工具活动行 (ToolActivityList) 行为测试
 * ============================================================
 *
 * 测的是**用户看得见的语义**, 不是实现细节:
 *   ① 一次工具调用 = 一行 (后端推两条 step, 界面上不能是两行);
 *   ② 耗时缺失 ⇒ 不显示 (不写 0ms, 也不写 "~0ms");
 *   ③ 失败只认后端写进 content 的 `[TOOL_ERROR]` 字面标记 —— 其余一律算完成;
 *   ④ detail 为空 ⇒ 显示"完成"而不是空白。
 *
 * ⭐ 为什么这四条必须各自有独立用例:
 *   它们都是"不猜"纪律的落点 —— 猜错时的症状是**界面说了一句假话**
 *   (把没等到结果说成失败、把没测到的耗时说成 0ms), 而界面照常渲染、不报错。
 *
 * ⚠️ 不测 className: 类名是样式细节, 改一次布局就会误报。
 */
import { describe, it, expect, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import ToolActivityList, {
  mergeToolActivity,
  formatToolElapsed,
  type ToolActivityStep,
} from '../src/components/ToolActivityList'

afterEach(() => cleanup())

/** 后端一次工具调用推的两条 step (见 kernel/graph.py)。 */
function call(name: string, detail: string): ToolActivityStep {
  return { step: 'tools', label: name, desc: '', data: { stage: 'tool_call', name, detail } }
}
function result(name: string, detail: string, ms?: number): ToolActivityStep {
  return {
    step: 'tools',
    label: name,
    desc: '',
    data: { stage: 'tool_result', name, detail, ...(ms === undefined ? {} : { ms }) },
  }
}

describe('mergeToolActivity — 一次调用一行', () => {
  it('tool_call + tool_result 合并成一行, 结果覆盖参数摘要', () => {
    const rows = mergeToolActivity([
      call('knowledge_search', '查询: 报销流程'),
      result('knowledge_search', '命中 3 篇', 820),
    ])
    expect(rows).toHaveLength(1)
    expect(rows[0]).toMatchObject({
      name: 'knowledge_search',
      detail: '命中 3 篇',
      ms: 820,
      status: 'done',
    })
  })

  it('同名的两次调用各占一行 (不被前一次的结果吞掉)', () => {
    const rows = mergeToolActivity([
      call('knowledge_search', '查询: A'),
      result('knowledge_search', '命中 1 篇', 100),
      call('knowledge_search', '查询: B'),
      result('knowledge_search', '命中 2 篇', 200),
    ])
    expect(rows).toHaveLength(2)
    expect(rows.map((r) => r.ms)).toEqual([100, 200])
  })

  it('后端没给耗时 ⇒ ms 为 null (不编造 0)', () => {
    const rows = mergeToolActivity([call('graph_query', 'q'), result('graph_query', 'ok')])
    expect(rows[0].ms).toBeNull()
  })

  it('失败只在 detail 以 [TOOL_ERROR] 开头时成立', () => {
    const failed = mergeToolActivity([
      call('document_read', 'doc-1'),
      result('document_read', '[TOOL_ERROR] 文档不存在'),
    ])
    expect(failed[0].status).toBe('failed')

    // 没有标记 ⇒ 如实判完成: 调用确实返回了 (未知工具那条 detail 是"未知工具")
    const ok = mergeToolActivity([
      call('mystery', 'x'),
      result('mystery', '未知工具'),
    ])
    expect(ok[0].status).toBe('done')
  })

  it('流式中没等到结果的那一行是"进行中"; 一轮结束后降为"已结束"(不猜成败)', () => {
    const steps = [call('ask_user', '追问: 需要哪个部门?')]
    expect(mergeToolActivity(steps, true)[0].status).toBe('running')
    expect(mergeToolActivity(steps, false)[0].status).toBe('done')
  })

  it('没配对上的 tool_result 独立成行 (事件乱序/丢一条时不并进别的行)', () => {
    const rows = mergeToolActivity([result('graph_query', 'ok', 12)])
    expect(rows).toHaveLength(1)
    expect(rows[0]).toMatchObject({ name: 'graph_query', status: 'done' })
  })
})

describe('formatToolElapsed — 耗时文案', () => {
  it('小于 1 秒用毫秒, 否则一位小数的秒', () => {
    expect(formatToolElapsed(0)).toBe('0ms')
    expect(formatToolElapsed(820)).toBe('820ms')
    expect(formatToolElapsed(1500)).toBe('1.5s')
  })
})

describe('ToolActivityList — 渲染', () => {
  it('每行都有工具名; 耗时缺失时**不渲染**耗时元素', () => {
    render(
      <ToolActivityList
        steps={[call('knowledge_search', 'q'), result('knowledge_search', '命中 3 篇', 820)]}
      />,
    )
    const rows = screen.getAllByTestId('tool-row')
    expect(rows).toHaveLength(1)
    expect(rows[0]).toHaveTextContent('knowledge_search')
    expect(rows[0]).toHaveTextContent('820ms')
    expect(rows[0].querySelector('.chat-tool-ms')).not.toBeNull()
  })

  it('耗时缺失 ⇒ 那一行没有耗时元素 (不显示 0ms)', () => {
    const { container } = render(
      <ToolActivityList steps={[call('graph_query', 'q'), result('graph_query', 'ok')]} />,
    )
    expect(container.querySelector('.chat-tool-ms')).toBeNull()
  })

  it('detail 为空 ⇒ 显示"完成"而不是空白', () => {
    render(<ToolActivityList steps={[call('document_read', ''), result('document_read', '')]} />)
    expect(screen.getByTestId('tool-row')).toHaveTextContent('完成')
  })

  it('失败行带 data-status=failed (状态由后端标记决定, 不靠颜色猜)', () => {
    render(
      <ToolActivityList
        steps={[call('document_read', 'doc-1'), result('document_read', '[TOOL_ERROR] 404')]}
      />,
    )
    expect(screen.getByTestId('tool-row')).toHaveAttribute('data-status', 'failed')
  })

  it('没有工具活动且不在流式 ⇒ 什么都不渲染 (不留空壳)', () => {
    const { container } = render(<ToolActivityList steps={[]} />)
    expect(container.firstChild).toBeNull()
  })

  it('没有工具活动但还在流式 ⇒ 单行"正在…"(不显示 0 行)', () => {
    render(
      <ToolActivityList steps={[]} isStreaming thinkingNow={{ step: 'agent', label: '检索', desc: '' }} />,
    )
    expect(screen.getByTestId('tool-now')).toHaveTextContent('正在 检索')
  })
})
