/**
 * BrandMark.tsx — VRstaff 品牌标记的唯一出处。
 *
 * 两条业务路径汇入同一终点：工业设备运维与客户经营共享一套执行和审计底座。
 * 图形只使用单一油墨色；应用图标和公开网站从同一份路径投影，避免多处各画一份。
 */

export function BrandGlyph({ size = 26 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
    >
      <path
        d="M4.5 7.5H8.2C11.4 7.5 13.4 10 16 14.1V16"
        stroke="currentColor"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M4.5 24.5H8.2C11.4 24.5 13.4 22 16 17.9V16"
        stroke="currentColor"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path d="M16 16H21.4" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
      <circle cx="24.5" cy="16" r="3.1" fill="currentColor" />
      <path d="M23.1 16.1L24.2 17.2L26.1 14.8" stroke="var(--bg-canvas)" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

/** 应用侧栏和公开网站共用的文字锁定组合。 */
export function BrandLockup({
  compact = false,
  subtitle = '企业运营智能体平台',
}: {
  compact?: boolean
  subtitle?: string
}) {
  return (
    <span className={`brand-lockup${compact ? ' brand-lockup-compact' : ''}`}>
      <span className="brand-lockup-mark"><BrandGlyph size={compact ? 24 : 28} /></span>
      {!compact && (
        <span className="brand-lockup-copy">
          <strong className="brand-lockup-name">VRstaff</strong>
          <span className="brand-lockup-subtitle">{subtitle}</span>
        </span>
      )}
    </span>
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
      className="brand-mark-box"
    >
      <BrandGlyph size={36} />
    </span>
  )
}

export default BrandGlyph
