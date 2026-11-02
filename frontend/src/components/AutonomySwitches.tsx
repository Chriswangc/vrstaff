/**
 * AutonomySwitches.tsx — 管理页「自主运行开关」区（Super-agent 批次 6）
 *
 * 四个运行时开关 (app_settings KV 表): 看门狗 / Trigger 过滤 / 投机执行 /
 * 上下文预算。改动即时生效(后端 TTL 缓存窗口内, 默认 ≤5s), 不必重启进程。
 *
 * ⭐ 「关闭即回滚」纪律: 任一开关关闭时对应机制行为与未上线逐字一致
 *   (spec §2 逃生舱) —— 文案里必须把这句话告诉管理员, 否则"关了会怎样"
 *   全靠猜。
 */

import { useCallback, useEffect, useState } from 'react'
import { Switch, Table, message } from 'antd'
import FetchNotice from './FetchNotice'
import { fetchPhase } from './fetchState'
import { getSettings, putSetting, type SwitchItem } from '../api/autonomy'

export default function AutonomySwitches() {
  const [items, setItems] = useState<SwitchItem[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [saving, setSaving] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      setItems((await getSettings()).switches)
    } catch (e: unknown) {
      setItems([])
      setLoadError(e instanceof Error ? e.message : '开关列表请求失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  // ⭐ 相位判定走共享层 fetchPhase (消费点登记表钉着; 「取不到」≠「没有」)
  const phase = fetchPhase({ loading, error: loadError })

  const toggle = useCallback(
    async (key: string, value: boolean) => {
      setSaving(key)
      try {
        await putSetting(key, value)
        setItems((prev) => prev.map((it) => (it.key === key ? { ...it, value } : it)))
        message.success(value ? '已开启（≤5s 内生效）' : '已关闭（机制回到与未上线一致的行为）')
      } catch (e: unknown) {
        const msg = e instanceof Error ? e.message : '保存失败'
        message.error(msg)
      } finally {
        setSaving(null)
      }
    },
    [],
  )

  return (
    <div data-testid="autonomy-switches-panel" style={{ padding: '16px 0' }}>
      {phase === 'error' && <FetchNotice phase="error" compact />}
      <Table
        size="small"
        rowKey="key"
        loading={phase === 'loading'}
        pagination={false}
        locale={{ emptyText: phase === 'error' ? '开关列表取不到' : '暂无登记的自主运行开关' }}
        dataSource={items}
        columns={[
          {
            title: '机制',
            dataIndex: 'key',
            width: 180,
            render: (v: string) => <span style={{ fontFamily: 'var(--font-mono, monospace)', fontSize: 12 }}>{v}</span>,
          },
          { title: '说明', dataIndex: 'description' },
          {
            title: '状态',
            dataIndex: 'value',
            width: 120,
            render: (v: boolean, row: SwitchItem) => (
              <Switch
                checked={v}
                loading={saving === row.key}
                onChange={(next) => void toggle(row.key, next)}
                aria-label={`switch-${row.key}`}
              />
            ),
          },
        ]}
      />
    </div>
  )
}
