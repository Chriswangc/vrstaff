/**
 * router/routes.tsx — URL 到页面组件的绑定
 *
 * 路由按页面懒加载；页面元数据（标题、路径、权限）只读 views.ts。
 * 登录守卫在 App.tsx，权限守卫在这里，未匹配路径给 404 兜底。
 */

import { lazy, Suspense } from 'react'
import { Button, Spin } from 'antd'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { ADMIN_TAB_PERMISSIONS, viewPath } from '../views'
import { landingPath } from './guards'
import PermissionRoute from './PermissionRoute'

const ChatRetrievalPage = lazy(() => import('../components/pages/ChatRetrievalPage'))
const WorkspacePage = lazy(() => import('../components/pages/WorkspacePage'))
const LeadsPage = lazy(() => import('../components/pages/CrmPages').then((m) => ({ default: m.LeadsPage })))
const CustomersPage = lazy(() => import('../components/pages/CrmPages').then((m) => ({ default: m.CustomersPage })))
const ContactsPage = lazy(() => import('../components/pages/CrmPages').then((m) => ({ default: m.ContactsPage })))
const ActivitiesPage = lazy(() => import('../components/pages/CrmPages').then((m) => ({ default: m.ActivitiesPage })))
const OpportunitiesPage = lazy(() => import('../components/pages/CrmPages').then((m) => ({ default: m.OpportunitiesPage })))
const CrmTasksPage = lazy(() => import('../components/pages/CrmPages').then((m) => ({ default: m.CrmTasksPage })))
const CrmLifecyclePage = lazy(() => import('../components/pages/CrmPages').then((m) => ({ default: m.CrmLifecyclePage })))
const DocumentManager = lazy(() => import('../components/DocumentManager'))
const DevicesPage = lazy(() => import('../components/pages/DevicesPage'))
const AlarmsPage = lazy(() => import('../components/pages/OpsEquipmentPages').then((m) => ({ default: m.AlarmsPage })))
const WorkOrdersPage = lazy(() => import('../components/pages/OpsEquipmentPages').then((m) => ({ default: m.WorkOrdersPage })))
const KnowledgeGraphPage = lazy(() => import('../components/pages/KnowledgeGraphPage'))
const OntologyContractPage = lazy(() => import('../components/pages/OntologyContractPage'))
const AlignmentsPage = lazy(() => import('../components/pages/AlignmentsPage'))
const MechanismPage = lazy(() => import('../components/pages/MechanismPage'))
const DraftImportPage = lazy(() => import('../components/pages/DraftImportPage'))
const OrchestrationPage = lazy(() => import('../components/pages/OrchestrationPage'))
const ObservabilityPage = lazy(() => import('../components/pages/ObservabilityPage'))
const ApprovalsPage = lazy(() => import('../components/pages/ApprovalsPage'))
const ApprovalDetailPage = lazy(() => import('../components/pages/ApprovalsPage').then((m) => ({ default: m.ApprovalDetailPage })))
const QuotesPage = lazy(() => import('../components/pages/FinancePages').then((m) => ({ default: m.QuotesPage })))
const ContractsPage = lazy(() => import('../components/pages/FinancePages').then((m) => ({ default: m.ContractsPage })))
const PaymentsPage = lazy(() => import('../components/pages/FinancePages').then((m) => ({ default: m.PaymentsPage })))
const ServiceTicketsPage = lazy(() => import('../components/pages/CustomerOpsPages').then((m) => ({ default: m.ServiceTicketsPage })))
const DeliveriesPage = lazy(() => import('../components/pages/CustomerOpsPages').then((m) => ({ default: m.DeliveriesPage })))
const CustomerSuccessPage = lazy(() => import('../components/pages/CustomerOpsPages').then((m) => ({ default: m.CustomerSuccessPage })))
const BusinessOverviewPage = lazy(() => import('../components/pages/AnalyticsPages').then((m) => ({ default: m.BusinessOverviewPage })))
const GraphSyncPage = lazy(() => import('../components/pages/AnalyticsPages').then((m) => ({ default: m.GraphSyncPage })))
const AuditLogsPage = lazy(() => import('../components/pages/ExtraPages').then((m) => ({ default: m.AuditLogsPage })))
const IntelligencePage = lazy(() => import('../components/pages/ExtraPages').then((m) => ({ default: m.IntelligencePage })))
const CrmGraphPage = lazy(() => import('../components/pages/ExtraPages').then((m) => ({ default: m.CrmGraphPage })))
const SettingsPage = lazy(() => import('../components/SettingsPage'))
const ExtensionManager = lazy(() => import('../components/ExtensionManager'))
const AdminPage = lazy(() => import('../components/pages/AdminPage'))
const RoleDetailPage = lazy(() => import('../components/pages/RoleDetailPage'))

function Loading() {
  return (
    <div className="app-route-loading" data-testid="route-loading">
      <Spin />
    </div>
  )
}

function SettingsRoute() {
  const navigate = useNavigate()
  return <SettingsPage onNavigate={(view) => navigate(viewPath(view))} />
}

function NotFound() {
  const navigate = useNavigate()
  return (
    <div className="app-empty-state" data-testid="not-found">
      <div>
        <h2 className="app-empty-hint">页面不存在</h2>
        <Button type="primary" onClick={() => navigate(landingPath())}>
          返回首页
        </Button>
      </div>
    </div>
  )
}

export default function AppRoutes() {
  const location = useLocation()
  return (
    <Suspense fallback={<Loading />}>
      <Routes location={location}>
        <Route path="/" element={<Navigate to={landingPath()} replace />} />
        <Route path={viewPath('workspace')} element={<WorkspacePage />} />
        <Route path={viewPath('crm-leads')} element={<PermissionRoute view="crm-leads"><LeadsPage /></PermissionRoute>} />
        <Route path={viewPath('crm-lifecycle')} element={<PermissionRoute view="crm-lifecycle"><CrmLifecyclePage /></PermissionRoute>} />
        <Route path={viewPath('crm-customers')} element={<PermissionRoute view="crm-customers"><CustomersPage /></PermissionRoute>} />
        <Route path={viewPath('crm-contacts')} element={<PermissionRoute view="crm-contacts"><ContactsPage /></PermissionRoute>} />
        <Route path={viewPath('crm-activities')} element={<PermissionRoute view="crm-activities"><ActivitiesPage /></PermissionRoute>} />
        <Route path={viewPath('crm-opportunities')} element={<PermissionRoute view="crm-opportunities"><OpportunitiesPage /></PermissionRoute>} />
        <Route path={viewPath('crm-tasks')} element={<PermissionRoute view="crm-tasks"><CrmTasksPage /></PermissionRoute>} />
        <Route path={viewPath('chat')} element={<ChatRetrievalPage />} />
        <Route path={viewPath('docs')} element={<DocumentManager />} />
        <Route
          path={viewPath('devices')}
          element={
            <PermissionRoute view="devices">
              <DevicesPage />
            </PermissionRoute>
          }
        />
        <Route path={viewPath('ops-alarms')} element={<PermissionRoute view="ops-alarms"><AlarmsPage /></PermissionRoute>} />
        <Route path={viewPath('ops-work-orders')} element={<PermissionRoute view="ops-work-orders"><WorkOrdersPage /></PermissionRoute>} />
        <Route path={viewPath('graph')} element={<KnowledgeGraphPage />} />
        <Route
          path={viewPath('ontology')}
          element={
            <PermissionRoute view="ontology">
              <OntologyContractPage />
            </PermissionRoute>
          }
        />
        <Route
          path={viewPath('alignments')}
          element={
            <PermissionRoute view="alignments">
              <AlignmentsPage />
            </PermissionRoute>
          }
        />
        <Route
          path={viewPath('mechanism')}
          element={
            <PermissionRoute view="mechanism">
              <MechanismPage />
            </PermissionRoute>
          }
        />
        <Route
          path={viewPath('draft-import')}
          element={
            <PermissionRoute view="draft-import">
              <DraftImportPage />
            </PermissionRoute>
          }
        />
        <Route
          path={viewPath('approvals')}
          element={
            <PermissionRoute view="approvals">
              <ApprovalsPage />
            </PermissionRoute>
          }
        />
        <Route path={viewPath('approvals-initiated')} element={<PermissionRoute view="approvals-initiated"><ApprovalsPage /></PermissionRoute>} />
        <Route path={viewPath('approvals-processed')} element={<PermissionRoute view="approvals-processed"><ApprovalsPage /></PermissionRoute>} />
        <Route path="/approvals/detail/:id" element={<ApprovalDetailPage />} />
        <Route path={viewPath('finance-quotes')} element={<PermissionRoute view="finance-quotes"><QuotesPage /></PermissionRoute>} />
        <Route path={viewPath('finance-contracts')} element={<PermissionRoute view="finance-contracts"><ContractsPage /></PermissionRoute>} />
        <Route path={viewPath('finance-payments')} element={<PermissionRoute view="finance-payments"><PaymentsPage /></PermissionRoute>} />
        <Route path={viewPath('intelligence')} element={<PermissionRoute view="intelligence"><IntelligencePage /></PermissionRoute>} />
        <Route path={viewPath('crm-graph')} element={<PermissionRoute view="crm-graph"><CrmGraphPage /></PermissionRoute>} />
        <Route path={viewPath('business-overview')} element={<PermissionRoute view="business-overview"><BusinessOverviewPage /></PermissionRoute>} />
        <Route path={viewPath('service-tickets')} element={<PermissionRoute view="service-tickets"><ServiceTicketsPage /></PermissionRoute>} />
        <Route path={viewPath('deliveries')} element={<PermissionRoute view="deliveries"><DeliveriesPage /></PermissionRoute>} />
        <Route path={viewPath('customer-success')} element={<PermissionRoute view="customer-success"><CustomerSuccessPage /></PermissionRoute>} />
        <Route path={viewPath('graph-sync')} element={<PermissionRoute view="graph-sync"><GraphSyncPage /></PermissionRoute>} />
        <Route path={viewPath('audit-logs')} element={<PermissionRoute view="audit-logs"><AuditLogsPage /></PermissionRoute>} />
        <Route
          path={viewPath('tasks')}
          element={
            <PermissionRoute view="tasks">
              <OrchestrationPage initialTab="tasks" />
            </PermissionRoute>
          }
        />
        <Route
          path={viewPath('observability')}
          element={
            <PermissionRoute view="observability">
              <ObservabilityPage />
            </PermissionRoute>
          }
        />
        <Route path={viewPath('settings')} element={<SettingsRoute />} />
        <Route path={viewPath('extensions')} element={<ExtensionManager />} />
        <Route
          path="/admin/users"
          element={
            <PermissionRoute view="admin" permission={ADMIN_TAB_PERMISSIONS.users}>
              <AdminPage />
            </PermissionRoute>
          }
        />
        <Route
          path="/admin/teams"
          element={
            <PermissionRoute view="admin" permission={ADMIN_TAB_PERMISSIONS.teams}>
              <AdminPage />
            </PermissionRoute>
          }
        />
        <Route
          path="/admin/roles"
          element={
            <PermissionRoute view="admin" permission={ADMIN_TAB_PERMISSIONS.roles}>
              <AdminPage />
            </PermissionRoute>
          }
        />
        <Route
          path="/admin/roles/:id"
          element={
            <PermissionRoute view="admin" permission={ADMIN_TAB_PERMISSIONS.roles}>
              <RoleDetailPage />
            </PermissionRoute>
          }
        />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Suspense>
  )
}
