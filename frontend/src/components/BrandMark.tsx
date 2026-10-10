/**
 * BrandMark.tsx — 品牌标记的唯一出处 (SPEC antd-x-restyle-spec Phase 5-2)
 *
 * ⭐ 此前 V 字几何品牌 SVG 在 LeftNav(展开/折叠两份) 与 LoginPage(放大版)
 *   各复制了一份 —— 三份同样的 path 字符串散在三处, 改一次品牌要改三处。
 *   收敛到一个组件后, 换品牌只改这里。
 *
 * 视觉纪律 (与 tokens.css 的锐利预算一致):
 *   - 单色描边, 走 var(--brand-text), 不用实心品牌色块
 *     (吸光黑体系下实心高饱和面与"表面一律哑光"直接冲突)
 *   - 圆头描边 (strokeLinecap: round), 与 rail 圆点同一柔和度
 */

export function BrandGlyph({ size = 26 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 28 28"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
    >
      <path
        d="M8 7 L8 21 L14 16 L20 21 L20 7"
        stroke="var(--brand-text)"
        strokeWidth="2.4"
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

/**
 * 空态欢迎页的本地图标 (SPEC Phase 3-2: Welcome 图标本地化)。
 * ⚠️ 原来直接引用 alipay CDN 的远程图 —— 与项目"离线可跑"原则冲突
 *   (字体都自托管了, 一个欢迎图标不该依赖外网)。
 * 造型: V 字品牌标记 + 弱品牌光环底, 与名册头像的克制风格同源 ——
 *   它是品牌身份的表达, 不是插画装饰。
 */
export function WelcomeGlyph() {
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        width: 64,
        height: 64,
        borderRadius: 'var(--radius-full)',
        background: 'color-mix(in srgb, var(--brand) 12%, transparent)',
        border: '1px solid var(--border-default)',
      }}
    >
      <BrandGlyph size={36} />
    </span>
  )
}

export default BrandGlyph
