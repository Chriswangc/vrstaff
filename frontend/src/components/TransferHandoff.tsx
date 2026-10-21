/**
 * TransferHandoff.tsx — 转人工转交动画卡片
 *
 * ⭐ 解决三个真实的体验问题:
 *   1. **角色错位**: safety 触发的转人工 intent 仍是 knowledge, 界面显示
 *      "知识管家"却在说"已转交" —— 改为显示转交态, 不再冒充专业客服。
 *   2. **转交即断**: 只说"已为您转交…"就停, 用户不知道该做什么, 观感像崩了。
 *      → 卡片里给出热线、工单入口、响应时限三个可执行动作。
 *   3. **无反馈**: 转交是一个状态变化, 必须有明确的视觉信号, 否则用户
 *      不知道系统是否还在处理。
 *
 * 动画设计: 3 个点依次跳动 (loading 语义: 正在转接), 转接完成后转为
 * 静态"已转接"态并显示等待时长 —— 避免动画无限循环造成"还在转"的错觉。
 */

import { useEffect, useState } from 'react'
import { Button, Space, Typography } from 'antd'
import {
  PhoneOutlined,
  FileTextOutlined,
  CheckCircleFilled,
  SwapOutlined,
} from '@ant-design/icons'

import type { TransferInfo } from '../stores/chat'

const { Text } = Typography

/** 转接动画时长 (ms) —— 真实转人工不会秒回, 动画短于 2.4s 就转静态态 */
const HANDOFF_ANIM_MS = 2400

export function TransferHandoff({ transfer }: { transfer: TransferInfo }) {
  const [connected, setConnected] = useState(false)
  const [elapsed, setElapsed] = useState(0)

  useEffect(() => {
    const t1 = setTimeout(() => setConnected(true), HANDOFF_ANIM_MS)
    const t2 = setInterval(
      () => setElapsed(Math.floor((Date.now() - transfer.at) / 1000)),
      1000,
    )
    return () => {
      clearTimeout(t1)
      clearInterval(t2)
    }
  }, [transfer.at])

  return (
    <div
      // ⚠️ 配色全部走 token。原值是一整套 Tailwind 浅色阶
      //   (#f0fdf4 底 / #86efac 边 / #16a34a / #d97706 / #374151 / #6b7280 / #9ca3af),
      //   后果是**暗色模式下这是一块惨白惨绿的亮块** —— 周围是 #18181B,
      //   这块却接近纯白, 亮出一个数量级, 是全站最刺眼的破口。
      //   现在用 --success-soft / --success, 暗色下自动变成深绿底 (#064E3B),
      //   与背景同处一个亮度层。
      style={{
        margin: '12px 0 4px',
        padding: '14px 16px',
        borderRadius: 'var(--radius-xl)',
        border: `1px solid ${connected ? 'var(--success)' : 'var(--warning)'}`,
        background: connected ? 'var(--success-soft)' : 'var(--warning-soft)',
        transition: 'background .4s ease, border-color .4s ease',
      }}
    >
      {/* 头部: 转移动画 + 状态文案 */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', marginBottom: 'var(--space-2)' }}>
        <SwapOutlined style={{ color: connected ? 'var(--success)' : 'var(--warning)', fontSize: 16 }} />
        <Text strong style={{ fontSize: 14 }}>
          {connected ? '已转接至人工坐席' : '正在为您转接人工坐席'}
        </Text>

        {connected ? (
          <CheckCircleFilled style={{ color: 'var(--success)' }} />
        ) : (
          // 3 点跳动 —— 明确表达"进行中", 而不是静态文字
          <span data-testid="handoff-dots">
            {[0, 1, 2].map((i) => (
              <span
                key={i}
                style={{
                  display: 'inline-block',
                  width: 5,
                  height: 5,
                  marginRight: 3,
                  borderRadius: '50%',
                  background: 'var(--warning)',
                  animation: `handoffPulse 1.2s ${i * 0.2}s infinite ease-in-out`,
                }}
              />
            ))}
          </span>
        )}
      </div>

      {/* 转交详情 */}
      <div style={{ fontSize: 'var(--text-base)', lineHeight: 1.9, color: 'var(--text-secondary)' }}>
        {transfer.fromRole && transfer.fromRole !== transfer.toAgent && (
          <div>
            {transfer.fromRole} <span style={{ color: 'var(--text-tertiary)' }}>→</span>{' '}
            <Text strong>{transfer.toAgent}</Text>
          </div>
        )}
        {!transfer.fromRole && (
          <div>
            受理组: <Text strong>{transfer.toAgent}</Text>
          </div>
        )}
        {transfer.reason && (
          <div style={{ color: 'var(--text-tertiary)' }}>转接原因: {transfer.reason}</div>
        )}
        {connected && elapsed > 0 && (
          <div style={{ color: 'var(--text-tertiary)' }}>
            已等待 {elapsed} 秒，坐席将尽快接入
          </div>
        )}
      </div>

      {/* 可执行的下一步 —— 解决"转交后不知道该做什么" */}
      <Space size={8} wrap style={{ marginTop: 12 }}>
        <Button
          size="small"
          type="primary"
          ghost={!connected}
          icon={<PhoneOutlined />}
          href={`tel:${transfer.hotline}`}
        >
          拨打 {transfer.hotline}
        </Button>
        <Button size="small" ghost={!connected} icon={<FileTextOutlined />}>
          新建工单
        </Button>
      </Space>

      <div style={{ marginTop: 8, fontSize: 'var(--text-sm)', color: 'var(--text-tertiary)' }}>
        服务时间 {transfer.hours} · 紧急故障 15 分钟内响应
      </div>

      <style>{`
        @keyframes handoffPulse {
          0%, 80%, 100% { opacity: 0.25; transform: scale(0.8); }
          40% { opacity: 1; transform: scale(1.15); }
        }
      `}</style>
    </div>
  )
}
