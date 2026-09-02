/**
 * ComplianceNotice.tsx — 合规声明（v2: 极简文字，已集成到回答卡片底部，此组件仅备用于 App.tsx 引用）
 */

interface Props {
  visible: boolean
  onTransfer: () => void
}

export default function ComplianceNotice({ visible, onTransfer }: Props) {
  if (!visible) return null

  return (
    <div style={{
      padding: '6px var(--space-2xl)',
      borderTop: '1px solid var(--color-border-light)',
      flexShrink: 0,
    }}>
      <div style={{
        maxWidth: 780, margin: '0 auto',
        fontSize: 'var(--font-size-caption)',
        color: 'var(--color-text-tertiary)',
        display: 'flex', justifyContent: 'space-between',
      }}>
        <span>以上信息仅供参考，以最新技术文档为准</span>
        <span
          onClick={onTransfer}
          style={{ color: 'var(--color-primary)', cursor: 'pointer' }}
        >转人工</span>
      </div>
    </div>
  )
}