/**
 * LoginPage.tsx — 登录 + 首登强制改密
 * 对应规约: specs/auth-permissions-spec.md 第 5.1 节
 *
 * 设计思路:
 * 1. 左对齐登录卡片 (S5 design-taste: 内容统一一条左基线, 文案不居中;
 *    标题是 <h1>「设备运维工作台」—— 页面要有可见 h1 且写清品类)
 * 2. 每个输入框都配**可见 label** (placeholder 不算标签 —— 读屏与检查器都不认)
 * 3. must_change_password=true 时显示改密表单 (旧密码 = 初始密码)
 * 4. 错误提示在卡片下方, 不阻塞输入
 */
import { useState, FormEvent } from 'react'
import { Input, Button, Typography, Alert, Space } from 'antd'
import { LockOutlined, UserOutlined } from '@ant-design/icons'
import { BrandGlyph } from './BrandMark'
import { useAuthStore } from '../stores/auth'

const { Title, Text } = Typography

export default function LoginPage() {
  const { login, changePassword, mustChangePassword, loading, error, clearError } = useAuthStore()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [oldPwd, setOldPwd] = useState('')
  const [newPwd, setNewPwd] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)

  const handleLogin = async (e: FormEvent) => {
    e.preventDefault()
    setLocalError(null)
    if (!username.trim() || !password) {
      setLocalError('请输入用户名和密码')
      return
    }
    setSubmitting(true)
    try {
      await login(username.trim(), password)
    } catch {
      // error 已写入 store
    } finally {
      setSubmitting(false)
    }
  }

  const handleChangePassword = async (e: FormEvent) => {
    e.preventDefault()
    setLocalError(null)
    if (newPwd.length < 6) {
      setLocalError('新密码至少 6 个字符')
      return
    }
    setSubmitting(true)
    try {
      await changePassword(oldPwd, newPwd)
    } catch (e: any) {
      setLocalError(e.message || '改密失败')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="admin-login-page">
      <section className="admin-login-section" aria-label="登录">
        <div className="wrap admin-login-wrap">
          <div className="admin-login-card hero-text">
        <div className="admin-login-brand-row">
          {/* V 字品牌标记 (放大版) — 唯一出处 BrandMark.tsx。暗色吸光黑体系
             下保持纯描边, 与 LeftNav 品牌标同源。 */}
          <BrandGlyph size={52} />
        </div>
        <Title level={1} className="fe-typo-login-title">
          设备运维工作台
        </Title>
        <Text className="fe-typo-login-text">
          {mustChangePassword
            ? '首次登录 — 请修改密码'
            : 'VRstaff · 4 层工业 AI 架构，查台账、判机理、走审批开检修工单'}
        </Text>

        {(error || localError) && (
          <Alert
            type="error"
            message={error || localError}
            showIcon
            closable
            onClose={() => {
              clearError()
              setLocalError(null)
            }}
            className="fe-alert-gap"
          />
        )}

        {!mustChangePassword ? (
          <form onSubmit={handleLogin}>
            <Space direction="vertical" size="middle" className="fe-control-full">
              <div className="admin-login-field">
                <label htmlFor="login-username" className="admin-login-label">
                  用户名
                </label>
                <Input
                  id="login-username"
                  prefix={<UserOutlined />}
                  placeholder="用户名"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  size="large"
                  autoFocus
                  autoComplete="username"
                />
              </div>
              <div className="admin-login-field">
                <label htmlFor="login-password" className="admin-login-label">
                  密码
                </label>
                <Input.Password
                  id="login-password"
                  prefix={<LockOutlined />}
                  placeholder="密码"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  size="large"
                  autoComplete="current-password"
                />
              </div>
              <Button
                type="primary"
                htmlType="submit"
                loading={submitting || loading}
                size="large"
                block
              >
                登录
              </Button>
              <div role="status" aria-live="polite" className="admin-login-status">
                {submitting || loading ? '正在登录…' : ''}
              </div>
            </Space>
          </form>
        ) : (
          <form onSubmit={handleChangePassword}>
            <Space direction="vertical" size="middle" className="fe-control-full">
              <div className="admin-login-field">
                <label htmlFor="login-old-password" className="admin-login-label">
                  初始密码（管理员给您的）
                </label>
                <Input.Password
                  id="login-old-password"
                  prefix={<LockOutlined />}
                  placeholder="初始密码 (管理员给您的)"
                  value={oldPwd}
                  onChange={(e) => setOldPwd(e.target.value)}
                  size="large"
                  autoFocus
                  autoComplete="current-password"
                />
              </div>
              <div className="admin-login-field">
                <label htmlFor="login-new-password" className="admin-login-label">
                  新密码（至少 6 个字符）
                </label>
                <Input.Password
                  id="login-new-password"
                  prefix={<LockOutlined />}
                  placeholder="新密码 (至少 6 个字符)"
                  value={newPwd}
                  onChange={(e) => setNewPwd(e.target.value)}
                  size="large"
                  autoComplete="new-password"
                />
              </div>
              <Button
                type="primary"
                htmlType="submit"
                loading={submitting}
                size="large"
                block
              >
                修改密码并登录
              </Button>
              <div role="status" aria-live="polite" className="admin-login-status">
                {submitting || loading ? '正在修改密码…' : ''}
              </div>
            </Space>
          </form>
        )}

            <Text className="fe-typo-login-note">
              首次登录请使用系统初始化的管理员账号
            </Text>
          </div>
        </div>
      </section>
    </main>
  )
}
