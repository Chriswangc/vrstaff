/**
 * DashboardView.tsx — 首页大盘 (Linear/Raycast 风格)
 *
 * 7 个模块, 不对称栅格 (避免均质卡片网格):
 *   Row 1 (KPI 卡行)        : 4 张 KPI
 *   Row 2 (趋势 + 关键词)    : 趋势折线(16) + 关键词条形(8)
 *   Row 3 (高频 + 图谱)      : 高频问题(12) + 图谱 label 环图(12)
 *   Row 4 (文档 + FAQ)       : 文档概览(16) + FAQ 分类环图(8)
 *
 * 暗色模式: G2 图表传 theme="dark" 走 G2 内置 dark 调色板;
 *   与 Linear 风格一致, 不依赖自家 CSS 变量 (canvas 解析不了 var()).
 */

import { useEffect, useState, useCallback } from 'react'
import {
  Row,
  Col,
  Card,
  Empty,
  Button,
  Skeleton,
  List,
  Tag,
  Table,
  App as AntApp,
  Statistic,
} from 'antd'
import {
  ReloadOutlined,
  FileTextOutlined,
  PartitionOutlined,
  MessageOutlined,
  BarChartOutlined,
  AppstoreOutlined,
} from '@ant-design/icons'
import { Line, Bar, Pie } from '@ant-design/charts'
import { getDashboardStats, type DashboardStats } from '../api/dashboard'
import { LABEL_NAMES } from './GraphView'
import { useThemeStore } from '../stores/theme'

export default function DashboardView() {
  const [data, setData] = useState<DashboardStats | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const { mode } = useThemeStore()
  const isDark = mode === 'dark'
  const { message } = AntApp.useApp()

  const fetchData = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const d = await getDashboardStats()
      setData(d)
    } catch (e: any) {
      setError(e?.message || '加载失败')
      message.error(e?.message || '加载失败')
    } finally {
      setLoading(false)
    }
  }, [message])

  useEffect(() => {
    fetchData()
  }, [fetchData])

  // 听 TopBar 刷新按钮的自定义事件 (App.tsx actions 分发)
  useEffect(() => {
    const handler = () => fetchData()
    window.addEventListener('dashboard:refresh', handler)
    return () => window.removeEventListener('dashboard:refresh', handler)
  }, [fetchData])

  const chartTheme = isDark ? 'dark' : 'classic'

  // ============================================================
  // 派生数据
  // ============================================================
  const trendData =
    data?.trend.map((t) => ({ date: t.date.slice(5), count: t.count })) ?? []

  const keywordData = data?.hot_keywords ?? []

  const graphLabelData =
    data?.graph_labels.map((g) => ({
      label: LABEL_NAMES[g.label] || g.label,
      count: g.count,
    })) ?? []

  const faqData = data?.faq_categories ?? []

  // ============================================================
  // Loading 骨架
  // ============================================================
  if (loading && !data) {
    return (
      <div style={styles.page}>
        <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
          {[0, 1, 2, 3].map((i) => (
            <Col span={6} key={i}>
              <Card>
                <Skeleton active paragraph={{ rows: 1 }} />
              </Card>
            </Col>
          ))}
        </Row>
        <Row gutter={[16, 16]}>
          <Col span={16}>
            <Card><Skeleton active paragraph={{ rows: 4 }} /></Card>
          </Col>
          <Col span={8}>
            <Card><Skeleton active paragraph={{ rows: 4 }} /></Card>
          </Col>
        </Row>
      </div>
    )
  }

  if (error && !data) {
    return (
      <div style={styles.center}>
        <Empty description={error}>
          <Button type="primary" onClick={fetchData}>重试</Button>
        </Empty>
      </div>
    )
  }

  if (!data) return null

  // ============================================================
  // 渲染
  // ============================================================
  return (
    <div style={styles.page}>
      <div style={styles.header}>
        <div>
          <h2 style={styles.title}>知识库总览</h2>
          <span style={styles.subtitle}>
            资产数据 + 全员提问热点 · 每 30 天滚动窗口
          </span>
        </div>
        <Button
          icon={<ReloadOutlined />}
          onClick={fetchData}
          loading={loading}
          size="small"
        >
          刷新数据
        </Button>
      </div>

      {/* Row 1: 4 张 KPI 卡 (交错入场 + panel-hover) */}
      <Row gutter={[16, 16]} className="kpi-row" style={{ marginBottom: 16 }}>
        <Col xs={12} sm={12} md={6}>
          <Card className="stagger-in kpi-card panel-hover" styles={{ body: { padding: 20 } }}>
            <Statistic
              title={
                <span style={styles.kpiTitle}>
                  <FileTextOutlined style={{ marginRight: 6 }} />
                  文档总数
                </span>
              }
              value={data.kpi.doc_count}
              valueStyle={{ fontSize: 28, fontWeight: 600, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums' }}
            />
          </Card>
        </Col>
        <Col xs={12} sm={12} md={6}>
          <Card className="stagger-in kpi-card panel-hover" styles={{ body: { padding: 20 } }}>
            <Statistic
              title={
                <span style={styles.kpiTitle}>
                  <PartitionOutlined style={{ marginRight: 6 }} />
                  知识分片
                </span>
              }
              value={data.kpi.chunk_count}
              valueStyle={{ fontSize: 28, fontWeight: 600, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums' }}
            />
          </Card>
        </Col>
        <Col xs={12} sm={12} md={6}>
          <Card className="stagger-in kpi-card panel-hover" styles={{ body: { padding: 20 } }}>
            <Statistic
              title={
                <span style={styles.kpiTitle}>
                  <AppstoreOutlined style={{ marginRight: 6 }} />
                  图谱节点 · 关系
                </span>
              }
              value={data.kpi.node_count}
              suffix={
                <span style={{ fontSize: 14, color: 'var(--text-tertiary)', marginLeft: 6 }}>
                  · {data.kpi.relation_count}
                </span>
              }
              valueStyle={{ fontSize: 28, fontWeight: 600, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums' }}
            />
          </Card>
        </Col>
        <Col xs={12} sm={12} md={6}>
          <Card className="stagger-in kpi-card panel-hover" styles={{ body: { padding: 20 } }}>
            <Statistic
              title={
                <span style={styles.kpiTitle}>
                  <MessageOutlined style={{ marginRight: 6 }} />
                  会话 · 提问
                </span>
              }
              value={data.kpi.conversation_count}
              suffix={
                <span style={{ fontSize: 14, color: 'var(--text-tertiary)', marginLeft: 6 }}>
                  · {data.kpi.question_count}
                </span>
              }
              valueStyle={{ fontSize: 28, fontWeight: 600, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums' }}
            />
          </Card>
        </Col>
      </Row>

      {/* Row 2: 趋势 (16) + 关键词条形 (8) */}
      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        <Col xs={24} md={16}>
          <Card
            title="近 30 天提问趋势"
            extra={<span style={styles.cardExtra}>每日用户提问量</span>}
          >
            {trendData.length === 0 || trendData.every((d) => d.count === 0) ? (
              <Empty description="暂无提问数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <Line
                data={trendData}
                xField="date"
                yField="count"
                height={260}
                theme={chartTheme}
                smooth
                point={{ size: 3, shape: 'circle' }}
                colorField="count"
                scale={{
                  color: {
                    range: isDark ? ['#60A5FA', '#3B82F6'] : ['#3B82F6', '#1D4ED8'],
                  },
                }}
                axis={{
                  x: { labelFontSize: 11 },
                  y: { labelFontSize: 11 },
                }}
                tooltip={{ showTitle: true }}
              />
            )}
          </Card>
        </Col>
        <Col xs={24} md={8}>
          <Card
            title="提问热点 · Top 10"
            extra={<span style={styles.cardExtra}>jieba 关键词聚合</span>}
          >
            {keywordData.length === 0 ? (
              <Empty description="暂无热点数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <Bar
                data={keywordData}
                xField="count"
                yField="keyword"
                height={260}
                theme={chartTheme}
                sort={{ reverse: true, by: 'x' }}
                scale={{
                  color: { range: isDark ? ['#1E3A5F', '#60A5FA'] : ['#DBEAFE', '#3B82F6'] },
                }}
                axis={{
                  x: { labelFontSize: 10 },
                  y: { labelFontSize: 11, labelAutoRotate: false },
                }}
                label={{
                  position: 'right',
                  style: { fontSize: 11, fill: isDark ? '#A1A1AA' : '#52525B' },
                }}
              />
            )}
          </Card>
        </Col>
      </Row>

      {/* Row 3: 高频问题 (12) + 图谱 label 环图 (12) */}
      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        <Col xs={24} md={12}>
          <Card
            title="高频问题 · Top 5"
            extra={
              <span style={styles.cardExtra}>
                归一化去重 · {data.hot_questions.reduce((s, x) => s + x.count, 0)} 次提问
              </span>
            }
          >
            {data.hot_questions.length === 0 ? (
              <Empty description="暂无提问数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <List
                size="small"
                dataSource={data.hot_questions}
                renderItem={(item, idx) => (
                  <List.Item style={{ padding: '10px 0', borderBottom: '1px solid var(--border-subtle)' }}>
                    <div style={{ display: 'flex', alignItems: 'center', width: '100%', gap: 12 }}>
                      <Tag color={idx === 0 ? 'blue' : idx < 3 ? 'cyan' : 'default'} style={{ minWidth: 24, textAlign: 'center' }}>
                        {idx + 1}
                      </Tag>
                      <span
                        style={{
                          flex: 1,
                          color: 'var(--text-primary)',
                          fontSize: 13,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                        title={item.question}
                      >
                        {item.question}
                      </span>
                      <Tag style={{ marginRight: 0 }}>{item.count} 次</Tag>
                    </div>
                  </List.Item>
                )}
              />
            )}
          </Card>
        </Col>
        <Col xs={24} md={12}>
          <Card
            title="图谱节点分布"
            extra={<span style={styles.cardExtra}>按 label 聚合 · 排除 Document 节点</span>}
          >
            {graphLabelData.length === 0 ? (
              <Empty description="暂无图谱数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <Pie
                data={graphLabelData}
                angleField="count"
                colorField="label"
                radius={0.85}
                innerRadius={0.5}
                height={260}
                theme={chartTheme}
                legend={{ position: 'right', itemName: { style: { fontSize: 11 } } }}
                label={{
                  text: 'count',
                  style: { fontSize: 11, fontWeight: 500 },
                }}
                scale={{ type: 'ordinal' }}
              />
            )}
          </Card>
        </Col>
      </Row>

      {/* Row 4: 文档概览 (16) + FAQ 分类环图 (8) */}
      <Row gutter={[16, 16]}>
        <Col xs={24} md={16}>
          <Card
            title="文档概览"
            extra={<span style={styles.cardExtra}>{data.kpi.doc_count} 个文档</span>}
          >
            <Row gutter={[16, 16]}>
              <Col xs={24} sm={8}>
                <div style={styles.subTitle}>按格式</div>
                {data.doc_types.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="—" />
                ) : (
                  <Bar
                    data={data.doc_types}
                    xField="count"
                    yField="type"
                    height={180}
                    theme={chartTheme}
                    sort={{ reverse: true, by: 'x' }}
                    axis={{
                      x: { labelFontSize: 10 },
                      y: { labelFontSize: 11, labelAutoRotate: false },
                    }}
                  />
                )}
              </Col>
              <Col xs={24} sm={16}>
                <div style={styles.subTitle}>最近导入</div>
                {data.recent_docs.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="—" />
                ) : (
                  <Table
                    size="small"
                    pagination={false}
                    dataSource={data.recent_docs.map((d) => ({ key: d.id, ...d }))}
                    columns={[
                      {
                        title: '名称',
                        dataIndex: 'name',
                        ellipsis: true,
                        render: (n: string) => (
                          <span style={{ color: 'var(--text-primary)' }}>{n}</span>
                        ),
                      },
                      {
                        title: '格式',
                        dataIndex: 'type',
                        width: 64,
                        render: (t: string) => <Tag>{t}</Tag>,
                      },
                      {
                        title: '分片',
                        dataIndex: 'chunk_count',
                        width: 64,
                        align: 'right',
                      },
                      {
                        title: '状态',
                        dataIndex: 'status',
                        width: 72,
                        render: (s: string) => (
                          <Tag color={s === 'ok' ? 'green' : s === 'processing' ? 'blue' : 'red'}>
                            {s}
                          </Tag>
                        ),
                      },
                      {
                        title: '导入时间',
                        dataIndex: 'created_at',
                        width: 140,
                        render: (t: string) => (
                          <span style={{ color: 'var(--text-tertiary)', fontSize: 11 }}>
                            {t ? new Date(t).toLocaleString('zh-CN', { hour12: false }).slice(0, 16) : '—'}
                          </span>
                        ),
                      },
                    ]}
                  />
                )}
              </Col>
            </Row>
          </Card>
        </Col>
        <Col xs={24} md={8}>
          <Card
            title="FAQ 分类分布"
            extra={<span style={styles.cardExtra}>ChromaDB metadata 聚合</span>}
          >
            {faqData.length === 0 ? (
              <Empty description="暂无 FAQ 数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <Pie
                data={faqData}
                angleField="count"
                colorField="category"
                radius={0.85}
                innerRadius={0.5}
                height={260}
                theme={chartTheme}
                legend={{
                  position: 'bottom',
                  itemName: { style: { fontSize: 11 } },
                }}
                label={{
                  text: 'count',
                  style: { fontSize: 11 },
                }}
              />
            )}
          </Card>
        </Col>
      </Row>
    </div>
  )
}

// 保留 BarChartOutlined 引用以避免 import 警告 (后续可拓展更多指标)
void BarChartOutlined

// ============================================================
// 样式 (CSS 变量优先, 不引外部 CSS)
// ============================================================
const styles: Record<string, React.CSSProperties> = {
  page: {
    padding: '20px 24px',
    overflow: 'auto',
    height: '100%',
    background: 'var(--bg-app)',
  },
  header: {
    display: 'flex',
    alignItems: 'flex-end',
    justifyContent: 'space-between',
    marginBottom: 20,
  },
  title: {
    margin: 0,
    fontSize: 20,
    fontWeight: 600,
    color: 'var(--text-primary)',
    letterSpacing: '-0.01em',
  },
  subtitle: {
    fontSize: 12,
    color: 'var(--text-tertiary)',
    marginTop: 4,
    display: 'block',
  },
  kpiTitle: {
    fontSize: 12,
    color: 'var(--text-secondary)',
    fontWeight: 500,
  },
  cardExtra: {
    fontSize: 11,
    color: 'var(--text-tertiary)',
  },
  subTitle: {
    fontSize: 12,
    fontWeight: 600,
    color: 'var(--text-secondary)',
    marginBottom: 8,
    letterSpacing: 0.2,
  },
  center: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    height: '100%',
  },
}
