/**
 * VRstaff 前端入口 — React 18 + Ant Design + Zustand
 */

import { createRoot } from 'react-dom/client'
import { ConfigProvider, App as AntApp } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import 'antd/dist/reset.css'
import App from './App'
import './styles/main.css'

const root = createRoot(document.getElementById('root')!)

root.render(
  <ConfigProvider locale={zhCN}>
    {/* AntApp 提供 message/modal 的 Context（子组件用 App.useApp() 获取） */}
    <AntApp>
      <App />
    </AntApp>
  </ConfigProvider>
)