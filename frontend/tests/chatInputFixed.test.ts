/**
 * ChatWindow 的布局不变量: 输入框必须**在滚动区外面**
 *
 * ⭐ 这条测试守的是一个真实的体验 bug:
 *
 *   输入框原来是滚动容器的**最后一个子元素**, 靠 `position:sticky; bottom:0`
 *   钉在底部。sticky 是相对**滚动视口**计算的, 而它又排在所有消息之后 ——
 *   AI 流式输出把内容一路撑高时, 它的锚点不断重算, 输入框会跟着
 *   "弹上去"再落回来。用户正打着字, 输入框却上下跳, 很容易点错位置。
 *
 *   正确结构是 flex column:
 *     外层 (height:100%, display:flex, flexDirection:column)
 *       ├─ 滚动区 (flex:1, minHeight:0, overflow:auto)  ← 只有消息在里面
 *       └─ 输入框 (flexShrink:0)                        ← 不参与滚动
 *
 * 纯静态检查: 布局写错了 tsc / lint / vitest 都不会报, 只有真机上肉眼看得见,
 * 所以必须用测试钉住结构。
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { cssRuleBody } from './helpers/cssRule'

const src = readFileSync(resolve(__dirname, '../src/components/ChatWindow.tsx'), 'utf-8')
/**
 * ⭐ 2026-10-29 (T18 内联样式 → 样式层): 这些布局不变量**没变**, 只是**换了住处** ——
 *   从组件里的 style={{}} 搬到了 styles/views/chat.css 的类规则里。
 *   ⇒ 守卫必须**跟着属性走到新住处**: 断言"这个元素的类, 在 CSS 里声明了什么",
 *   而不是断言"源码里有没有 minHeight: 0 这个字面量"。
 *   否则属性一旦丢了, 守卫反而变绿（它守的是搬走前的写法, 不是布局本身）。
 */
const css = readFileSync(resolve(__dirname, '../src/styles/views/chat.css'), 'utf-8')

/**
 * 把 CSS 解析成「选择器 → 声明文本」表（先剥注释, 注释会被当成选择器的一部分）。
 *
 * ⭐ 2026-11-20 批次 UX-v5: 改用共享 helper `cssRuleBody` ——
 *   它只取**顶层生效**的那条规则（@media / @container 里的不算）。
 *   本文件此前自己解析, 拿到的是"文件里最后一条同名规则" ⇒
 *   窄屏档/容器档里那条同名规则会把顶层声明**顶掉** ⇒
 *   守卫读到的是半条声明（"属性还在吗?" 变成"读的是哪一条?"）。
 */
function cssRules(cssText: string): Map<string, string> {
  const map = new Map<string, string>()
  const stripped = cssText.replace(/\/\*[\s\S]*?\*\//g, '')
  for (const m of stripped.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    for (const sel of m[1].split(',')) {
      const s = sel.trim()
      if (s.startsWith('.')) map.set(s, m[2])
    }
  }
  return map
}

/** 取某个类的**顶层**声明（断点档/容器档里的不算 —— 它们只在那个条件下生效）。 */
function topLevelDecls(className: string): string {
  const out: string[] = []
  for (const c of className.split(/\s+/).filter(Boolean)) {
    const d = cssRuleBody(css, `.${c}`)
    if (d) out.push(d)
  }
  return out.join('\n')
}

/** 把一个 className 字符串解析成它真正声明的 CSS 声明（多类则合并）。 */
function declsOf(className: string): string {
  return topLevelDecls(className)
}

/** 取出所有带 ref={scrollRef} 的滚动区的 className */
function scrollContainerClasses(): string[] {
  return src
    .split('ref={scrollRef}')
    .slice(1)
    .map((s) => {
      const m = /className="([^"]+)"/.exec(s.slice(0, 500))
      return m ? m[1] : ''
    })
}

/** 取出某段源码里第一个元素的 className（用来定位分支的外层容器） */
function firstClassNameIn(region: string): string {
  const m = /className="([^"]+)"/.exec(region)
  return m ? m[1] : ''
}

describe('ChatWindow 输入框固定', () => {
  it('不再用 position:sticky 钉输入框', () => {
    // sticky 只在元素本身位于滚动流内才需要; 移出滚动区后必须去掉,
    // 否则浏览器仍会为它创建 sticky 约束, 布局计算反而多一层不确定性
    expect(
      src.includes("position: 'sticky'"),
      '输入框已移出滚动区, 不应再使用 position:sticky',
    ).toBe(false)
  })

  it('滚动容器带 minHeight:0 (flex 子项不缩放的经典坑)', () => {
    // ⚠️ flex 子项默认 min-height:auto, 不显式置 0 的话内容一多就把容器撑破,
    //   外层跟着长高 —— 表现同样是"输入框被顶走"。
    //
    //   ⭐ 断言落点: 滚动区的**类**在 CSS 里声明了什么（见文件头注释）。
    //     min-height:0 与 flex:1 都必须真的落在那个类的规则里。
    const classes = scrollContainerClasses()
    expect(classes.length, '应至少有一处 ref={scrollRef} 的滚动区').toBeGreaterThan(0)
    for (const cls of classes) {
      const decls = declsOf(cls)
      expect(decls, `滚动区 ${cls} 必须声明 min-height:0`).toMatch(/min-height:\s*0/)
      expect(decls, `滚动区 ${cls} 必须声明 flex:1 才会占满剩余空间`).toMatch(/flex:\s*1/)
    }
  })

  it('输入框容器是 flexShrink:0', () => {
    // 不允许被内容挤压/撑变形, 位置由布局一次算定
    //
    // ⭐ 2026-11-20 批次 UX-v5 (PRD F-13-a): 这条声明此前是**内联**样式
    //   (源码里的 `flexShrink: 0` 字面量) ⇒ 收编进样式层后, 断言落点跟着搬:
    //   现在它住在 .chat-composer 的规则里。
    //   ⚠️ 断言必须落在**样式层** —— 源码里那句只剩注释了,
    //   继续断言源码字面量 = 断言的是一句注释, 守卫会"因为注释还在而一直绿"。
    const composer = declsOf('chat-composer')
    expect(composer, '输入框容器 (.chat-composer) 应显式 flex-shrink:0').toMatch(
      /flex-shrink:\s*0/,
    )
  })

  it('两个分支(空状态/有消息)都遵守同一套结构', () => {
    // 只修一个分支的话, 用户一进新会话就又看到弹跳 —— 很难在 review 里发现
    const emptyBranch = src.slice(src.indexOf('if (messages.length === 0)'))
    const emptyDecls = declsOf(firstClassNameIn(emptyBranch.slice(0, 2500)))
    expect(
      emptyDecls,
      '空状态分支的外层容器也必须是 flex column + 兄弟节点结构',
    ).toMatch(/flex-direction:\s*column/)
    // ⚠️ Bubble.List 迁移后锚点注释从"宽文档列表"改为 X 组件外壳,
    //   结构不变量本身没变: 滚动区与输入框仍是兄弟节点
    const msgBranch = src.slice(src.indexOf('// 有消息 — Bubble.List'))
    const msgDecls = declsOf(firstClassNameIn(msgBranch.slice(0, 2500)))
    expect(
      msgDecls,
      '有消息分支的外层容器也必须是 flex column + 兄弟节点结构',
    ).toMatch(/flex-direction:\s*column/)
  })

  it('滚动区关闭浏览器自动滚动锚定(与手动钉底冲突)', () => {
    // 我们用 effect 手动 scrollTop = scrollHeight 钉底;
    // 浏览器的 scroll anchoring 会**同时**调整滚动位置, 两者打架就会跳。
    const classes = scrollContainerClasses()
    const anyDisabled = classes.some((cls) =>
      /overflow-anchor:\s*none/.test(declsOf(cls)),
    )
    expect(
      anyDisabled,
      '手动钉底时应关闭 overflowAnchor, 否则浏览器自动锚定会与之冲突',
    ).toBe(true)
  })

  // ---------------------------------------------------------------
  // 7. 空态领域文案不得回流成前端硬编码
  // ---------------------------------------------------------------
  it('ChatWindow 不再声明 SUGGESTIONS 常量(领域文案由 DomainProfile 下发)', () => {
    // 旧的空态推荐是写死的 4 条(3 条故障排查)。收进 profile 后,
    // 任何"顺手加回一个默认数组"都会让换域后的界面继续说旧领域的话,
    // 而接口 200 一切正常 —— 所以用源码级断言钉死。
    //
    // ⚠️ 匹配 `const SUGGESTIONS` 而非裸词 SUGGESTIONS: 组件里有一段注释
    //   记录"这里曾经有过这么一张表", 裸词匹配会读到注释而误报。
    //   我们要禁的是**声明**, 不是这段历史说明。
    expect(src, 'SUGGESTIONS 常量已被删除, 不得回流').not.toMatch(
      /const\s+SUGGESTIONS/,
    )
    expect(src, '空态不得再写死旧领域文案').not.toMatch(
      /故障排查流程是什么|转工单的判定标准|故障评级与追溯/,
    )
  })

  it('空态展示区读取 profile store, 且欢迎语不写死', () => {
    // ⚠️ 2026-10-03: 断言从 `domainWelcome.title` 改成了 `welcome.title`。
    //   改的不是不变量, 是**变量名** —— 员工工作台空态改为走
    //   resolveEmptyState(employee, domainWelcome, ...) 之后, JSX 上挂的不再是
    //   store 的直取值, 而是它的派生结果。
    //   不变量原样保留并被**加强**: 文案仍只能来自后端(store → resolveEmptyState),
    //   且新增 chatEmptyState.test.ts 守住"员工空态不得泄漏 IT 域文案"。
    expect(src, '应从 stores/profile 取领域文案').toMatch(/useProfileStore/)
    // ⭐ 2026-12-16 S5: 多岗位/员工空态退役 ⇒ resolveEmptyState 不再存在;
    //   不变量不变 —— 文案仍只能来自后端 profile store, 不得在组件里写死:
    //   store → domainWelcome/domainSuggestions → welcome/suggestions → JSX。
    expect(src, '欢迎语应直接来自 profile store 的 welcome').toMatch(
      /const\s+domainWelcome\s*=\s*useProfileStore\(\(s\)\s*=>\s*s\.welcome\)/,
    )
    expect(src, '推荐词应直接来自 profile store 的 suggestions').toMatch(
      /const\s+domainSuggestions\s*=\s*useProfileStore\(\(s\)\s*=>\s*s\.suggestions\)/,
    )
    expect(src, 'welcome 应派生自 store 值').toMatch(
      /const\s+welcome\s*=\s*domainWelcome/,
    )
    expect(src, 'suggestions 应派生自 store 值').toMatch(
      /const\s+suggestions\s*=\s*domainSuggestions/,
    )
    expect(src, '欢迎语标题应来自派生结果而非字面量').toMatch(/title=\{welcome\.title\}/)
    expect(src, '欢迎语说明应来自派生结果而非字面量').toMatch(
      /description=\{welcome\.description\}/,
    )
  })

  it('⚠️ 文案缺失时输入框仍可渲染(不能让空态把 <Sender> 一起吞掉)', () => {
    // ⚠️ 这是本次改造最容易踩的坑: 空态是 early return, 输入框在它尾部。
    //   若把整个分支 gate 在 profile.loaded 上, 取不到文案时用户连字都打不出来。
    //   正确做法: 只条件渲染 Welcome + Prompts 两块, 输入框留在它们之外。
    //
    //   断言方式: 找到两个条件块的**收尾** )} , 再看第一个真正的 <Sender 标签
    //   是否出现在它们**之后**。比"截取整个分支再找"稳 —— 不依赖分支结尾的
    //   具体缩进(踩过: 猜错缩进会让 indexOf 落到 else 分支里去)。
    //
    //   ⚠️ 2026-10-03: 条件块的变量名从 domainWelcome/domainSuggestions 改成了
    //   welcome/suggestions(同 resolveEmptyState 的重命名)。要防的事故没变, 所以
    //   结构检查一步不让 —— 只是被指向了新的名字。
    const branchStart = src.indexOf('if (messages.length === 0)')
    expect(branchStart, '应能找到空态分支').toBeGreaterThan(-1)

    const welcomeCond = src.indexOf('{welcome && (', branchStart)
    const promptsCond = src.indexOf('{suggestions.length > 0 && (', branchStart)
    expect(welcomeCond, '欢迎语应条件渲染').toBeGreaterThan(-1)
    expect(promptsCond, '推荐词应条件渲染').toBeGreaterThan(-1)

    // 两个条件块的收尾
    const welcomeEnd = src.indexOf(')}', welcomeCond)
    const promptsEnd = src.indexOf(')}', promptsCond)
    expect(welcomeEnd).toBeGreaterThan(welcomeCond)
    expect(promptsEnd).toBeGreaterThan(promptsCond)

    // ⭐ 真正的 <Sender 标签: 必须在两个条件块收尾之后
    const senderAt = src.slice(promptsEnd).search(/<Sender\s/)
    expect(
      senderAt,
      '<Sender> 必须在条件块之外 —— 否则文案取不到时用户连问题都发不出去',
    ).toBeGreaterThan(-1)
  })
})
