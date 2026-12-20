/**
 * ============================================================
 * AppDrawer.tsx — 全局右侧抽屉 (唯一的详情载体)
 * ============================================================
 *
 * ⭐ 抽屉是**全局唯一**的: 整个应用只有一个 <AppDrawer/>, 挂在 App 根部。
 *   内容按 drawer store 的 kind 切换 —— "此刻开着哪个抽屉" 只有**一个**真相源。
 *
 * ⭐ 宽度按 kind 走 DRAWER_WIDTHS: 图谱 70vw (G6 画布), 设备详情 760px
 *   (要放得下测点时序图), 文档 560px, 配置与通知 320px。
 *
 * ⭐ 2026-12-16 S5: 删除 employee (虚拟办公室) 与 ontology-detail (旧 AO 术语)
 *   两个 kind；新增 device (设备台账详情：拓扑/测点时序/状态/关联工单/告警)。
 */

import { lazy, Suspense } from 'react'
import { Drawer, Spin } from 'antd'
import { useDrawerStore, DRAWER_WIDTHS } from '../stores/drawer'
import { DRAWER_LABELS } from '../views'
import DocumentDetailPanel from './DocumentDetailPanel'
import GraphDrawer from './GraphDrawer'
import RetrievalConfigDrawer from './RetrievalConfigDrawer'
import NotificationDrawer from './NotificationDrawer'
import DeviceDetailBody from './DeviceDetailBody'
import { useDrawerEscape } from '../hooks/useDrawerEscape'

const DocumentManager = lazy(() => import('./DocumentManager'))

/**
 * 抽屉标题 —— 按种类给一句"这是什么的详情"。
 * 名字**只从 views.ts 读** (DRAWER_LABELS)，不在别处抄第二份。
 */
const TITLES: Record<string, string> = DRAWER_LABELS

export default function AppDrawer() {
  const kind = useDrawerStore((s) => s.kind)
  const payload = useDrawerStore((s) => s.payload)
  const close = useDrawerStore((s) => s.close)

  // ⭐ 关闭抽屉时**不卸载** <Drawer>，而是把 open 置 false（保留滑出动画）。
  const width = kind ? DRAWER_WIDTHS[kind] : DRAWER_WIDTHS.notification

  // ⭐ ESC 兜底 —— 非模态面板 autoFocus={false}，焦点不在抽屉里就收不到 ESC。
  useDrawerEscape(!!kind, close)

  return (
    <>
      <Drawer
        open={!!kind}
        onClose={close}
        width={width}
        destroyOnHidden
        title={kind ? (TITLES[kind] ?? '') : ''}
        data-testid={kind ? `app-drawer-${kind}` : 'app-drawer-closed'}
        /* ⭐ 遮罩不挡导航：非模态右侧面板（false），左栏照样能点。 */
        mask={false}
        /* ⭐ 不抢焦点：避免 rc-drawer 的 Tab 哨兵把键盘焦点困在抽屉里。 */
        autoFocus={false}
      >
        {kind === 'document' &&
          (payload.docId ? (
            <DocumentDetailPanel docId={payload.docId} />
          ) : (
            /* 总表档: 上传 + 全量表格 + 权限/删除动作 (表格组件自带) */
            <Suspense
              fallback={
                <div className="app-route-loading">
                  <Spin />
                </div>
              }
            >
              <DocumentManager />
            </Suspense>
          ))}

        {kind === 'graph' && <GraphDrawer />}
        {kind === 'retrieval-config' && <RetrievalConfigDrawer />}
        {kind === 'notification' && <NotificationDrawer />}
        {kind === 'device' && <DeviceDetailBody assetNo={payload.assetNo ?? ''} />}
      </Drawer>
    </>
  )
}
