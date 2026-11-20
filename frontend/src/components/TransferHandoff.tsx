/**
 * TransferHandoff.tsx — 转人工转交动画卡片
 *
 * ⭐ 解决三个真实的体验问题:
 *   1. **角色错位**: safety 触发的转人工 intent 仍是 knowledge, 界面显示
 *      "知识管家"却在说"已转交" —— 改为显示转交态, 不再冒充专业客服。
 *   2. **转交即断**: 只说"已为您转交…"就停, 用户不知道该做什么, 观感像崩了。
 *      → 卡片里给出热线与响应时限两个**真能执行**的动作。
 *      ⚠️ 2026-10-30 批次 8-P: 原本还有第三个"新建工单"按钮, 但它**没有 onClick
 *        也没有 href** ⇒ 死按钮; 且后端 profile 承诺的【拓展】页压根没有新建工单
 *        ⇒ 整条承诺链是断的 ⇒ 已删掉(界面不许许诺做不到的事)。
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
  CheckCircleFilled,
  SwapOutlined,
} from '@ant-design/icons'

import type { TransferInfo } from '../stores/chat'
import { cssVars } from '../theme/cssVars'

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
      className="handoff-box handoff-box--m-12px-0-4px-p-14px-16px-br-radius-xl-tr-backgro-9x5l8s fe-bg fe-border" style={cssVars({ '--fe-border': `1px solid ${connected ? 'var(--success)' : 'var(--warning)'}`, '--fe-bg': connected ? 'var(--success-soft)' : 'var(--warning-soft)' })}
    >
      {/* 头部: 转移动画 + 状态文案 */}
      <div className="handoff-block handoff-block--d-flex-ai-center-g-space-2-mb-space-2">
        <SwapOutlined className="fe-icon-swap" style={cssVars({ '--fe-color': connected ? 'var(--success)' : 'var(--warning)' })} />
        <Text strong className="fe-typo-base">
          {connected ? '已转接至人工坐席' : '正在为您转接人工坐席'}
        </Text>

        {connected ? (
          <CheckCircleFilled className="fe-icon-success" />
        ) : (
          // 3 点跳动 —— 明确表达"进行中", 而不是静态文字
          <span data-testid="handoff-dots">
            {[0, 1, 2].map((i) => (
              <span
                key={i}
                className="handoff-block-d handoff-block-d--d-inline-block-w-5-h-5-mr-3-br-50pct-bg-warning fe-animation" style={cssVars({ '--fe-animation': `handoffPulse 1.2s ${i * 0.2}s infinite ease-in-out` })}
              />
            ))}
          </span>
        )}
      </div>

      {/* 转交详情 */}
      <div className="handoff-text handoff-text--fs-base-lh-1d9-c-secondary">
        {transfer.fromRole && transfer.fromRole !== transfer.toAgent && (
          <div>
            {transfer.fromRole} <span className="handoff-text-c handoff-text-c--c-muted">→</span>{' '}
            <Text strong>{transfer.toAgent}</Text>
          </div>
        )}
        {!transfer.fromRole && (
          <div>
            受理组: <Text strong>{transfer.toAgent}</Text>
          </div>
        )}
        {transfer.reason && (
          <div className="handoff-text-c handoff-text-c--c-muted">转接原因: {transfer.reason}</div>
        )}
        {connected && elapsed > 0 && (
          <div className="handoff-text-c handoff-text-c--c-muted">
            已等待 {elapsed} 秒，坐席将尽快接入
          </div>
        )}
      </div>

      {/* 可执行的下一步 —— 解决"转交后不知道该做什么"
        ⭐ 2026-10-30 批次 8-P: 原来的「新建工单」按钮**没有 onClick 也没有 href**
          ⇒ 是个**死按钮**(点了什么都不会发生), 而后端 profile 的 next_steps
          还承诺"或在【拓展】页新建工单" —— 而那一页**只有「添加扩展源」**,
          压根没有新建工单 ⇒ 承诺链两处都断。
          ⇒ 按钮删掉(界面不许许诺做不到的事); profile 文案改成**无条件为真**的下一步。 */}
      <Space size={8} wrap className="fe-space-gap">
        <Button
          size="small"
          type="primary"
          ghost={!connected}
          icon={<PhoneOutlined />}
          href={`tel:${transfer.hotline}`}
        >
          拨打 {transfer.hotline}
        </Button>
      </Space>

      {/* ⭐ 响应时限来自后端(sla_text), 前端**不写死**(2026-10-30 批次 8-P):
          此前这里是第三份副本("紧急故障 15 分钟内响应"), 改 profile 只会改到一半。
          拿不到就不显示这一句 —— 显示一句后端没承诺的话, 比不显示更糟。 */}
      <div className="handoff-box-mt handoff-box-mt--mt-8-fs-sm-c-muted">
        服务时间 {transfer.hours}
        {transfer.slaText ? ` · ${transfer.slaText}` : ''}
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
