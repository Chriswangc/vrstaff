/**
 * ============================================================
 * uxv5DesignItems.test.ts — 2026-11-20 批次 UX-v5 的**设计条目**守卫
 * ============================================================
 *
 * 守的两条 (设计 §5):
 *   P1-2  办公室 9 个工位**一屏可见** (scrollHeight ≤ clientHeight);
 *   P1-15 员工工作台对话页签空态 与 知识库对话页空态 **形态一致**。
 *
 * ⭐ 为什么这两条**只能守结构**, 守不了结果:
 *   jsdom 没有布局引擎 ⇒ 算不出 scrollHeight/clientHeight, 也算不出
 *   容器查询命中与否 ⇒ 像素级结论必须**在真浏览器里**量
 *   (frontend/e2e/uxv5Layout.spec.ts, 本批**未跑**, 待技术总监统一跑)。
 *   ⇒ 本文件守的是"**能做到那件事的结构在不在**":
 *     缩放旋钮在不在、声明在不在、DOM 有没有被改、两个容器是不是同一个组件。
 *
 * ⭐ R-15 是硬约束: 办公室的缩放必须用 **CSS transform + CSS 变量**,
 *   且**不动 OfficeScene 的 DOM 结构** ⇒ 这三条各有断言。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const SRC = join(__dirname, '..', 'src')
const read = (...p: string[]) => readFileSync(join(SRC, ...p), 'utf8')

const OFFICE_CSS = read('styles', 'office.css')
const CHAT_CSS = read('styles', 'views', 'chat.css')
const VIRTUAL_OFFICE = read('components', 'VirtualOffice.tsx')
// ⭐ 2026-11-21: 缩放的**数学**搬进了纯函数模块 (components/officeFit.ts) ——
//   jsdom 没有布局引擎, 那段数学留在组件里就等于没人守 ⇒ 搬出来才能被单测钉住。
//   ⇒ 下面「只缩不放」那条判据跟着搬 (判据本身一个字没改)。
const OFFICE_FIT = read('components', 'officeFit.ts')
const OFFICE_SCENE = read('components', 'OfficeScene.tsx')
const EMPLOYEE_WORKSPACE = read('components', 'EmployeeWorkspace.tsx')
const CHAT_RETRIEVAL_PAGE = read('components', 'pages', 'ChatRetrievalPage.tsx')
const CHAT_WINDOW = read('components', 'ChatWindow.tsx')

describe('⭐⭐ 设计 P1-2: 办公室 9 个工位一屏可见', () => {
  it('⭐⭐⭐ 场景按 CSS 变量缩放 (transform + 变量), 不是改 DOM', () => {
    // ① 房间整体缩放: transform + 一个变量
    expect(OFFICE_CSS).toMatch(/\.office-room\s*\{[^}]*transform:\s*scale\(var\(--office-fit-scale,\s*1\)\)/)
    // ② 缩放后仍水平居中 (否则缩到左边去了)
    expect(OFFICE_CSS).toMatch(/\.office-room\s*\{[^}]*transform-origin:\s*top center/)
    // ③ 占位高度同步收掉 —— transform 不改布局高度, 不收就还是滚
    expect(OFFICE_CSS).toMatch(/\.office-scene\s*\{[^}]*height:\s*var\(--office-fit-h,\s*auto\)/)
  })

  it('⭐⭐⭐ 缩放旋钮由运行时量出来 (量房间自然尺寸 + 页面剩余高度)', () => {
    expect(VIRTUAL_OFFICE).toMatch(/--office-fit-scale/)
    expect(VIRTUAL_OFFICE).toMatch(/--office-fit-h/)
    // 只缩不放: 放大到 1 以上场景会失真
    // ⚠️ 2026-11-21: 这条判据跟着缩放数学一起搬进了 officeFit.ts (见上面的注释)
    expect(OFFICE_FIT).toMatch(/Math\.min\(1,/)
    // 量的是"房间的自然尺寸"与"页面剩余高度"
    expect(VIRTUAL_OFFICE).toMatch(/room\.offsetHeight/)
    expect(VIRTUAL_OFFICE).toMatch(/page\.clientHeight/)
  })

  it('⭐⭐ R-15: OfficeScene 的 DOM 结构没被动过 (缩放不在它里面)', () => {
    expect(OFFICE_SCENE).not.toMatch(/style=/)
    expect(OFFICE_SCENE).not.toMatch(/transform/)
    // 场景根仍是那一个盒子
    expect(OFFICE_SCENE).toMatch(/className="office-scene"/)
  })

  it('⭐⭐ 有一个「适应一屏 / 原始大小」的出口 (缩放会让 12px 名牌变小)', () => {
    expect(VIRTUAL_OFFICE).toMatch(/data-testid="office-fit-view"/)
    // 它是**控件**, 不是新增页头条 (F-08-b 红线) ⇒ 住在已有的控件组里
    const ctl = VIRTUAL_OFFICE.indexOf('office-view-controls')
    const btn = VIRTUAL_OFFICE.indexOf('office-fit-view')
    expect(ctl).toBeGreaterThan(-1)
    expect(btn).toBeGreaterThan(ctl)
  })
  it('⭐⭐⭐ 缩放后页面不会多出一截滚动条 (场景裁溢出 + 滚动条位置固定)', () => {
    // ⭐⭐ 2026-11-21 欠账修复: transform **不改布局高度** ⇒ 占位高度收窄之后,
    //   若房间比占位高一点点 (取整 / 字体到位 / 墙变高), 那一点点会溢出到
    //   页面上 ⇒ scrollHeight 反而比 clientHeight 大 ⇒ P1-2 的验收线破了。
    // ⇒ ① 场景裁掉溢出 (clip, 不是 hidden —— hidden 会造出滚动容器)。
    expect(OFFICE_CSS).toMatch(/\.office-scene\s*\{[^}]*overflow:\s*clip/)
    // ⇒ ② 滚动条位置固定: 滚动条消失 ⇒ 内容变宽 ⇒ 墙(宽高比 64:8)变高
    //   ⇒ 房间的自然高度变大 ⇒ 第一次算出来的系数当场过期。
    expect(OFFICE_CSS).toMatch(/\.office-page\s*\{[^}]*scrollbar-gutter:\s*stable/)
  })
})

describe('⭐⭐ 设计 P1-15: 两处空态形态一致', () => {
  it('⭐⭐⭐ 空态排布按**容器宽度**走 (容器查询), 不按视口宽度', () => {
    // ① ChatWindow 的根是容器
    expect(CHAT_CSS).toMatch(/\.chat-block-h--h-full-d-flex-fd-col-mh-0\s*\{[^}]*container-type:\s*inline-size/)
    expect(CHAT_CSS).toMatch(/container-name:\s*chat/)
    // ② 有容器查询规则
    expect(CHAT_CSS).toMatch(/@container chat \(max-width: 560px\)/)
  })

  it('⭐⭐⭐ 窄容器下三块(欢迎卡/推荐词/输入区)的左右内边距**同值**', () => {
    // 取容器查询块里的三条规则 ⇒ 三块必须用同一个 token, 否则左缘会漂
    const m = CHAT_CSS.match(/@container chat \(max-width: 560px\) \{([\s\S]*?)\n\}/)
    expect(m, '没找到容器查询块').toBeTruthy()
    const block = m![1]
    const paddings = [...block.matchAll(/padding-(left|right):\s*var\(--space-(\d+)\)/g)].map(
      (x) => x[2],
    )
    expect(paddings.length, '容器查询块里的左右内边距声明数').toBe(6)
    expect(new Set(paddings).size, '三块的左右内边距必须同值 ⇒ ' + paddings.join(',')).toBe(1)
  })

  it('⭐⭐⭐ 两处渲染的是**同一个** ChatWindow (没有第二个空态实现)', () => {
    expect(EMPLOYEE_WORKSPACE).toMatch(/<ChatWindow employeeId=/)
    expect(CHAT_RETRIEVAL_PAGE).toMatch(/<ChatWindow autoSendPending/)
    // 空态锚点只在 ChatWindow 里出现一次
    const anchors = [
      ...CHAT_WINDOW.matchAll(/data-testid="chat-empty-[a-z]+"/g),
    ].map((x) => x[0])
    expect(anchors.length).toBeGreaterThanOrEqual(3)
    expect(new Set(anchors).size).toBe(anchors.length)
  })
})
