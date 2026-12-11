/**
 * ============================================================
 * AppDrawer.tsx — 全局右侧抽屉 (唯一的详情载体)
 * ============================================================
 *
 * 2026-10-29 双模块 IA 重塑 (SPEC §3.4 / US-2 / US-3 / US-4)。
 *
 * ⭐ 抽屉是**全局唯一**的: 整个应用只有一个 <AppDrawer/>, 挂在 App 根部。
 *   内容按 drawer store 的 kind 切换。于是:
 *   · "此刻开着哪个抽屉" 只有**一个**真相源 (stores/drawer.ts)
 *   · 任何画布都能开抽屉, 不必各自实现一套
 *   · 详情永远是**右侧抽屉**, 不跳独立页面 (US-2 / US-3)
 *
 * ⭐ 宽度按 kind 走 DRAWER_WIDTHS: 图谱要 70vw (G6 画布塞不进窄抽屉),
 *   员工详情 480px, 文档 560px, 配置与通知 320px。
 */

import { Drawer } from 'antd'
import { useDrawerStore, DRAWER_WIDTHS } from '../stores/drawer'
import { DRAWER_LABELS } from '../views'
import DocumentDetailPanel from './DocumentDetailPanel'
import DocumentManager from './DocumentManager'
import GraphDrawer from './GraphDrawer'
import RetrievalConfigDrawer from './RetrievalConfigDrawer'
import NotificationDrawer from './NotificationDrawer'
import { OfficeEmployeeDetailBody } from './OfficeEmployeeDrawer'
import OntologyDetailBody from './OntologyDetailBody'
import { useOfficeStore } from '../stores/office'
import { useNavigationStore } from '../stores/navigation'
import { useDrawerEscape } from '../hooks/useDrawerEscape'
import { useEffect, useMemo } from 'react'

/**
 * 抽屉标题 —— 按种类给一句"这是什么的详情"。
 *
 * ⭐⭐ 2026-11-19 批次 UX-v3 (PRD F-11): 名字**只从 views.ts 读**
 *   (DRAWER_LABELS) —— 此前这里自己抄了一份「全局配置」, 左栏抄了另一份,
 *   对话工具条又叫「检索配置」⇒ 同一个目的地三个名字。
 *   ⇒ 现在三处共用一个出处: 改一处, 三处一起改。
 */
const TITLES: Record<string, string> = DRAWER_LABELS

export default function AppDrawer() {
  const kind = useDrawerStore((s) => s.kind)
  const payload = useDrawerStore((s) => s.payload)
  const close = useDrawerStore((s) => s.close)

  // 员工详情抽屉: 数据来自 office store (/api/office/{id}),
  // 而"开着没有"由本抽屉统一管 —— 两处各管一半就会出现两个真相源。
  const officeEmployees = useOfficeStore((s) => s.employees)
  const officeDetail = useOfficeStore((s) => s.detail)
  const loadingDetail = useOfficeStore((s) => s.loadingDetail)
  const detailError = useOfficeStore((s) => s.detailError)
  const selectEmployee = useOfficeStore((s) => s.selectEmployee)

  const nameOf = useMemo(() => {
    const map = new Map(officeEmployees.map((e) => [e.employee_id, e.display_name]))
    return (id: string) => map.get(id) ?? id
  }, [officeEmployees])

  // 打开员工抽屉 → 拉详情。关闭 → 清空 (避免下次打开闪一下上一个人的数据)。
  useEffect(() => {
    if (kind === 'employee' && payload.employeeId) {
      void selectEmployee(payload.employeeId)
    }
    if (kind === null) {
      void selectEmployee(null)
    }
  }, [kind, payload.employeeId, selectEmployee])

  // ⭐ 员工详情底部的「进入工作台」会跳到该员工的工作台 ⇒ 抽屉必须让位。
  //   否则工作台被一个还开着的详情抽屉盖住 —— 而抽屉现在是**非模态**的,
  //   它不会自己消失, 只能靠这一步关掉。
  const pendingView = useNavigationStore((s) => s.pendingView)
  useEffect(() => {
    if (pendingView === 'workspace') close()
  }, [pendingView, close])

  // ⭐⭐⭐ 8-W: 关闭抽屉时**不卸载** <Drawer>，而是把 open 置 false。
  //   此前是 `if (!kind) return null` —— 整个抽屉被**直接卸载**
  //   ⇒ rc-motion 的 leave 阶段**从未执行** ⇒ 点 X / 按 ESC 时抽屉是
  //   "瞬间消失"，没有滑出动画。
  //   而 e2e 早就知道抽屉是"滑入"的 (ant-drawer-panel-motion-right)
  //   ⇒ 产品本来就有这一对动效，卸载把 leave 那一半吃掉了。
  //   ⚠️ 关闭期间抽屉仍在 DOM 里（滑出动画中）⇒ 宽度/标题/载荷要有兜底。
  //   ⚠️ antd 的 destroyOnHidden 会映射到 rc-drawer 的 destroyOnClose
  //   ⇒ 动画结束后 DOM 仍被移除 ⇒ "没有抽屉时页面上没有抽屉"那条性质不变。
  const width = kind ? DRAWER_WIDTHS[kind] : DRAWER_WIDTHS.notification

  // ⭐⭐⭐ 8-W: ESC 兜底 —— 我们故意 `autoFocus={false}`（非模态面板不该抢
  //   用户的位置），而 rc-drawer 的 ESC 只挂在**面板**的 onKeyDown 上
  //   ⇒ 焦点不在抽屉里就收不到 ESC ⇒ 必须自己兜住，否则 ESC 关不掉抽屉。
  //   ⭐ 这是 8-W 引入的回归，由浏览器级回归在 extensions.spec.ts 上当场抓到。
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
        /**
         * ⭐⭐ **遮罩不挡导航** (2026-10-29 双模块 IA 重塑实测修的坑)。
         *
         * 默认的 antd Drawer 带一层全屏遮罩 (mask), 它会**拦掉**左栏的点击 ——
         * 于是"打开文档抽屉 → 想切到虚拟员工模块"这条路直接被堵死,
         * 用户必须先关抽屉。
         * 而本轮 IA 的全部意义就是"把重复的导航面收敛成一条, 让切换变便宜"。
         * 一个遮罩就能把它堵回去, 那这条收敛就白做了。
         *
         * ChatGPT 桌面端的做法正是**非模态右侧面板**: 面板开着, 左栏照样能点。
         * ⇒ mask={false}。关闭靠右上角 X 或 ESC (antd 默认 keyboard=true)。
         *
         * ⭐⭐⭐ 8-W: 这条规则**由代码统一守**, 不再只活在注释里 ——
         *   frontend/tests/drawerFamily.test.tsx 会扫**全仓每一个** <Drawer>
         *   外壳, 少一个 mask={false} 就红 (新增外壳时同样会红)。
         */
        mask={false}
        /**
         * ⭐⭐ 8-W: **不抢焦点**。
         *   rc-drawer 默认 autoFocus=true ⇒ 抽屉一打开, 焦点就被拽进抽屉。
         *   而 rc-drawer 在抽屉内放了两个可聚焦哨兵, Tab 走到尾哨兵就弹回头哨兵
         *   (DrawerPopup.js 的 onPanelKeyDown) ⇒ **Tab 在抽屉里循环, 出不来**。
         *   焦点被抢进抽屉, 正是这个陷阱会咬人的**前提**。
         *   ⇒ 非模态面板不该抢走用户的位置 ⇒ autoFocus={false}。
         *
         * ⚠️ 已知边界(库层约束, 本批**修不了**):
         *   rc-drawer 把 `aria-modal="true"` 与哨兵陷阱**硬编码**在
         *   DrawerPanel/DrawerPopup 里, antd 层**没有** prop 可关
         *   ⇒ 读屏软件仍会播报"对话框"(把本应可交互的左栏说成不可用)。
         *   ⇒ 记为已知边界, 不假装覆盖 (见 8-W 报告 §「没有守卫覆盖的维度」)。
         */
        autoFocus={false}
      >
        {kind === 'document' &&
          (payload.docId ? (
            <DocumentDetailPanel docId={payload.docId} />
          ) : (
            /* 总表档: 上传 + 全量表格 + 权限/删除动作 (表格组件自带) */
            <DocumentManager />
          ))}

        {kind === 'graph' && <GraphDrawer />}
        {kind === 'retrieval-config' && <RetrievalConfigDrawer />}
        {kind === 'notification' && <NotificationDrawer />}

        {/* ⭐ 本体详情: 同样**只用正文** (外壳已由本 Drawer 提供) ——
            再套一层就是嵌套抽屉 (内容跑到 portal 里, 外层看起来是空的)。 */}
        {kind === 'ontology-detail' && payload.ontologyTermId && (
          <OntologyDetailBody termId={payload.ontologyTermId} />
        )}

        {/* ⭐ 只用**正文**, 不用带外壳的 OfficeEmployeeDrawer ——
            外壳已由本 Drawer 提供, 再套一层就是嵌套抽屉 (内容跑到
            portal 去了, 外层看起来是空的)。见 OfficeEmployeeDetailBody 的注释。 */}
        {kind === 'employee' && (
          <OfficeEmployeeDetailBody
            detail={officeDetail}
            loading={loadingDetail}
            error={detailError}
            nameOf={nameOf}
            onRetry={() => {
              if (payload.employeeId) void selectEmployee(payload.employeeId)
            }}
          />
        )}
      </Drawer>
    </>
  )
}
