/**
 * router/routes.tsx — URL 到页面组件的绑定
 *
 * 路由按页面懒加载；页面元数据（标题、路径、权限）只读 views.ts。
 * 登录守卫在 App.tsx，权限守卫在这里，未匹配路径给 404 兜底。
 */

import { lazy, Suspense } from 'react'
import { Button, Spin } from 'antd'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { viewPath } from '../views'
import { landingPath } from './guards'
import PermissionRoute from './PermissionRoute'

const ChatRetrievalPage = lazy(() => import('../components/pages/ChatRetrievalPage'))
const DocumentManager = lazy(() => import('../components/DocumentManager'))
const DevicesPage = lazy(() => import('../components/pages/DevicesPage'))
const GraphView = lazy(() => import('../components/GraphView'))
const OntologyContractPage = lazy(() => import('../components/pages/OntologyContractPage'))
const AlignmentsPage = lazy(() => import('../components/pages/AlignmentsPage'))
const MechanismPage = lazy(() => import('../components/pages/MechanismPage'))
const DraftImportPage = lazy(() => import('../components/pages/DraftImportPage'))
const OrchestrationPage = lazy(() => import('../components/pages/OrchestrationPage'))
const ObservabilityPage = lazy(() => import('../components/pages/ObservabilityPage'))
const WorkforceView = lazy(() => import('../components/WorkforceView'))
const SettingsPage = lazy(() => import('../components/SettingsPage'))
const ExtensionManager = lazy(() => import('../components/ExtensionManager'))
const AdminPage = lazy(() => import('../components/pages/AdminPage'))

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
        <Route path={viewPath('graph')} element={<GraphView />} />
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
              <WorkforceView initialTab="approvals" />
            </PermissionRoute>
          }
        />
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
            <PermissionRoute view="admin">
              <AdminPage />
            </PermissionRoute>
          }
        />
        <Route
          path="/admin/teams"
          element={
            <PermissionRoute view="admin">
              <AdminPage />
            </PermissionRoute>
          }
        />
        <Route
          path="/admin/roles"
          element={
            <PermissionRoute view="admin">
              <AdminPage />
            </PermissionRoute>
          }
        />
        <Route
          path="/admin/roles/:id"
          element={
            <PermissionRoute view="admin">
              <AdminPage />
            </PermissionRoute>
          }
        />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Suspense>
  )
}
