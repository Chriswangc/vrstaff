/**
 * XMarkdown.test.tsx — TDD tests for XMarkdown component
 *
 * Phase 1 verification: XMarkdown replaces react-markdown.
 * XMarkdown 是异步组件 (render 返回 Promise<JSX.Element>),
 * 必须用 await render() 或 React 18+ Suspense 包裹.
 */
import { describe, it, expect } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { XMarkdown } from '@ant-design/x-markdown'

describe('XMarkdown', () => {
  it('renders plain text', async () => {
    const html = await render(<XMarkdown>Hello world</XMarkdown>)
    expect(await html.findByText('Hello world')).toBeInTheDocument()
  })

  it('renders headings (h1, h2, h3)', async () => {
    const html = await render(
      <XMarkdown>{`# H1\n## H2\n### H3`}</XMarkdown>
    )
    expect(html.container.querySelector('h1')?.textContent).toBe('H1')
    expect(html.container.querySelector('h2')?.textContent).toBe('H2')
    expect(html.container.querySelector('h3')?.textContent).toBe('H3')
  })

  it('renders bold and italic inline formatting', async () => {
    const html = await render(
      <XMarkdown>{`**bold** and *italic*`}</XMarkdown>
    )
    expect(html.container.querySelector('strong')?.textContent).toBe('bold')
    expect(html.container.querySelector('em')?.textContent).toBe('italic')
  })

  it('renders code blocks with language', async () => {
    const html = await render(
      <XMarkdown>{'```python\nprint("hello")\n```'}</XMarkdown>
    )
    const code = html.container.querySelector('pre code')
    expect(code?.textContent).toContain('print("hello")')
  })

  it('renders GFM tables', async () => {
    const html = await render(
      <XMarkdown>{'| col1 | col2 |\n|------|------|\n| a | b |'}</XMarkdown>
    )
    expect(html.container.querySelector('table')).toBeTruthy()
    expect(html.container.querySelectorAll('th').length).toBe(2)
    expect(html.container.querySelectorAll('td').length).toBe(2)
  })

  it('renders lists (ul/ol)', async () => {
    const html = await render(
      <XMarkdown>{'- item 1\n- item 2\n\n1. first\n2. second'}</XMarkdown>
    )
    expect(html.container.querySelectorAll('ul li').length).toBe(2)
    expect(html.container.querySelectorAll('ol li').length).toBe(2)
  })

  it('renders blockquotes', async () => {
    const html = await render(
      <XMarkdown>{'> quoted text'}</XMarkdown>
    )
    // blockquote 内容含首尾空白 (\n), 用 trim 匹配
    expect(html.container.querySelector('blockquote')?.textContent?.trim()).toBe('quoted text')
  })

  it('renders links with href', async () => {
    const html = await render(
      <XMarkdown>{'[click](https://example.com)'}</XMarkdown>
    )
    const link = html.container.querySelector('a')
    expect(link?.getAttribute('href')).toBe('https://example.com')
    expect(link?.textContent).toBe('click')
  })

  it('handles partial streaming input without breaking on incomplete code blocks', async () => {
    // 模拟流式: 半截代码块不应抛错
    const partial1 = '```python\nimport os'
    const partial2 = '```python\nimport os\nprint("hi")\n```'

    // 第一阶段: 不完整代码块应能渲染（可能降级为纯文本）
    const html1 = await render(<XMarkdown>{partial1}</XMarkdown>)
    expect(html1.container).toBeTruthy() // 不抛错

    // 第二阶段: 完整代码块正常渲染
    const html2 = await render(<XMarkdown>{partial2}</XMarkdown>)
    expect(html2.container.querySelector('pre code')?.textContent).toContain('print')
  })
})
