/**
 * codeBlock.test.tsx — 代码块复制按钮 (SPEC antd-x-restyle-spec Phase 3-3)
 *
 * 验证 XMarkdown 自定义 pre 渲染 (components={{ pre: CodeBlock }}):
 *   1. 代码块被 CodeBlock 容器接管 (pre 外包一层 .md-code-block)
 *   2. 复制按钮常驻 DOM (CSS 控制悬停显隐), 点击复制代码文本
 *
 * 浏览器里无法用真实 LLM 稳定产出代码块 (岗位纪律不让写代码),
 * 组件级行为在这里验证 —— 这是复制按钮唯一可执行的回归面。
 */
import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { XMarkdown } from '@ant-design/x-markdown'
import CodeBlock from '../src/components/CodeBlock'

const PY_CODE = '```python\nprint("hello")\n```'

async function renderMarkdown(md: string) {
  return render(<XMarkdown components={{ pre: CodeBlock }}>{md}</XMarkdown>)
}

describe('CodeBlock (markdown 代码块复制)', () => {
  it('pre 被包进 .md-code-block 容器, 复制按钮常驻 DOM', async () => {
    const html = await renderMarkdown(PY_CODE)
    const block = html.container.querySelector('.md-code-block')
    expect(block).not.toBeNull()
    // CodeBlock 自己渲染 <pre>, 内部 code 文本原样保留
    expect(block!.querySelector('pre code')?.textContent).toContain('print("hello")')
    const btn = block!.querySelector('.md-code-copy')
    expect(btn).not.toBeNull()
    expect(btn!.getAttribute('aria-label')).toBe('复制代码')
  })

  it('没有代码块时不渲染容器 (普通段落不受影响)', async () => {
    const html = await renderMarkdown('just a paragraph')
    expect(html.container.querySelector('.md-code-block')).toBeNull()
    expect(html.container.querySelector('.md-code-copy')).toBeNull()
  })

  it('点击复制按钮 → 剪贴板收到代码文本', async () => {
    // jsdom 没有剪贴板: stub writeText 捕获调用
    let written = ''
    Object.assign(navigator, {
      clipboard: { writeText: async (t: string) => { written = t } },
    })
    const html = await renderMarkdown(PY_CODE)
    const btn = html.container.querySelector('.md-code-copy') as HTMLButtonElement
    btn.click()
    // writeText 是异步的, 让微队列跑完
    await new Promise((r) => setTimeout(r, 0))
    expect(written.trim()).toBe('print("hello")')
  })
})
