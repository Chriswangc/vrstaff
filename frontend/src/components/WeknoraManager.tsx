/**
 * WeknoraManager.tsx — WeKnora 外部知识库管理视图
 *
 * 三大区块：
 * 1. 顶部状态卡（enabled / available / kb_count / base_url）
 * 2. 搜索框（Enter 查询）
 * 3. 知识库列表 + 搜索结果预览
 */

import { useEffect } from 'react'
import { Spin, Tag, Empty } from 'antd'
import { ApiOutlined, CheckCircleFilled, CloseCircleFilled, SearchOutlined } from '@ant-design/icons'
import { useWeknoraStore } from '../stores/weknora'

export default function WeknoraManager() {
  const store = useWeknoraStore()
  const { status, kbList, searchResults, searchQuery, searchLoading } = store

  useEffect(() => {
    store.loadStatus()
    store.loadKBs()
  }, [])

  return (
    <div style={styles.layout}>
      <div style={styles.inner}>
        <StatusCard status={status} loading={store.statusLoading} />

        <SearchBar
          query={searchQuery}
          onSearch={(q) => store.search(q)}
          loading={searchLoading}
          disabled={!status?.available}
        />

        <KBList
          kbs={kbList}
          loading={store.kbLoading}
          onSelect={(kb) => console.info('[weknora] KB selected:', kb.name)}
        />

        <SearchResults results={searchResults} loading={searchLoading} />
      </div>
    </div>
  )
}

/* ============ 子组件 ============ */

function StatusCard({ status, loading }: { status: any; loading: boolean }) {
  if (loading) return <div className="skeleton" style={styles.skeletonCard} />
  if (!status) return null

  const enabled = status.enabled
  const available = status.available
  const color = !enabled ? 'var(--text-tertiary)' : available ? 'var(--success)' : 'var(--danger)'
  const icon = !enabled ? <CloseCircleFilled /> : available ? <CheckCircleFilled /> : <CloseCircleFilled />
  const label = !enabled ? '未启用' : available ? '可用' : '不可用'

  return (
    <div style={styles.statusCard}>
      <div style={{ ...styles.statusHeader, color }}>
        {icon}
        <span style={styles.statusLabel}>WeKnora · {label}</span>
        {status.kb_count !== null && status.kb_count !== undefined && (
          <Tag style={{ marginLeft: 'auto' }}>{status.kb_count} 个知识库</Tag>
        )}
      </div>
      <div style={styles.statusDetail}>
        <span style={{ color: 'var(--text-tertiary)' }}>URL</span>
        <code style={styles.code}>{status.base_url || '(未配置)'}</code>
      </div>
      {status.error && (
        <div style={styles.statusError}>{status.error}</div>
      )}
    </div>
  )
}

function SearchBar({ query, onSearch, loading, disabled }: {
  query: string
  onSearch: (q: string) => void
  loading: boolean
  disabled?: boolean
}) {
  const handleKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') onSearch((e.target as HTMLInputElement).value.trim())
  }

  return (
    <div style={styles.searchBox}>
      <SearchOutlined style={{ color: 'var(--text-tertiary)', fontSize: 14 }} />
      <input
        type="text"
        placeholder={disabled ? '请先启用 WeKnora' : '搜索知识库（Enter 查询）'}
        defaultValue={query}
        onKeyDown={handleKey}
        disabled={disabled}
        style={styles.searchInput}
      />
      {loading && <Spin size="small" />}
    </div>
  )
}

function KBList({ kbs, loading, onSelect }: {
  kbs: any[]
  loading: boolean
  onSelect: (kb: any) => void
}) {
  if (loading) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {[1, 2, 3].map(i => (
          <div key={i} className="skeleton" style={{ height: 44, borderRadius: 6 }} />
        ))}
      </div>
    )
  }
  if (kbs.length === 0) {
    return <Empty description="暂无知识库" />
  }

  return (
    <div style={styles.kbList}>
      <div style={styles.kbHeader}>
        <ApiOutlined style={{ marginRight: 6 }} />
        可用知识库（{kbs.length}）
      </div>
      {kbs.map((kb: any) => (
        <div key={kb.id} style={styles.kbItem} onClick={() => onSelect(kb)}>
          <div style={styles.kbName}>{kb.name}</div>
          <div style={styles.kbMeta}>
            <Tag>{kb.id.slice(0, 8)}…</Tag>
            <span style={{ color: 'var(--text-tertiary)' }}>{kb.knowledge_count} 条</span>
          </div>
          {kb.description && (
            <div style={styles.kbDesc}>{kb.description}</div>
          )}
        </div>
      ))}
    </div>
  )
}

function SearchResults({ results, loading }: { results: any[]; loading: boolean }) {
  if (results.length === 0) return null
  return (
    <div style={styles.resultsBox}>
      <div style={styles.resultsHeader}>搜索结果（{results.length}）</div>
      {results.map((r: any, idx: number) => (
        <div key={idx} style={styles.resultItem}>
          <div style={styles.resultMeta}>
            <Tag color="purple">{r.knowledge_filename || '(无文件名)'}</Tag>
            <span style={styles.scoreBadge}>{(r.score * 100).toFixed(0)}%</span>
          </div>
          <div style={styles.resultContent}>{r.content}</div>
          {r.knowledge_description && (
            <div style={styles.resultDesc}>{r.knowledge_description}</div>
          )}
        </div>
      ))}
    </div>
  )
}

/* ============ 样式（Linear 极简） ============ */

const styles: Record<string, React.CSSProperties> = {
  layout: {
    padding: 'var(--space-6)',
    height: '100%',
    overflowY: 'auto',
  },
  inner: {
    maxWidth: 880,
    margin: '0 auto',
    display: 'flex',
    flexDirection: 'column',
    gap: 'var(--space-5)',
  },
  skeletonCard: {
    height: 80,
    borderRadius: 8,
    background: 'var(--bg-subtle)',
  },
  statusCard: {
    background: 'var(--bg-canvas)',
    border: '1px solid var(--border-default)',
    borderRadius: 8,
    padding: 'var(--space-4)',
  },
  statusHeader: {
    display: 'flex',
    alignItems: 'center',
    gap: 6,
    fontSize: 14,
    fontWeight: 600,
    marginBottom: 8,
  },
  statusLabel: {
    fontSize: 14,
    fontWeight: 600,
  },
  statusDetail: {
    display: 'flex',
    alignItems: 'center',
    gap: 8,
    fontSize: 12,
    marginTop: 4,
  },
  code: {
    fontFamily: 'monospace',
    fontSize: 12,
    color: 'var(--text-secondary)',
    background: 'var(--bg-subtle)',
    padding: '2px 6px',
    borderRadius: 3,
  },
  statusError: {
    marginTop: 6,
    padding: 'var(--space-2)',
    background: 'var(--bg-subtle)',
    color: 'var(--danger)',
    borderRadius: 4,
    fontSize: 12,
  },
  searchBox: {
    display: 'flex',
    alignItems: 'center',
    gap: 8,
    padding: 'var(--space-2) var(--space-3)',
    border: '1px solid var(--border-default)',
    borderRadius: 6,
    background: 'var(--bg-canvas)',
  },
  searchInput: {
    flex: 1,
    border: 'none',
    outline: 'none',
    fontSize: 13,
    background: 'transparent',
    color: 'var(--text-primary)',
  },
  kbList: {
    display: 'flex',
    flexDirection: 'column',
    gap: 6,
  },
  kbHeader: {
    fontSize: 12,
    fontWeight: 600,
    color: 'var(--text-secondary)',
    textTransform: 'uppercase',
    letterSpacing: 0.5,
    marginBottom: 4,
    padding: '0 4px',
  },
  kbItem: {
    padding: 'var(--space-3)',
    border: '1px solid var(--border-default)',
    borderRadius: 6,
    background: 'var(--bg-canvas)',
    cursor: 'pointer',
    transition: 'border-color 0.15s',
  },
  kbName: {
    fontSize: 13,
    fontWeight: 500,
    color: 'var(--text-primary)',
    marginBottom: 4,
  },
  kbMeta: {
    display: 'flex',
    alignItems: 'center',
    gap: 6,
    fontSize: 11,
    color: 'var(--text-tertiary)',
  },
  kbDesc: {
    marginTop: 4,
    fontSize: 12,
    color: 'var(--text-secondary)',
  },
  resultsBox: {
    border: '1px solid var(--border-default)',
    borderRadius: 6,
    padding: 'var(--space-3)',
    background: 'var(--bg-subtle)',
  },
  resultsHeader: {
    fontSize: 12,
    fontWeight: 600,
    color: 'var(--text-secondary)',
    marginBottom: 8,
  },
  resultItem: {
    padding: 'var(--space-3)',
    borderRadius: 4,
    background: 'var(--bg-canvas)',
    marginBottom: 6,
  },
  resultMeta: {
    display: 'flex',
    alignItems: 'center',
    gap: 6,
    marginBottom: 4,
  },
  scoreBadge: {
    fontSize: 11,
    fontWeight: 600,
    color: 'var(--brand)',
    padding: '1px 6px',
    borderRadius: 3,
    background: 'var(--brand-soft)',
  },
  resultContent: {
    fontSize: 13,
    color: 'var(--text-primary)',
    lineHeight: 1.5,
    marginBottom: 4,
    whiteSpace: 'pre-wrap',
  },
  resultDesc: {
    fontSize: 12,
    color: 'var(--text-tertiary)',
    fontStyle: 'italic',
  },
}
