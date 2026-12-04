/**
 * helpers/cssRule.ts — 从样式表里取**一条规则体**
 *
 * ⭐⭐ 为什么需要它 (而不是 `css.indexOf(selector)`):
 *
 *   ① **注释里也提到选择器** —— 本仓库的纪律是"凡是判断都写进注释",
 *      于是注释里出现 `.chat-prompts .ant-prompts-item` 是正常写法。
 *      indexOf 会命中**注释里的那一处**, 再往后找 `{` 就落到**别的规则**头上
 *      ⇒ 断言量的是别人的规则体 (判据失明)。
 *      ⇒ 这里只认「选择器**紧跟** `{` 或 `,`」的那一处。
 *
 *   ② **同一个选择器可能出现多次** (基线规则 + 后来的覆盖规则) ——
 *      CSS 里**后者生效** ⇒ 取**最后一处**才是"生效的那条"。
 *
 *   ③ 选择器**列表** (`.a,\n.b { … }`) 里, 第一个选择器后面跟的是 `,`
 *      而不是 `{` ⇒ 两种都要认。
 *
 *   ④ **同一个选择器还会出现在 `@media` 块里** (窄屏档) ——
 *      媒体查询里的规则**只在那个断点下生效**, 和顶层规则**不是同一条**。
 *      若"取最后一处"不排除媒体查询, 守卫就会把
 *      `@media (max-width: 480px) { .x { padding-left: … } }`
 *      当成基础规则来量 ⇒ **判据失明**。
 *      ⇒ `cssRuleBody()` 只量**顶层**规则; 要量某个断点里的规则
 *        用 `cssRuleBodyInMedia()`。
 *
 * ⚠️ 这四条都是"判据失明"的来源 ⇒ 抽成一处, 所有共用它的守卫共享同一口径。
 *
 * 真实事故 (2026-11-20 · 批次 UX-v4 合入发布分支后):
 *   UX-v4 给 chat.css 加了 768/480 窄屏档, 其中 480 档的选择器列表里
 *   又出现了一次 `.chat-block-fx-2--fx-1-…` ⇒ `cssRuleBody` 量到了
 *   480 档的 `padding-left/right`, 而守卫要断言的是基础规则的
 *   `flex: 0 0 auto` ⇒ chatChips.test.ts 假红 1 条 (CSS 本身是对的)。
 */

/** 把选择器里的正则元字符转义。 */
function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/** 一个 `@media` 块在 css 全文里的位置。 */
interface MediaBlock {
  /** 条件文本, 例如 `@media (max-width: 480px)`。 */
  condition: string
  /** `@media` 关键字的起始下标。 */
  start: number
  /** 块体最后一个 `}` 的下标。 */
  bodyEnd: number
}

/**
 * 把注释内容替换成**等长空格** —— 下标不变, 但注释里的
 * `@media` / 选择器不再干扰结构扫描。
 */
function maskComments(css: string): string {
  return css.replace(/\/\*[\s\S]*?\*\//g, (m) => ' '.repeat(m.length))
}

/**
 * 找出样式表里所有**条件块** (@media / @container / @supports)。
 *
 * ⚠️ 2026-11-20 批次 UX-v5 (设计 P1-15) 新增了 `@container` 块 ——
 *   容器查询里的规则**只在那个容器宽度下生效**, 和顶层规则不是同一条。
 *   ⇒ 顶层取样必须把它们一并排除 (否则会量到容器查询里的那条)。
 */
function findConditionalBlocks(css: string): MediaBlock[] {
  const masked = maskComments(css)
  const blocks: MediaBlock[] = []
  const re = /@(?:media|container|supports)[^{]*\{/g
  let m: RegExpExecArray | null
  while ((m = re.exec(masked)) !== null) {
    const open = masked.indexOf('{', m.index)
    if (open < 0) break
    let depth = 0
    let i = open
    for (; i < masked.length; i += 1) {
      const ch = masked[i]
      if (ch === '{') depth += 1
      else if (ch === '}') {
        depth -= 1
        if (depth === 0) break
      }
    }
    if (i >= masked.length) break
    blocks.push({
      condition: css.slice(m.index, open).trim(),
      start: m.index,
      bodyEnd: i,
    })
    re.lastIndex = i + 1
  }
  return blocks
}

/**
 * 找出样式表里所有 `@media` 块 (支持嵌套大括号的配对)。
 *
 * ⚠️ 只管 `@media` —— `cssRuleBodyInMedia()` 是**按媒体条件**取样的,
 *   若把 `@container` 也塞进来, 一个 `@container chat (max-width: 480px)`
 *   会被"480px 的媒体查询"误命中。
 */
function findMediaBlocks(css: string): MediaBlock[] {
  const masked = maskComments(css)
  const blocks: MediaBlock[] = []
  const re = /@media[^{]*\{/g
  let m: RegExpExecArray | null
  while ((m = re.exec(masked)) !== null) {
    const open = masked.indexOf('{', m.index)
    if (open < 0) break
    let depth = 0
    let i = open
    for (; i < masked.length; i += 1) {
      const ch = masked[i]
      if (ch === '{') depth += 1
      else if (ch === '}') {
        depth -= 1
        if (depth === 0) break
      }
    }
    if (i >= masked.length) break
    blocks.push({
      condition: css.slice(m.index, open).trim(),
      start: m.index,
      bodyEnd: i,
    })
    re.lastIndex = i + 1
  }
  return blocks
}

/** 找出某选择器的所有出现位置及其规则体。 */
function findRules(css: string, selector: string): { index: number; body: string }[] {
  const esc = escapeRe(selector)
  const re = new RegExp(`${esc}\\s*[,{]`, 'g')
  const out: { index: number; body: string }[] = []
  let m: RegExpExecArray | null
  while ((m = re.exec(css)) !== null) {
    const at = m.index + m[0].length - 1
    const open = css[at] === '{' ? at : css.indexOf('{', at)
    if (open < 0) continue
    const close = css.indexOf('}', open)
    if (close < 0) continue
    out.push({ index: m.index, body: css.slice(open + 1, close) })
  }
  return out
}

/**
 * 取某个选择器**在顶层生效的那条**规则体 (不含大括号)。
 *
 * ⚠️ **不含** `@media` 块里的规则 —— 断点规则是另一套口径,
 *    要量它请用 {@link cssRuleBodyInMedia}。
 *
 * @param css 样式表全文
 * @param selector 选择器 (带或不带前导 `.` 都行, 这里是完整选择器)
 * @returns 规则体; 找不到时返回空串
 */
export function cssRuleBody(css: string, selector: string): string {
  const blocks = findConditionalBlocks(css)
  const top = findRules(css, selector).filter(
    (r) => !blocks.some((b) => r.index > b.start && r.index < b.bodyEnd),
  )
  const last = top[top.length - 1]
  return last ? last.body : ''
}

/**
 * 取某个选择器**在指定媒体查询里生效的那条**规则体。
 *
 * @param css 样式表全文
 * @param selector 选择器
 * @param mediaCondition 媒体条件的**子串**, 例如 `max-width: 480px`
 *        (写 `480px` 也行; 多个块都命中时取最后一个)
 * @returns 规则体; 该断点里没有这条选择器时返回空串
 */
export function cssRuleBodyInMedia(
  css: string,
  selector: string,
  mediaCondition: string,
): string {
  const blocks = findMediaBlocks(css).filter((b) => b.condition.includes(mediaCondition))
  if (!blocks.length) return ''
  const inside = findRules(css, selector).filter((r) =>
    blocks.some((b) => r.index > b.start && r.index < b.bodyEnd),
  )
  const last = inside[inside.length - 1]
  return last ? last.body : ''
}
