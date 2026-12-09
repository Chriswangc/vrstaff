/**
 * x-first.test.ts — 「X 组件优先」防回退守卫 (SPEC antd-x-restyle-spec D0 / Phase 6-3)
 *
 * ⭐ 为什么它是刚需: 历史上 Bubble.List / ThoughtChain / Conversations 三件套
 *   曾在 9 月迁移"完成", 随后又被**无声回退**为自绘 (见 restyle SPEC §3.6) ——
 *   没有任何测试知道它们曾经存在, 回退发生时整条链路无人报警。
 *
 * 这条守卫把 D0 的自建白名单变成可执行断言: AI 会话界面的三个构成单元
 *   必须分别 import X 组件外壳。再次回退必须**显式改这条测试** ——
 *   让"我不想管了"从一次安静的 git checkout 变成一次有记录的设计决策。
 *
 * ⚠️ 断言的是 **import 事实**与**使用痕迹**, 不是渲染细节 (渲染细节归各组件
 *   自己的行为测试)。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const SRC = join(__dirname, '..', 'src')

function read(path: string): string {
  return readFileSync(join(SRC, path), 'utf-8')
}

describe('X-First: AI 会话界面构成单元必须使用 @ant-design/x 组件', () => {
  it('ChatWindow 消息列表用 Bubble.List 外壳 (不回退为自绘消息行)', () => {
    const src = read('components/ChatWindow.tsx')
    expect(src, 'ChatWindow 必须 import Bubble').toMatch(/import\s*{[^}]*\bBubble\b[^}]*}\s*from\s*'@ant-design\/x'/)
    expect(src, '必须实际渲染 <Bubble.List').toMatch(/<Bubble\.List/)
    // 自绘消息行曾经的关键痕迹: messages.map + 手写头像行布局。
    // Bubble.List 回迁后消息行外壳不该再出现 (编辑卡片等内容级 JSX 不受限)。
    expect(src, '不得出现自绘消息行 (messages.map(renderMessageRow) 是回退痕迹)').not.toMatch(
      /messages\.map\(\s*\(?msg.*\)?\s*=>\s*renderMessageRow/,
    )
  })

  it('Sidebar 会话列表用 Conversations 组件 (不回退为自绘列表行)', () => {
    const src = read('components/Sidebar.tsx')
    expect(src, 'Sidebar 必须 import Conversations').toMatch(
      /import\s*{[^}]*\bConversations\b[^}]*}\s*from\s*'@ant-design\/x'/,
    )
    expect(src, '必须实际渲染 <Conversations').toMatch(/<Conversations/)
    // menu 回调的 key null 守卫是旧 SPEC §1.4 记录过的真实 bug 修复, 一并钉住
    expect(src, 'menu 回调必须对会话 key 做空值守卫 (防 DELETE /api/conversations/null 复发)').toMatch(
      /String\(\s*\w+\.key\s*\?\? ''\s*\)/,
    )
  })

  /**
   * ⭐ 2026-12-09 视觉重构 (批次 1a) —— 这条**方向反转**了, 是有记录的设计决策。
   *
   *   原来钉的是「static 模式用 ThoughtChain 外壳」。改掉的两个理由:
   *   ① ThoughtChain 画的是"思考步骤链"(圆点轨道 + 卡片步骤), 而后端 step 事件
   *      只推 `{stage, name, detail, ms}` ⇒ 一次工具调用推两条事件, 轨道上就是
   *      两个点 —— 它表达的是"事件条数", 不是"做了几件事";
   *   ② 旧面板里读 `data.intent` / `data.kind` / `data.probabilities` 的分支
   *      是永不渲染的死 UI, 而 ThoughtChain 正是为那些分支准备的外壳。
   *
   *   ⇒ 现在 static 模式委托给 ToolActivityList (一次工具调用一行), 并且
   *     **不许再 import ThoughtChain** —— 防止它被悄悄请回来。
   *   ⚠️ 5 个教学演示模式仍在同一个文件里 (LEARN.md / CHANGELOG / CODEOWNERS
   *     引用), 它们不走 static 分支, 与本条无关。
   */
  it('ThinkingProcess static 模式委托 ToolActivityList (不回退为 ThoughtChain 步骤链)', () => {
    const src = read('components/ThinkingProcess.tsx')
    expect(src, 'static 模式必须委托 ToolActivityList').toMatch(/<ToolActivityList/)
    expect(src, '不许再 import ThoughtChain (它是为已删的死分支准备的外壳)').not.toMatch(
      /import\s*{[^}]*\bThoughtChain\b[^}]*}\s*from\s*'@ant-design\/x'/,
    )
  })
})
