/**
 * LoginPage.tsx — 登录 + 首登强制改密
 * 对应规约: specs/auth-permissions-spec.md 第 5.1 节
 *
 * 设计思路:
 * 1. 简洁居中卡片, Linear 风格 (与主界面一致)
 * 2. must_change_password=true 时显示改密表单 (旧密码 = 初始密码)
 * 3. 错误提示在卡片下方, 不阻塞输入
 */
import { useState, FormEvent } from 'react'
import { Input, Button, Form, Typography, Alert, Space } from 'antd'
import { LockOutlined, UserOutlined } from '@ant-design/icons'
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
    <div
      style={{
        // dvh 而非 vh: 移动端地址栏收展时 100vh 会高出一截导致跳动
        minHeight: '100dvh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'var(--bg-app)',
      }}
    >
      <div
        style={{
          width: 380,
          padding: '40px 32px',
          background: 'var(--bg-canvas)',
          border: '1px solid var(--border-default)',
          borderRadius: 'var(--radius-lg)',
          /* 卡片零投影 (与全站"层级靠明度"纪律一致) —— 登录卡不是浮层,
             发丝边 + 明度差足够把它从画布上托起来 */
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 20 }}>
          {/* V 字品牌标记 (放大版)
              ⚠️ 此前是"实心品牌色圆角方块 + 白色 V"。暗色吸光黑体系下, 实心
                 品牌色块是全屏唯一的高饱和面, 与"表面一律哑光零辉光"的
                 锐利预算直接冲突 —— 改为纯描边, 与 LeftNav 品牌标同源。 */}
          <svg width="52" height="52" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg">
            <path
              d="M8 7 L8 21 L14 16 L20 21 L20 7"
              stroke="var(--brand-text)"
              strokeWidth="2.4"
              fill="none"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </div>
        <Title level={3} style={{ color: 'var(--text-primary)', textAlign: 'center', marginBottom: 4, letterSpacing: '-0.01em' }}>
          VRstaff
        </Title>
        <Text style={{ color: 'var(--text-secondary)', display: 'block', textAlign: 'center', marginBottom: 28, fontSize: 13 }}>
          {mustChangePassword ? '首次登录 — 请修改密码' : '知识驱动 · 智能问答 · 权限管控'}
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
            style={{ marginBottom: 16 }}
          />
        )}

        {!mustChangePassword ? (
          <form onSubmit={handleLogin}>
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Form.Item style={{ marginBottom: 0 }}>
                <Input
                  prefix={<UserOutlined />}
                  placeholder="用户名"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  size="large"
                  autoFocus
                  autoComplete="username"
                />
              </Form.Item>
              <Form.Item style={{ marginBottom: 0 }}>
                <Input.Password
                  prefix={<LockOutlined />}
                  placeholder="密码"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  size="large"
                  autoComplete="current-password"
                />
              </Form.Item>
              <Button
                type="primary"
                htmlType="submit"
                loading={submitting || loading}
                size="large"
                block
              >
                登录
              </Button>
            </Space>
          </form>
        ) : (
          <form onSubmit={handleChangePassword}>
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Form.Item style={{ marginBottom: 0 }}>
                <Input.Password
                  prefix={<LockOutlined />}
                  placeholder="初始密码 (管理员给您的)"
                  value={oldPwd}
                  onChange={(e) => setOldPwd(e.target.value)}
                  size="large"
                  autoFocus
                />
              </Form.Item>
              <Form.Item style={{ marginBottom: 0 }}>
                <Input.Password
                  prefix={<LockOutlined />}
                  placeholder="新密码 (至少 6 个字符)"
                  value={newPwd}
                  onChange={(e) => setNewPwd(e.target.value)}
                  size="large"
                />
              </Form.Item>
              <Button
                type="primary"
                htmlType="submit"
                loading={submitting}
                size="large"
                block
              >
                修改密码并登录
              </Button>
            </Space>
          </form>
        )}

        <Text style={{ color: 'var(--text-tertiary)', display: 'block', textAlign: 'center', marginTop: 24, fontSize: 12 }}>
          默认管理员账号由系统初始化脚本创建
        </Text>
      </div>
    </div>
  )
}
