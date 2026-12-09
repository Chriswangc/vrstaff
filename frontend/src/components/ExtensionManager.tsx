/**
 * ExtensionManager.tsx — 拓展管理（**只读清单**）
 *
 * ⭐ 切片 2 · 2d（规约决策 49 / 65 / 80）：
 *   · 列表 = **包里声明的 server**（后端给的就是包的内容）；
 *   · 每行显示四件事：server / **绑定岗位** / **风险档** / **探活结果**；
 *   · **没有**新建 / 修改 / 删除入口 —— 要改绑定，改清单一行再重启。
 *     （留着写按钮 = 假开关：点了改的是页面上的一份假状态。）
 *   · 唯一还在的动作是**检测**（只读探活：tools/list，不发副作用）。
 */

import { useState, useEffect, useCallback } from 'react'
import {
  Table,
  Button,
  Space,
  Tooltip,
  App as AntApp,
  Drawer,
} from 'antd'
import {
  ApiOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
} from '@ant-design/icons'
import { useExtensionsStore } from '../stores/extensions'
import type { ExtensionItem, ExtensionTestResult } from '../api/extensions'
import { presentExtensionStatus, presentExtensionRisk } from './extensionStatus'
import SemanticTag from './SemanticTag'
// ⭐ 批次 8-T: 「取不到」与「没有」是两件事 —— 判定收在共享层 (规则只写一处)。
import { fetchPhase } from './fetchState'
import FetchNotice from './FetchNotice'
import { useDrawerEscape } from '../hooks/useDrawerEscape'

export default function ExtensionManager() {
  const { message } = AntApp.useApp()
  const store = useExtensionsStore()

  // 检测结果 Drawer
  const [testResult, setTestResult] = useState<{
    ext: ExtensionItem
    data: ExtensionTestResult
  } | null>(null)

  useEffect(() => {
    store.load()
  }, [])

  // ⭐⭐⭐ 8-W: ESC 兜底 —— 因为检测结果抽屉用了 `autoFocus={false}`,
  //   焦点不在面板里 ⇒ rc-drawer 自己的 ESC 处理器收不到按键
  //   ⇒ 必须由本 hook 在 document 上兜, 否则**ESC 关不掉这个抽屉**。
  //   ⚠️ 这条不是假设: 8-W 第一轮浏览器级回归就在 extensions.spec.ts 上红了一次
  //   (点「检测」→ 抽屉列出工具 → 按 ESC → 抽屉还在)。
  const closeTestDrawer = useCallback(() => setTestResult(null), [])
  useDrawerEscape(!!testResult, closeTestDrawer)

  // ⭐ 批次 8-T: 拓展清单取不到 ⇒ 显示「取不到」, 不显示空表。
  const extensionPhase = fetchPhase({
    loading: store.loading,
    error: store.error,
    count: store.extensions.length,
  })

  const handleTest = async (ext: ExtensionItem) => {
    const res = await store.test(ext.id)
    setTestResult({ ext, data: res })
    // ⚠️ 文案必须跟**结论**走, 不能一律说"返回 N 条结果":
    //   探活只回答"通不通 + 有哪些工具" —— 硬套"返回 N 条结果"
    //   就变成了另一句谎话。
    if (res.ok) {
      const tools = res.tools?.length
      message.success(
        tools ? `检测通过, 发现 ${tools} 个工具` : '检测通过',
      )
    } else {
      message.error(res.error || res.detail || '检测失败')
    }
  }

  const columns = [
    {
      title: '名称',
      dataIndex: 'name',
      key: 'name',
      render: (name: string, r: ExtensionItem) => (
        <Space direction="vertical" size={0}>
          <Space>
            <strong>{name}</strong>
            {r.builtin && (
              <SemanticTag tone="var(--brand-text)" className="fe-tag-flush" variant="dot">
                内置
              </SemanticTag>
            )}
          </Space>
          {r.description && (
            <span className="admin-extension-subtitle">{r.description}</span>
          )}
        </Space>
      ),
    },
    {
      title: '绑定岗位',
      dataIndex: 'bound_roles',
      key: 'bound_roles',
      width: 180,
      // ⭐ 决策 49: 「谁绑了它」必须显示出来 —— 没绑任何岗位的 server
      //   在对话里**谁也调不到**（主管可用全部，员工只看自己声明过的）。
      render: (roles: string[]) =>
        roles && roles.length ? (
          <Space size={4} wrap>
            {roles.map((role) => (
              <SemanticTag key={role} tone="var(--accent-cyan)" className="fe-tag-flush" variant="dot">
                {role}
              </SemanticTag>
            ))}
          </Space>
        ) : (
          <span className="admin-extension-subtitle">未绑定岗位</span>
        ),
    },
    {
      title: '风险档',
      dataIndex: 'risk',
      key: 'risk',
      width: 140,
      // ⭐ 风险档是 **server 级**、且只有一份（ActionBus 读的就是它）。
      render: (risk: string) => {
        const p = presentExtensionRisk(risk)
        return (
          <Tooltip title={p.hint}>
            <SemanticTag tone="var(--accent-violet)" className="fe-tag-flush">
              {p.label}
            </SemanticTag>
          </Tooltip>
        )
      },
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      width: 120,
      // ⚠️ 状态列必须显示**真实结论**, 不是"启用了就是运行中"。
      //   映射抽到 extensionStatus.ts(纯函数, 可穷举测试)。
      render: (_s: string, r: ExtensionItem) => {
        const p = presentExtensionStatus(r)
        const icon = p.isError
          ? <CloseCircleOutlined />
          : p.label === '运行中'
            ? <CheckCircleOutlined />
            : undefined
        return (
          <Tooltip title={p.hint}>
            <SemanticTag tone={p.tone} icon={icon}>
              {p.label}
            </SemanticTag>
          </Tooltip>
        )
      },
    },
    {
      title: '操作',
      key: 'action',
      width: 100,
      render: (_: any, r: ExtensionItem) => (
        <Tooltip title="检测（只读探活，不发副作用）">
          <Button
            type="text" size="small" aria-label={`检测 ${r.name}`}
            icon={<ApiOutlined />} onClick={() => handleTest(r)}
          />
        </Tooltip>
      ),
    },
  ]

  return (
    <div className="ext-block">
      <div className="admin-extension-section-head">
        <div>
          <h3 className="admin-extension-title">拓展</h3>
          <div className="admin-extension-subtitle">
            领域包声明的 MCP server · 绑定岗位 / 风险档 / 探活结果
            <br />
            「状态」列显示的是**检测结果** —— 点行内「检测」按钮可更新(只读探测, 不发副作用)
            <br />
            ⭐ 只读清单：要改绑定，改领域包的清单一行再重启
          </div>
        </div>
      </div>

      <Table
        dataSource={store.extensions}
        columns={columns}
        rowKey="id"
        loading={store.loading}
        size="middle"
        pagination={false}
        // ⭐⭐ 批次 8-T: **必须显式声明 emptyText** ——
        //   不声明就落回 antd 默认的「暂无数据」, 于是"取不到"与"真的没配"同形。
        locale={{
          emptyText: (
            <FetchNotice
              phase={extensionPhase}
              error={store.error}
              emptyText="当前领域包没有声明任何 server。"
              onRetry={() => void store.load()}
            />
          ),
        }}
      />

      {/* 检测结果 Drawer */}
      <Drawer
        title={testResult ? `检测结果 — ${testResult.ext.name}` : ''}
        open={!!testResult}
        onClose={closeTestDrawer}
        // ⭐⭐⭐ 8-W: 响应式宽度 —— 窄屏上 560px 固定宽会把抽屉推出视口。
        width="min(560px, 100vw)"
        /**
         * ⭐⭐⭐ 8-W: **非模态** —— 与全局抽屉 AppDrawer 同一条规则。
         *   antd Drawer 默认带全屏遮罩, 它会**拦掉左栏点击** ⇒
         *   "在设置区看检测结果 → 想切模块"这条路被堵死。
         *   ⇒ mask={false}; 规则由 frontend/tests/drawerFamily.test.tsx 统一守。
         */
        mask={false}
        /**
         * ⭐⭐ 8-W: **不抢焦点** —— 与 AppDrawer 同一条规则。
         *   非模态面板不该把用户的位置拽走。规则由 drawerFamily 守卫统一守。
         */
        autoFocus={false}
      >
        {testResult && (
          <div>
            {testResult.data.ok ? (
              <div>
                {/* ⚠️ 结论先行: 说清"到底测出了什么" —— 连通性、可用工具。 */}
                <div className="admin-extension-check-ok">
                  ✓ {testResult.data.detail || '检测通过'}
                </div>
                {!!testResult.data.tools?.length && (
                  <div className="admin-extension-tools-block">
                    <div className="admin-extension-tools-title">可用工具</div>
                    <Space size={4} wrap>
                      {testResult.data.tools.map((t) => (
                        <SemanticTag key={t} tone="var(--accent-violet)" variant="dot">
                          {t}
                        </SemanticTag>
                      ))}
                    </Space>
                  </div>
                )}
              </div>
            ) : (
              <div className="admin-extension-error">
                ✗ {testResult.data.error || testResult.data.detail || '未知错误'}
              </div>
            )}
          </div>
        )}
      </Drawer>
    </div>
  )
}
