/**
 * DashboardView.tsx — 首页大盘 (Linear/Raycast 风格)
 *
 * 7 个模块, 不对称栅格 (避免均质卡片网格):
 *   Row 1 (KPI 行)           : 4 个 KPI 单元
 *   Row 2 (趋势 + 关键词)    : 趋势折线(16) + 关键词条形(8)
 *   Row 3 (高频 + 图谱)      : 高频问题(12) + 图谱 label 环图(12)
 *   Row 4 (文档 + FAQ)       : 文档概览(16) + FAQ 分类环图(8)
 *   Row 5 (LLM 成本账目)     : 按节点聚合的成本表(24) —— 见 LlmCostPanel
 *   Row 6 (引用质量)         : 引用合规率 / 幻觉引用率(24) —— 见 CitationQualityPanel
 *
 * ⭐ 2026-12-09 视觉重构 · 批次 3b: **区块不再套卡片壳** —— 13 处 antd <Card>
 *   换成 `<section>` + `.fe-panel-head`(标题行 + 一条发丝边); KPI 换成
 *   `.kpi-cell`(只留顶发丝边)。层级靠标题字重 / 发丝边 / 留白, 不靠盒子。
 *   ⚠️ 连带: KPI 的交错入场动效一并删掉 (`.kpi-row .kpi-card` 四档 delay
 *   与 reduced-motion 关停块随之从 tokens.css 消失)。
 *
 * ⚠️ Row 5 与前四行不是一类东西: 前四行是**业务资产**(慢变),
 *   Row 5 是**工程账目**(每次对话都在变)。但它放在同一个页面是有意的 ——
 *   "问答量涨了"和"账单涨了"必须能并排看到, 否则成本优化就没有抓手。
 *   Row 6 同理: 引用合规率是**内容质量**的工程账目, 与业务量并排才看得出
 *   "量涨了但质量掉了吗"。
 *
 * 浅色主题: G2 图表传**自定义浅色 theme 对象**, 分类色板走自家 token
 *   (CHART_PALETTE) —— 此前用的是 G2 内置 theme="dark" 的调色板, 那是
 *   和产品语义无关的一套颜色, 于是"大盘看起来和全站不是一套"。
 *   G2 走 canvas, 解析不了 CSS var(), 所以色值经 cssToken() 运行时读一次。
 */

import { useChartTheme } from './employeesTokens'
import { docStatusTone } from '../theme/semantic'
import SemanticTag from './SemanticTag'
import { useEffect, useState, useCallback, useMemo } from 'react'
import {
  Row,
  Col,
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
import LlmCostPanel from './LlmCostPanel'
import CitationQualityPanel from './CitationQualityPanel'
import { LABEL_NAMES } from './graphLabels'
// ⭐ 批次 8-T: 「取不到」与「零」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'

/**
 * G2 图表主题 —— 分类色板受自家 token 管。
 *
 * ⚠️ G2 v5 的 theme 接受主题配置对象: type 决定明暗基底, colors 决定
 *   分类色阶。两者都由我们给, 不再吃 G2 内置调色板。
 * ⚠️ background 必须显式给 'transparent' —— G2 默认会铺一层白底, 而图表
 *   现在**直接坐在画布上** (2026-12-09 批次 3b 去掉了卡片壳), 铺白底会变成
 *   一块与画布不同色的突兀白板。
 * ⭐ 2026-10-26 双主题: 主题对象在组件内按当前 mode memo —— 同一 mode
 *   内引用稳定 (G2 不会当成"配置变了"重画), mode 变化时产出新引用
 *   (canvas 读不到 CSS var, 必须整份换新才能跟随主题)。
 */

/**
 * 环形图内圈数字的标注函数 —— 只给**占比够大**的扇区标数字。
 *
 * ⚠️ 为什么不全标 (2026-10-21 浅色迁移时修):
 *   小扇区的数字会互相叠字 —— 实测"图谱节点分布"环图顶部把
 *   "23" "4" "8" 三个数字糊成一团, **叠字比没数字更糟**。
 *   门槛取最大值的 6%: 低于它的扇区不标, 数据仍在 tooltip 与图例里。
 */
function countLabeler(rows: { count: number }[]): (d: { count: number }) => string {
  const max = Math.max(1, ...rows.map((r) => r.count))
  const threshold = max * 0.06
  return (d) => (d.count >= threshold ? String(d.count) : '')
}

export default function DashboardView() {
  const [data, setData] = useState<DashboardStats | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  // 浅色单主题: 不再有 isDark 分支, 图表配色走 CHART_THEME + token 色板
  const { message } = AntApp.useApp()

  // ⭐ 双主题 canvas 色板: 订阅 theme store, mode 变化时产出新引用
  //   (同一 mode 内引用稳定, G2 不重画)。见文件头注释。
  const { mode: chartMode, palette: chartPalette, accent: chartAccent } = useChartTheme()
  const CHART_THEME = useMemo(
    () => ({
      type: (chartMode === 'dark' ? 'dark' : 'light') as 'dark' | 'light',
      colors: chartPalette,
      background: 'transparent',
    }),
    [chartMode, chartPalette]
  )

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

  // ⚠️ 这里原来还有一个 `window.addEventListener('dashboard:refresh', ...)` ——
  //   2026-10-29 双模块 IA 重塑删掉 TopBar 后**没有任何派发方**了,
  //   监听方却还留着 ⇒ 一个只进不出的通道, 读代码的人会以为"刷新能从外部触发"。
  //   刷新按钮在本组件内 (onClick={fetchData}) ⇒ 删掉监听即完整。

  /**
   * G2 图表主题 —— 见文件上方模块级 CHART_THEME。
   */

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

  // ⭐⭐ 批次 8-T: Neo4j / ChromaDB 取不到时后端返回空与 0 ——
  //   「图谱是空的」与「图谱取不到」在界面上完全一样。
  //   ⇒ 走共享判定, 降级时显示「取不到」而不是「暂无图谱数据」。
  const graphPhase = fetchPhase({ degraded: data?.graph_degraded === true })
  const faqPhase = fetchPhase({ degraded: data?.faq_degraded === true })
  const graphDegraded = graphPhase === 'degraded'
  const faqDegraded = faqPhase === 'degraded'

  // 环形图内圈数字的显示门槛 (见 CHART_THEME 上方注释):
  // 占比太小的扇区标数字会互相叠字, 叠字比没数字更糟 —— 干脆不标,
  // 数据仍在 tooltip 与图例里。
  const graphCountLabel = countLabeler(graphLabelData)
  const faqCountLabel = countLabeler(faqData)

  // ============================================================
  // Loading 骨架
  // ============================================================
  if (loading && !data) {
    return (
      <div className="dash-page">
        <Row gutter={[16, 16]} className="fe-row-gap">
          {[0, 1, 2, 3].map((i) => (
            <Col span={6} key={i}>
              <div className="kpi-cell">
                <Skeleton active paragraph={{ rows: 1 }} />
              </div>
            </Col>
          ))}
        </Row>
        <Row gutter={[16, 16]}>
          <Col span={16}>
            <Skeleton active paragraph={{ rows: 4 }} />
          </Col>
          <Col span={8}>
            <Skeleton active paragraph={{ rows: 4 }} />
          </Col>
        </Row>
      </div>
    )
  }

  if (error && !data) {
    return (
      <div className="dash-center">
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
    <div className="dash-page">
      <div className="dash-header">
        <div>
          <h2 className="dash-title">知识库总览</h2>
          <span className="dash-subtitle">
            {/* ⭐ 窗口天数读后端 (2026-10-30 批次 8-L) —— 写死"30 天"是第二份
                真相源, 后端窗口一改界面就在撒谎。 */}
            资产数据 + 全员提问热点 · 近 {data.window_days} 天滚动窗口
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

      {/* Row 1: 4 个 KPI 单元 (批次 3b: 去卡片壳 —— 只留顶发丝边 + 留白) */}
      <Row gutter={[16, 16]} className="fe-row-gap">
        <Col xs={12} sm={12} md={6}>
          <div className="kpi-cell">
            <Statistic
              title={
                <span className="dash-kpi-title">
                  <FileTextOutlined className="fe-icon-gap" />
                  文档总数
                </span>
              }
              value={data.kpi.doc_count}
              valueStyle={{ fontSize: 'var(--text-stat)', fontWeight: 600, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums' }}
            />
          </div>
        </Col>
        <Col xs={12} sm={12} md={6}>
          <div className="kpi-cell">
            <Statistic
              title={
                <span className="dash-kpi-title">
                  <PartitionOutlined className="fe-icon-gap" />
                  知识分片
                </span>
              }
              value={data.kpi.chunk_count}
              valueStyle={{ fontSize: 'var(--text-stat)', fontWeight: 600, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums' }}
            />
          </div>
        </Col>
        <Col xs={12} sm={12} md={6}>
          <div className="kpi-cell">
            <Statistic
              title={
                <span className="dash-kpi-title">
                  <AppstoreOutlined className="fe-icon-gap" />
                  图谱节点 · 关系
                </span>
              }
              value={graphDegraded ? '—' : data.kpi.node_count}
              suffix={
                <span className="workforce-kpi-relation-suffix">
                  · {graphDegraded ? '—' : data.kpi.relation_count}
                </span>
              }
              valueStyle={{ fontSize: 'var(--text-stat)', fontWeight: 600, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums' }}
            />
          </div>
        </Col>
        <Col xs={12} sm={12} md={6}>
          <div className="kpi-cell">
            <Statistic
              title={
                <span className="dash-kpi-title">
                  <MessageOutlined className="fe-icon-gap" />
                  会话 · 提问
                </span>
              }
              value={data.kpi.conversation_count}
              suffix={
                <span className="workforce-kpi-relation-suffix">
                  {/* ⭐ 提问数是**近 window_days 天**的, 会话数是累计的 ——
                      两者范围不同, 所以必须标出来 (2026-10-30 批次 8-L)。 */}
                  · {data.kpi.question_count} (近 {data.window_days} 天)
                </span>
              }
              valueStyle={{ fontSize: 'var(--text-stat)', fontWeight: 600, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', fontVariantNumeric: 'tabular-nums' }}
            />
          </div>
        </Col>
      </Row>

      {/* Row 2: 趋势 (16) + 关键词条形 (8) */}
      <Row gutter={[16, 16]} className="fe-row-gap">
        <Col xs={24} md={16}>
          <section>
            <header className="fe-panel-head">
              <h3 className="fe-panel-title">{`近 ${data.window_days} 天提问趋势`}</h3>
              <span className="dash-card-extra">每日用户提问量</span>
            </header>
            {trendData.length === 0 || trendData.every((d) => d.count === 0) ? (
              <Empty description="暂无提问数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <Line
                data={trendData}
                xField="date"
                yField="count"
                height={260}
                theme={CHART_THEME}
                smooth
                point={{
                  size: 3,
                  shape: 'circle',
                  style: { fill: chartAccent.accent, stroke: chartAccent.accent },
                }}
                // ⭐ 不用 colorField="count" (2026-10-21 浅色迁移时修):
                //   把**数值字段**当颜色字段, G2 会为每个不同的 count 建一条
                //   series, 于是图上多出一条灰色渐变色带(颜色标尺的图例),
                //   折线本身还被拆成一段段。实测截图: 折线图左上角压着一条
                //   灰条 + 一个游离的蓝点 —— 浅色纸面上它不像渐变, 像渲染故障。
                //   趋势图本来就不需要"按值上色", 单色实线才读得清。
                // ⚠️ 这两条是**图形属性**(stroke / lineWidth), 不是 CSS ——
                //   AntV 把它画进 canvas/SVG, 收进样式层会画不出来。
                //   ⇒ 只能留内联; 守卫 inlineStyleBudget.test.ts 登记了这条例外。
                style={{ stroke: chartAccent.accent, lineWidth: 2 }}
                axis={{
                  x: { labelFontSize: 11 },
                  y: { labelFontSize: 11 },
                }}
                tooltip={{ showTitle: true }}
              />
            )}
          </section>
        </Col>
        <Col xs={24} md={8}>
          <section>
            <header className="fe-panel-head">
              <h3 className="fe-panel-title">{`近 ${data.window_days} 天提问热点 · Top 10`}</h3>
              <span className="dash-card-extra">
                {/* ⭐ 采样上限 5000 条 (防全表扫描)。被截断时**必须说清楚** ——
                    否则读者以为"近 N 天所有提问"都被统计了。 */}
                jieba 关键词聚合
                {data.hot_truncated
                  ? ` · 已按最近 ${data.hot_sampled} 条采样（共 ${data.window_question_count} 条）`
                  : ''}
              </span>
            </header>
            {keywordData.length === 0 ? (
              <Empty description="暂无热点数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <Bar
                data={keywordData}
                // ⭐ G2 v5 的规范写法: x=类目, y=数值 (2026-10-21 浅色迁移时修)。
                //   原写法是 xField="count" / yField="keyword", 而 G2 v5 的
                //   **类型推断**会把两个字段分派到"类目轴/数值轴"两个槽位,
                //   与传入的通道名不是一回事 —— 结果是:
                //     · 条是横的(长度=count), 值轴却在左边、类目轴在下面
                //     · 关键词被画了**两遍**: 一遍在底部轴上, 一遍作为条末标签
                //       直接压在条形上, 蓝底蓝字根本读不出来
                //   规范写法 + transpose 坐标系 = 条与轴终于是一套坐标系。
                xField="keyword"
                yField="count"
                coordinate={{ transform: [{ type: 'transpose' }] }}
                height={260}
                theme={CHART_THEME}
                sort={{ reverse: true, by: 'y' }}
                // ⭐ 不设 scale.color: 没有颜色字段时, 色阶 range 会被摊到
                //   每根条上, 于是每根条一个色 —— 看着像"多序列", 其实没意义。
                //   单色 (主题默认 accent) 才读得出"这是同一个指标"。
                // ⭐ 不设 label: 类目已经在左侧轴上了, 再标一遍就是压条。
                axis={{
                  x: { labelFontSize: 11 },
                  y: { labelFontSize: 10 },
                }}
              />
            )}
          </section>
        </Col>
      </Row>

      {/* Row 3: 高频问题 (12) + 图谱 label 环图 (12) */}
      <Row gutter={[16, 16]} className="fe-row-gap">
        <Col xs={24} md={12}>
          <section>
            <header className="fe-panel-head">
              <h3 className="fe-panel-title">{`近 ${data.window_days} 天高频问题 · Top 5`}</h3>
              <span className="dash-card-extra">
                {/* ⭐ 这里原来写「归一化去重 · N 次提问」, 而那个 N 是
                    **Top 5 各自次数之和** —— 读起来像"提问总数", 其实只是
                    前 5 名占用的次数。同屏 KPI 的 question_count 才是总数
                    (2026-10-30 批次 8-L)。⇒ 改成如实说明"前 5 名占用"。 */}
                前 5 名占用 {data.hot_questions.reduce((s, x) => s + x.count, 0)} 次提问
              </span>
            </header>
            {data.hot_questions.length === 0 ? (
              <Empty description="暂无提问数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <List
                size="small"
                dataSource={data.hot_questions}
                renderItem={(item, idx) => (
                  <List.Item className="fe-list-row">
                    <div className="workforce-ranking-row">
                      {/* 排名徽标: 前三名加权, 色值统一走语义 token */}
                      <SemanticTag
                        tone={idx === 0 ? 'var(--brand-text)' : idx < 3 ? 'var(--accent-cyan)' : 'var(--text-tertiary)'}
                        className="fe-tag-num"
                      >
                        {idx + 1}
                      </SemanticTag>
                      <span
                        className="workforce-dashboard-row"
                        title={item.question}
                      >
                        {item.question}
                      </span>
                      <Tag className="fe-tag-narrow">{item.count} 次</Tag>
                    </div>
                  </List.Item>
                )}
              />
            )}
          </section>
        </Col>
        <Col xs={24} md={12}>
          <section>
            <header className="fe-panel-head">
              <h3 className="fe-panel-title">图谱节点分布</h3>
              <span className="dash-card-extra">按 label 聚合 · 排除 Document 节点</span>
            </header>
            {graphDegraded ? (
              // ⭐⭐ 批次 8-T: Neo4j 不可用时后端返回 0 节点 0 关系 ——
              //   「图谱是空的」与「图谱取不到」在界面上完全一样。
              <FetchNotice phase="degraded" compact />
            ) : graphLabelData.length === 0 ? (
              <Empty description="暂无图谱数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <Pie
                data={graphLabelData}
                angleField="count"
                colorField="label"
                radius={0.85}
                innerRadius={0.5}
                height={260}
                theme={CHART_THEME}
                legend={{ position: 'right', itemName: { style: { fontSize: 11 } } }}
                label={{
                  text: graphCountLabel,
                  style: { fontSize: 11, fontWeight: 500 },
                }}
                // ⚠️ 色板必须**显式**给 range:
                //   只写 scale={{ type: 'ordinal' }} 会顶掉主题色板, 环图用回
                //   G2 内置 category10(亮橙/亮粉那套) —— 与全站冷色系不是一家;
                //   而 theme.colors 也不一定落到 color scale 上, 实测照样是
                //   内置色板。唯一稳的做法: 直接把 range 给它。
                scale={{ color: { range: chartPalette } }}
              />
            )}
          </section>
        </Col>
      </Row>

      {/* Row 4: 文档概览 (16) + FAQ 分类环图 (8) */}
      <Row gutter={[16, 16]} className="fe-row-gap">
        <Col xs={24} md={16}>
          <section>
            <header className="fe-panel-head">
              <h3 className="fe-panel-title">文档概览</h3>
              <span className="dash-card-extra">
                {/* ⭐ 数的是**当前用户可见**的全部文档 (与文档管理页同一集合,
                    2026-10-30 批次 8-L) —— 含导入失败/导入中的那些:
                    它们确实在知识库里(文档页列着它们, 带状态徽标),
                    把它们从"总数"里抠掉会让大盘与文档页留下两个同名不同义的
                    「文档总数」, 而且失败会在「按状态」分布里彻底隐身。 */}
                {data.kpi.doc_count} 份文档
              </span>
            </header>
            <Row gutter={[16, 16]}>
              <Col xs={24} sm={8}>
                <div className="dash-section-title">按格式</div>
                {data.doc_types.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="—" />
                ) : (
                  <Bar
                    data={data.doc_types}
                    // 同"提问热点": G2 v5 规范写法 (x=类目, y=数值) + transpose 坐标系
                    xField="type"
                    yField="count"
                    coordinate={{ transform: [{ type: 'transpose' }] }}
                    height={180}
                    theme={CHART_THEME}
                    sort={{ reverse: true, by: 'y' }}
                    axis={{
                      x: { labelFontSize: 11 },
                      y: { labelFontSize: 10 },
                    }}
                  />
                )}
              </Col>
              <Col xs={24} sm={16}>
                <div className="dash-section-title">最近导入</div>
                {data.recent_docs.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="—" />
                ) : (
                  <Table
                    size="small"
                    pagination={false}
                    dataSource={data.recent_docs.map((d) => ({ key: d.id, ...d }))}
                    // ⭐ 批次 8-T: 必须显式接管空态 (外层已判空, 这里兜底防漏)。
                    locale={{ emptyText: '—' }}
                    columns={[
                      {
                        title: '名称',
                        dataIndex: 'name',
                        ellipsis: true,
                        render: (n: string) => (
                          <span className="workforce-dashboard-node-name">{n}</span>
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
                          <SemanticTag tone={docStatusTone(s)}>{s}</SemanticTag>
                        ),
                      },
                      {
                        title: '导入时间',
                        dataIndex: 'created_at',
                        width: 140,
                        render: (t: string) => (
                          <span className="workforce-dashboard-updated-at">
                            {t ? new Date(t).toLocaleString('zh-CN', { hour12: false }).slice(0, 16) : '—'}
                          </span>
                        ),
                      },
                    ]}
                  />
                )}
              </Col>
            </Row>
          </section>
        </Col>
        <Col xs={24} md={8}>
          <section>
            <header className="fe-panel-head">
              <h3 className="fe-panel-title">FAQ 分类分布</h3>
              <span className="dash-card-extra">ChromaDB metadata 聚合</span>
            </header>
            {faqDegraded ? (
              // ⭐ 批次 8-T: 同款 —— ChromaDB 取不到时返回 []。
              <FetchNotice phase="degraded" compact />
            ) : faqData.length === 0 ? (
              <Empty description="暂无 FAQ 数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <Pie
                data={faqData}
                angleField="count"
                colorField="category"
                radius={0.85}
                innerRadius={0.5}
                height={260}
                theme={CHART_THEME}
                legend={{
                  position: 'bottom',
                  itemName: { style: { fontSize: 11 } },
                }}
                label={{
                  text: faqCountLabel,
                  style: { fontSize: 11 },
                }}
                scale={{ color: { range: chartPalette } }}
              />
            )}
          </section>
        </Col>
      </Row>

      {/* Row 5: LLM 成本账目 (24) — 回答"钱烧在哪儿了" */}
      <Row gutter={[16, 16]}>
        <Col xs={24}>
          <LlmCostPanel />
        </Col>
      </Row>

      {/* Row 6: 引用质量 (24) — 回答"答案里的 [n] 有多少是真的" */}
      <Row gutter={[16, 16]} className="fe-row-gap-top">
        <Col xs={24}>
          <CitationQualityPanel />
        </Col>
      </Row>
    </div>
  )
}

// 保留 BarChartOutlined 引用以避免 import 警告 (后续可拓展更多指标)
void BarChartOutlined

// ⚠️ 图表配置里残留的 fontSize: 11 数字是**有意保留**的: G2 走 canvas,
//    fontSize 必须是数字, CSS var() 字符串解析不了 (同 CHART_ACCENT 的取舍)。

// ============================================================
// 样式 (CSS 变量优先, 不引外部 CSS)
// ============================================================
