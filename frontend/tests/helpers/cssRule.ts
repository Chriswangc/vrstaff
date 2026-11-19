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
 * ⚠️ 这三条都是"判据失明"的来源 ⇒ 抽成一处, 两份新守卫共用。
 */

/** 把选择器里的正则元字符转义。 */
function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/**
 * 取某个选择器**生效的那条**规则体 (不含大括号)。
 *
 * @param css 样式表全文
 * @param selector 选择器 (带或不带前导 `.` 都行, 这里是完整选择器)
 * @returns 规则体; 找不到时返回空串
 */
export function cssRuleBody(css: string, selector: string): string {
  const esc = escapeRe(selector)
  const re = new RegExp(`${esc}\\s*[,{]`, 'g')
  let last: { open: number } | null = null
  let m: RegExpExecArray | null
  while ((m = re.exec(css)) !== null) {
    const at = m.index + m[0].length - 1
    const open = css[at] === '{' ? at : css.indexOf('{', at)
    if (open < 0) continue
    last = { open }
  }
  if (!last) return ''
  const close = css.indexOf('}', last.open)
  if (close < 0) return ''
  return css.slice(last.open + 1, close)
}
