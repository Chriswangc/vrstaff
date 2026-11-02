/**
 * CountBadge.tsx — 计数徽标的唯一入口 (2026-10-30 批次 8-L)
 *
 * ⭐⭐ 为什么需要它 —— 这是 8-L 那条"徽标封顶"缺陷的**真正修法**:
 *
 *   8-L 之前的病根是"前端拿 `.length` 当总数" (列表 limit=50 ⇒ 徽标写 50)。
 *   后端补上真值(total)之后, **前端确实读了 total** —— 但 antd 的 `Badge`
 *   默认 `overflowCount=99`, 于是 137 条待审批被渲染成 **"99+"**。
 *
 *   ⭐ 换了个数字封顶, **不算修好**:
 *     · "50" 是在**撒谎**(它看起来像个精确值, 实际是页大小);
 *     · "99+" 至少诚实地说了"至少 99" —— 但它让界面**无法区分 99 和 137**,
 *       而 8-L 刚刚才把精确总数送到前端, 又在渲染层把它丢掉, 属于白送。
 *   ⇒ 计数徽标必须**照实显示**: 一个数在同一个数上只允许一种写法。
 *
 *   为什么"同一个数在同屏上只允许一种写法"这么重要:
 *     通知抽屉写「待我审批 (137)」, 右下角角标写「99+」——
 *     同一个集合、同一时刻, 两个数字。读者没法判断哪个是真的。
 *     (8-L 全批的判据就是这个: **界面声称的集合 == 后端统计的范围**)
 *
 * ⚠️ 为什么不用 `overflowCount={99999}` 直接写在调用点:
 *   规则散在两个文件里 = 两份真相源 = 迟早漂(有人新加一个 Badge 忘了传)。
 *   ⇒ 收进一个组件, 调用点只剩 `<CountBadge count={n} />`。
 *
 * ⭐ 这也是一处**防回退闸**:
 *   守卫 `tests/countBadge.test.tsx` 会扫描 src —— 任何 `<Badge count=` 写法
 *   都会让守卫变红(必须走 CountBadge)。
 */

import { Badge, type BadgeProps } from 'antd'
import { UNKNOWN_COUNT_LABEL, UNKNOWN_COUNT_TITLE } from './fetchState'

/**
 * ⭐ 溢出阈值: 高到实际上永不触发。
 *
 * 为什么是 99999 而不是 Infinity:
 *   antd 的比较是 `count > overflowCount` ⇒ 传 Infinity 也能work,
 *   但 Infinity 会让 Badge 的 class 计算(多词态判定)拿到非数字, 行为不明确。
 *   99999 对任何真实业务量都够大, 且保持类型干净。
 */
export const COUNT_OVERFLOW_THRESHOLD = 99999

export type CountBadgeProps = Omit<BadgeProps, 'overflowCount'>

/**
 * 计数徽标 —— 与 antd Badge 的唯一差别: **不封顶**。
 *
 * ⚠️ 组件上的 `style` 一律留在**内联**(antd v5 是 CSS-in-JS, 运行时注入的
 *   `<style>` 排在静态样式表之后 —— 同特异性时 antd 赢, 搬成 className 会翻车)。
 */
export function CountBadge(props: CountBadgeProps) {
  return <Badge overflowCount={COUNT_OVERFLOW_THRESHOLD} {...props} />
}

/**
 * ⭐⭐⭐ 「**算不出来**」的计数徽标 —— 问号 (批次 8-AA)。
 *
 * ⭐⭐⭐ 为什么必须有这个东西(而不是让徽标空着):
 *   徽标空着 = 与「真的是 0」**完全一样** ⇒ 用户读成"没有待批"
 *   ⇒ 而真相是"接口挂了, 待批数算不出来" ⇒ 审批被**静默跳过**。
 *   ⇒ 「取不到」必须有**自己的写法**, 而且必须**显眼**(红底问号)。
 *
 * ⭐⭐ 为什么复用 antd Badge 而不是自造一个元素:
 *   同一个「未知」在三个消费点(FAB 角标 / 审批中心页签 / 通知抽屉)
 *   必须**长得一样** ⇒ 同一个组件、同一个问号、同一句提示。
 *
 * ⭐ 为什么问号是仓库已有的语言:
 *   办公室页的 unknown 徽标 (OfficeDesk.tsx) 就是一支问号,
 *   注释写着「unknown: 问号 = "算不出来"」⇒ 不再造第二个「未知」的样子。
 *
 * ⚠️ `title` 让鼠标悬停能读出**为什么**是问号 (领域可以覆盖成自己的话)。
 */
export function UnknownCountBadge(
  props: Omit<BadgeProps, 'count' | 'overflowCount'> & { title?: string },
) {
  const { title = UNKNOWN_COUNT_TITLE, ...rest } = props
  return (
    <Badge
      overflowCount={COUNT_OVERFLOW_THRESHOLD}
      count={UNKNOWN_COUNT_LABEL}
      title={title}
      // ⭐ 守卫锚点: 断言的是**界面上的效果**(有一枚问号徽标),
      //   不是"源码里出现了某个字符串"。
      data-testid="unknown-count-badge"
      {...rest}
    />
  )
}

export default CountBadge
