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
import { BrandLockup } from './BrandMark'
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
          <div className="admin-login-intro">
            <div className="admin-login-brand-row">
              <BrandLockup subtitle="企业运营智能体平台" />
            </div>
            <p className="admin-login-eyebrow">工业设备运维 · 客户经营</p>
            <h1 className="admin-login-title">把运营工作推进到可核验的结果</h1>
            <p className="admin-login-lead">
              VRstaff 将设备、客户、审批与审计放在同一套工作台里。每条建议保留依据，每个写动作经过权限、审批与执行复核。
            </p>
            <ol className="admin-login-principles">
              <li><span>01</span><strong>读得到</strong><small>设备、客户与经营数据按权限汇总</small></li>
              <li><span>02</span><strong>说得清</strong><small>结论附带规则、文档或实时数据来源</small></li>
              <li><span>03</span><strong>做得到</strong><small>写操作进入审批、执行与结果核对</small></li>
            </ol>
          </div>
          <div className="admin-login-card hero-text">
            <div className="admin-login-card-head">
              <span className="admin-login-card-kicker">组织账号</span>
              <Title level={2} className="fe-typo-login-title">登录工作台</Title>
              <Text className="fe-typo-login-text">
                {mustChangePassword
                  ? '首次登录，请先设置自己的密码。'
                  : '登录后查看授权范围内的设备、客户、任务与审批。'}
              </Text>
            </div>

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
                autoInsertSpace={false}
              >
                登录工作台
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
                autoInsertSpace={false}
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
              首次登录请使用管理员提供的初始账号
            </Text>
          </div>
        </div>
      </section>
    </main>
  )
}
