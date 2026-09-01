/**
 * ComplianceNotice.tsx — 合规提示条（Ant Design Alert 风格）
 */

interface Props {
  visible: boolean
  onTransfer: () => void
}

export default function ComplianceNotice({ visible, onTransfer }: Props) {
  if (!visible) return null

  return (
    <div style={{
      padding: '6px 24px',
      background: '#fffbeb',
      borderTop: '1px solid #fef3c7',
      flexShrink: 0,
    }}>
      <div style={{
        display: 'flex', alignItems: 'center', gap: 8,
        maxWidth: 780, margin: '0 auto',
        fontSize: 12, color: '#92400e',
      }}>
        <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2"
          style={{ flexShrink: 0, color: '#d97706' }}>
          <circle cx="12" cy="12" r="10" />
          <path d="M12 8v4M12 16h.01" />
        </svg>
        <span style={{ flex: 1 }}>以上信息仅供参考，具体以最新技术文档为准</span>
        <button
          onClick={onTransfer}
          style={{
            padding: '3px 12px',
            background: '#fff', border: '1px solid #d97706',
            color: '#b45309', borderRadius: 4,
            fontSize: 12, cursor: 'pointer', flexShrink: 0,
            transition: 'all 0.15s',
          }}
          onMouseEnter={(e) => {
            e.currentTarget.style.background = '#d97706'
            e.currentTarget.style.color = '#fff'
          }}
          onMouseLeave={(e) => {
            e.currentTarget.style.background = '#fff'
            e.currentTarget.style.color = '#b45309'
          }}
        >转人工客服</button>
      </div>
    </div>
  )
}