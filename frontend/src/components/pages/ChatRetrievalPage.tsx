/**
 * ============================================================
 * ChatRetrievalPage.tsx — 知识库模块的主画布 (对话)
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑 (SPEC §3.2 / US-2)。
 *
 * ⭐⭐ 上一轮这里是**三栏**:
 *   会话历史(280) │ ChatWindow │ 检索配置(264) + 底部可折叠面板
 *   ⇒ 横向要 ~1000px 才放得下, 而会话历史和检索配置**都不是对话**。
 *
 *   本轮 (ChatGPT 桌面端哲学): 中间**永远是对话**。
 *   · 会话历史 → 搬进应用左栏的「会话」组
 *   · 检索配置 → 收进右抽屉, 按需推出 (US-2)
 *   · 底部证据面板 → 撤除; 引用来源本来就在每条回答的 TraceRail 里,
 *     图谱则改走 70vw 宽抽屉 (SPEC §3.4)
 *
 * ⭐ 工具条 (右上角): 页面级按钮没有了, 因为**页头标题条已被撤除** ——
 *   「新建会话」在左栏「会话」组里, 这里只留一个「检索配置」入口。
 */

import ChatWindow from '../ChatWindow'
import { Button, Tooltip } from 'antd'
import { SlidersOutlined } from '@ant-design/icons'
import { useDrawerStore } from '../../stores/drawer'
import { DRAWER_LABELS } from '../../views'

export default function ChatRetrievalPage() {
  const openDrawer = useDrawerStore((s) => s.open)

  return (
    <div className="chatpage-block chatpage-block--d-flex-fd-col-fx-1-mh-0-h-full">
      {/* 画布内工具条 (不是页头 —— 页头标题条已被撤除) */}
      <div className="canvas-toolbar">
        <Tooltip title="五路检索权重 · 权限过滤 · 重排（演示档）">
          <Button
            size="small"
            icon={<SlidersOutlined />}
            data-testid="chat-retrieval-config"
            /* ⭐ 2026-11-19 批次 UX-v3 (PRD F-11): 名字取自注册表
                (views.ts::DRAWER_LABELS) —— 与左栏入口、抽屉标题同一个出处。
                ⚠️ aria-label 也要给: 按钮的文字子节点是**表达式**(不是字面量),
                   静态扫描型守卫 (tests/iconButtonNames.test.ts) 读不到它 ⇒
                   没有 aria-label 的话它会被判成"无名图标按钮"。 */
            aria-label={DRAWER_LABELS['retrieval-config']}
            onClick={() => openDrawer('retrieval-config')}
          >
            {DRAWER_LABELS['retrieval-config']}
          </Button>
        </Tooltip>
      </div>

      {/* 对话本体 —— 滚动区与输入框是兄弟节点 (sticky composer 不变量) */}
      <div className="chatpage-block-ov chatpage-block-ov--fx-1-mh-0-ov-hidden">
        <ChatWindow autoSendPending />
      </div>
    </div>
  )
}
