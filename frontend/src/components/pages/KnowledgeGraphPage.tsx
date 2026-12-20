/** 知识图谱页：页面模板承载 G6 画布与节点详情。 */

import GraphView from '../GraphView'
import { AppPageHeader, PageContainer, Panel } from '../ui'

export default function KnowledgeGraphPage() {
  return (
    <PageContainer>
      <AppPageHeader
        title="知识图谱"
        description="查看产品、功能、策略与文档之间的关系。图例可点击筛选，点击节点查看属性与关联节点。"
      />
      <Panel className="knowledge-graph-page-panel">
        <GraphView />
      </Panel>
    </PageContainer>
  )
}
