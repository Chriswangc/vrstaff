/** M07/M15/M17 补充页面：操作审计、业务智能、业务关系图谱。 */
import { useCallback, useEffect, useState } from 'react'
import { Alert, App, Button, Card, Input, Space, Table } from 'antd'
import { listAuditLogs, askIntelligence, generateInsight, type AuditLogRow, type InsightResponse } from '../../api/intelligence'
import { queryCrmGraph } from '../../api/analytics'
import FetchNotice from '../FetchNotice'
import { fetchPhase } from '../fetchState'

export function AuditLogsPage() {
  const [rows, setRows] = useState<AuditLogRow[]>([]); const [keyword, setKeyword] = useState(''); const [error, setError] = useState<string | null>(null)
  const load = useCallback(async () => { try { setRows((await listAuditLogs({ keyword: keyword || undefined })).items); setError(null) } catch (e) { setError(e instanceof Error ? e.message : String(e)); setRows([]) } }, [keyword])
  useEffect(() => { void load() }, [load])
  const phase = fetchPhase({ error, count: rows.length })
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">操作审计</h2><p className="ops-page-subtitle">只读审计账本，记录业务写操作与失败。</p></div><Input.Search className="fe-input-cap" placeholder="搜索动作/摘要/资源" allowClear onSearch={setKeyword} /></header>{phase === 'error' && <Alert type="error" showIcon message="审计记录取不到" description={error} />}<div className="ops-card"><Table<AuditLogRow> rowKey="id" size="small" dataSource={rows} pagination={false} locale={{ emptyText: phase === 'error' ? <FetchNotice phase="error" error={error} compact /> : '暂无审计记录' }} columns={[{ title: '时间', dataIndex: 'created_at' }, { title: '操作者', dataIndex: 'actor_user_id' }, { title: '动作', dataIndex: 'action' }, { title: '资源', render: (_: unknown, row: AuditLogRow) => `${row.resource_type}:${row.resource_id}` }, { title: '结果', dataIndex: 'result' }, { title: '摘要', dataIndex: 'summary' }]} /></div></div></div>
}

export function IntelligencePage() {
  const { message } = App.useApp(); const [subject, setSubject] = useState('customer'); const [id, setId] = useState(''); const [question, setQuestion] = useState(''); const [result, setResult] = useState<InsightResponse | null>(null); const [error, setError] = useState<string | null>(null)
  const insight = async () => { try { setResult(await generateInsight(subject, id)); setError(null) } catch (e) { setError(e instanceof Error ? e.message : String(e)); setResult(null) } }
  // ⭐ 2026-12-21 评审修复: 发 subject_type / subject_id, 记录上下文才不会被后端静默丢弃。
  const ask = async () => { try { setResult(await askIntelligence(question, id ? subject : undefined, id || undefined)); setError(null) } catch (e) { setError(e instanceof Error ? e.message : String(e)); setResult(null) } }
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">业务智能</h2><p className="ops-page-subtitle">记录快照 + 最近跟进生成摘要；无 LLM 密钥时明确显示不可用。</p></div></header><div className="ops-card"><Space wrap><Input value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="customer" className="fe-input-cap" /><Input value={id} onChange={(e) => setId(e.target.value)} placeholder="记录 ID" className="fe-input-cap" /><Button type="primary" onClick={() => void insight()} disabled={!id}>生成洞察</Button></Space><Space wrap><Input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="提出问题" className="fe-input-cap" /><Button onClick={() => void ask()} disabled={!question}>提问</Button></Space></div>{error && <Alert type="warning" showIcon message="业务智能暂不可用" description={error} />}{result && <Card title="结果"><p>{result.summary}</p>{result.evidence.map((item) => <div key={item}>{item}</div>)}</Card>}</div></div>
}

export function CrmGraphPage() {
  const [center, setCenter] = useState('customer:'); const [nodes, setNodes] = useState<Array<{ id: string; name: string; labels: string[] }>>([]); const [error, setError] = useState<string | null>(null)
  const load = async () => { try { setNodes((await queryCrmGraph(center)).nodes); setError(null) } catch (e) { setError(e instanceof Error ? e.message : String(e)); setNodes([]) } }
  const phase = fetchPhase({ error, count: nodes.length })
  return <div className="ops-page"><div className="ops-page-inner"><header className="ops-page-head"><div><h2 className="ops-page-title">业务关系图谱</h2><p className="ops-page-subtitle">只返回 domain='crm' 且在用户数据范围内的节点。</p></div><Space><Input value={center} onChange={(e) => setCenter(e.target.value)} placeholder="customer:<id>" className="fe-input-cap" /><Button type="primary" onClick={() => void load()}>查询</Button></Space></header>{phase === 'error' && <Alert type="error" showIcon message="图谱不可用" description={error} />}<div className="ops-card"><Table rowKey="id" size="small" dataSource={nodes} pagination={false} columns={[{ title: '节点', dataIndex: 'id' }, { title: '名称', dataIndex: 'name' }, { title: '标签', render: (_: unknown, row) => row.labels.join(', ') }]} locale={{ emptyText: phase === 'error' ? <FetchNotice phase="error" error={error} compact /> : '输入中心节点后查询' }} /></div></div></div>
}
