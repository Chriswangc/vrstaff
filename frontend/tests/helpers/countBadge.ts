/**
 * helpers/countBadge.ts — 读「计数徽标上显示的字符」
 *
 * ⭐⭐ 为什么不能直接 screen.getByText('137'):
 *
 *   antd 的 Badge 对**多位数**会按位拆成多个 span
 *   (每个 span 一个 class="ant-scroll-number-only-unit current"),
 *   testing-library 的 getNodeText 只看元素的**直接文本子节点**
 *   ⇒ 每个 span 只有 "1" / "3" / "7", `getByText('137')` 永远匹配不到 ——
 *   而界面上明明写着 137。
 *
 *   ⚠️ 这就是"断言写法 ≠ 断言效果"的典型: 断言写得对(数字对得上),
 *   但它测不到任何东西(永远红), 于是人会开始改产品去迎合一个坏断言。
 *   ⇒ 断言必须读 <sup> 的**整段 textContent**。
 *
 * ⚠️ 为什么锚 <sup> 而不是 antd 的 class 名:
 *   class 名是**写法**(antd 改一次就飘), <sup> 是**语义**
 *   (Badge 的计数载体就是 sup 元素) —— 钉语义比钉 class 稳。
 */

/**
 * 读容器内计数徽标显示的字符。
 *
 * @param container 包含徽标的容器 (通常是被测组件根节点或某个 testid 元素)
 * @returns 徽标上的文字; 找不到徽标时返回空串
 */
export function badgeText(container: HTMLElement): string {
  const sup = container.querySelector('sup')
  return (sup?.textContent ?? '').trim()
}
