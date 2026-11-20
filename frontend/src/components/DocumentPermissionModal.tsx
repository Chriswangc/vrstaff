/**
 * ============================================================
 * DocumentPermissionModal.tsx — 文档权限编辑弹窗
 * ============================================================
 *
 * ⭐ 为什么单独抽出来:
 *   2026-10-29 双模块 IA 重塑后, 文档管理有**两个入口**:
 *     · 左栏「文档管理」→ 抽屉里的总表 (DocumentManager)
 *     · 左栏某份文档  → 抽屉里的单文档详情 (DocumentDetailPanel)
 *   两者都要"编辑权限"。如果各写一份, 两处 UI 会各自漂移
 *   (与 OfficeEmployeeDrawer 文件头同款纪律: 完整流水不许搬出第二份实现)。
 *
 * ⭐ 权限链的语义 (后端 4 级校验) 在这里只**呈现**, 不改:
 *   status → security_level → is_public → read_deny_user
 *   "访问范围预览"实时把这条链的结果翻译成人话, 让人在保存前就看清后果。
 */

import { useEffect, useMemo, useState } from 'react'
import { App as AntApp, Button, Input, Modal, Select, Space, Switch } from 'antd'
import { updateDocumentPermissions, type ImportedDocument } from '../api/documents'
import { listTeams, type AdminTeam } from '../api/admin'

interface Props {
  doc: ImportedDocument | null
  open: boolean
  onClose: () => void
  /** 保存成功回调 (调用方负责刷新列表) */
  onSaved?: () => void
}

export default function DocumentPermissionModal({ doc, open, onClose, onSaved }: Props) {
  const { message } = AntApp.useApp()
  const [isPublic, setIsPublic] = useState(true)
  const [security, setSecurity] = useState<'public' | 'internal' | 'confidential'>('public')
  const [status, setStatus] = useState<'draft' | 'published' | 'archived'>('published')
  const [deny, setDeny] = useState<string>('')
  const [team, setTeam] = useState<string>('')
  const [teams, setTeams] = useState<AdminTeam[]>([])
  /**
   * ⭐⭐ 8-W: 团队列表**取不到**与**没有团队**是两件事。
   *   listTeams() 打的是 /api/admin/teams —— 非 admin 会拿到 403。
   *   此前是 `.catch(() => {})` ⇒ 403 被吞成一个**空下拉**,
   *   用户分不清"下拉空了"是"公司没有团队"还是"我没权限看"。
   *   ⇒ 失败时**记下原因**, 下拉禁用 + 显式提示, 且**不写 team_id**
   *     (后端语义: team_id 缺席 = 不改; team_id='' = 400)。
   */
  const [teamsError, setTeamsError] = useState<string | null>(null)
  const [teamsLoading, setTeamsLoading] = useState(false)
  const [saving, setSaving] = useState(false)

  // 打开时把文档的当前权限灌进表单 (缺省即"公开 + public + published + 空黑名单")
  useEffect(() => {
    if (!doc || !open) return
    setIsPublic(!!doc.is_public)
    setSecurity((doc.security_level as any) || 'public')
    setStatus((doc.doc_status as any) || 'published')
    // ⭐⭐ 8-W: **不预选** 'team_default'。
    //   预选 = 用户什么都没干, 保存时却把文档归属**静默改写**成默认团队
    //   (后端 team_id 缺席 = 不改, 写上去 = 改)。⇒ 缺省就是"不选"。
    setTeam(doc.team_id || '')
    try {
      const arr = doc.read_deny_user ? JSON.parse(doc.read_deny_user) : []
      setDeny(Array.isArray(arr) ? arr.join(', ') : '')
    } catch {
      setDeny('')
    }
  }, [doc, open])

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setTeamsLoading(true)
    setTeamsError(null)
    listTeams()
      .then((res) => {
        if (cancelled) return
        setTeams(res.teams)
      })
      .catch((e: any) => {
        // ⚠️⚠️ 8-W: 失败**不许**被吞成空列表 —— 空列表会被读成"没有团队"。
        if (cancelled) return
        setTeams([])
        setTeamsError(e?.message || '取不到团队列表')
      })
      .finally(() => {
        if (!cancelled) setTeamsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [open])

  /** 重置默认权限 (公开 + public 密级 + published 状态 + 空黑名单) */
  const resetToDefault = () => {
    setIsPublic(true)
    setSecurity('public')
    setStatus('published')
    setDeny('')
  }

  /**
   * 计算最终访问范围预览 (按 4 级权限校验链)。
   * 返回"哪些角色/用户能看/不能看"的纯文本说明。
   */
  const accessPreview = (): { visibleTo: string[]; hiddenFrom: string[] } => {
    const visibleTo: string[] = []
    const hiddenFrom: string[] = []

    if (status === 'draft') hiddenFrom.push('除作者 + admin 外所有用户')
    else if (status === 'archived') hiddenFrom.push('除 admin 外所有用户 (不进检索)')

    if (security === 'internal') hiddenFrom.push('无 doc:read:internal 权限的用户 (默认仅 editor/admin)')
    else if (security === 'confidential') hiddenFrom.push('无 doc:read:confidential 权限的用户 (仅 admin)')

    if (!isPublic) hiddenFrom.push('非同团队 + 非作者用户')
    else visibleTo.push('所有认证用户 (前提是密级+状态允许)')

    const denyList = deny.split(',').map((s) => s.trim()).filter(Boolean)
    if (denyList.length > 0) hiddenFrom.unshift(`黑名单用户: ${denyList.join(', ')}`)

    if (visibleTo.length === 0 && hiddenFrom.length === 0) visibleTo.push('所有认证用户 (默认)')
    return { visibleTo, hiddenFrom }
  }

  const save = async () => {
    if (!doc) return
    setSaving(true)
    try {
      // ⭐⭐ 8-W: 用户没选团队 ⇒ **不传** team_id。
      //   后端语义 (app/api/documents.py 的 PUT permissions): team_id 缺席 ⇒ 不改;
      //   team_id='' ⇒ 400。⇒ 空串不能传, 预选的 'team_default' 更不能传 ——
      //   那会把文档归属**静默改写**成默认团队, 而用户根本没选过。
      const patch: Parameters<typeof updateDocumentPermissions>[1] = {
        is_public: isPublic,
        security_level: security,
        doc_status: status,
        read_deny_user: deny.split(',').map((s) => s.trim()).filter(Boolean),
      }
      if (team) patch.team_id = team
      await updateDocumentPermissions(doc.id, patch)
      message.success('权限已更新')
      onSaved?.()
      onClose()
    } catch (e: any) {
      message.error(e.message || '更新失败')
    } finally {
      setSaving(false)
    }
  }

  const { visibleTo, hiddenFrom } = accessPreview()

  /**
   * ⭐ 8-W: 当前归属若不在列表里 (团队被删了, 或列表取不到),
   *   也要**看得见** —— 否则下拉一片空白, 用户以为这份文档没有团队归属。
   */
  const teamOptions = useMemo(() => {
    const opts = teams.map((t) => ({ value: t.id, label: t.name }))
    if (team && !opts.some((o) => o.value === team)) {
      opts.unshift({ value: team, label: `${team}（当前归属）` })
    }
    return opts
  }, [teams, team])

  return (
    <Modal
      title={doc ? `编辑权限 — ${doc.name}` : '编辑权限'}
      open={open}
      onCancel={onClose}
      width={620}
      destroyOnHidden
      footer={[
        <Button key="reset" onClick={resetToDefault} disabled={saving}>
          重置默认
        </Button>,
        <Button key="cancel" onClick={onClose} disabled={saving}>
          取消
        </Button>,
        <Button key="ok" type="primary" loading={saving} onClick={save}>
          保存
        </Button>,
      ]}
    >
      <div className="docperm-col docperm-col--d-flex-fd-col-g-14">
        {/* 1. 可见性 (公开/私密) */}
        <div>
          <div className="docperm-box docperm-box--mb-6-c-secondary-fs-base-fw-500">
            1. 可见性 (is_public)
          </div>
          <Space>
            <Switch
              checked={isPublic}
              onChange={setIsPublic}
              checkedChildren="公开"
              unCheckedChildren="私密"
            />
            <span className="docperm-text docperm-text--c-muted-fs-12">
              {isPublic ? '所有认证用户可见' : '仅同团队 / 作者可见'}
            </span>
          </Space>
        </div>

        {/* 1.5 团队归属 */}
        <div>
          <div className="docperm-box docperm-box--mb-6-c-secondary-fs-base-fw-500">
            1.5 团队归属 (team_id)
          </div>
          <Select
            value={team}
            onChange={setTeam}
            className="fe-control-full"
            placeholder={teamsError ? '团队列表取不到' : '选择团队'}
            // ⚠️ 8-W: 取不到团队列表时**禁用**下拉 —— 让一个"必然选不出结果"
            //   的控件继续可点, 用户只会反复试。
            disabled={teamsError != null || teamsLoading}
            options={teamOptions}
          />
          {teamsError ? (
            <div className="docperm-box-c--c-danger-fs-xs-mt-4">
              取不到团队列表（{teamsError}）—— 暂不能改团队归属；保存时**不会**动它。
            </div>
          ) : (
            <div className="docperm-box-c docperm-box-c--c-muted-fs-xs-mt-4">
              非公开文档仅同团队成员可见. 转移团队可改变文档归属.
              {teamsLoading ? ' 正在取团队列表…' : ''}
            </div>
          )}
        </div>

        {/* 2. 密级 */}
        <div>
          <div className="docperm-box docperm-box--mb-6-c-secondary-fs-base-fw-500">
            2. 密级 (security_level)
          </div>
          <Select
            value={security}
            onChange={setSecurity}
            className="fe-control-full"
            placeholder="选择密级"
            options={[
              { value: 'public', label: '公开 (public) — 所有用户可读' },
              { value: 'internal', label: '内部 (internal) — 需要 doc:read:internal 权限 (editor/admin)' },
              { value: 'confidential', label: '机密 (confidential) — 需要 doc:read:confidential 权限 (仅 admin)' },
            ]}
          />
          <div className="docperm-box-c docperm-box-c--c-muted-fs-xs-mt-4">
            密级与用户角色绑定: viewer 仅能读 public; editor 可读 public+internal; admin 可读全部
          </div>
        </div>

        {/* 3. 文档状态 */}
        <div>
          <div className="docperm-box docperm-box--mb-6-c-secondary-fs-base-fw-500">
            3. 文档状态 (doc_status)
          </div>
          <Select
            value={status}
            onChange={setStatus}
            className="fe-control-full"
            placeholder="选择状态"
            options={[
              { value: 'draft', label: '草稿 (draft) — 仅作者 + admin 可见' },
              { value: 'published', label: '已发布 (published) — 按权限规则可见' },
              { value: 'archived', label: '已归档 (archived) — 不进检索, 仅 admin 可查' },
            ]}
          />
        </div>

        {/* 4. 黑名单 */}
        <div>
          <div className="docperm-box docperm-box--mb-6-c-secondary-fs-base-fw-500">
            4. 黑名单 user_id (read_deny_user)
          </div>
          <Input
            value={deny}
            onChange={(e) => setDeny(e.target.value)}
            placeholder="例如 user_abc123, user_def456"
            allowClear
          />
          <div className="docperm-box-c docperm-box-c--c-muted-fs-xs-mt-4">
            黑名单优先级最高, 即使公开/同团队也被拒绝
          </div>
        </div>

        {/* 5. 访问范围实时预览 */}
        <div
          className="docperm-box-p docperm-box-p--p-12-bg-bg-hover-br-radius-lg-bd-1px-solid-var-b-1kheq5"
        >
          <div className="docperm-box-fs docperm-box-fs--fs-sm-fw-600-c-secondary-mb-6">
            访问范围预览
          </div>
          {visibleTo.length > 0 && (
            <div className="docperm-box-fs-2 docperm-box-fs-2--fs-sm-c-success-mb-4">
              可见: {visibleTo.join(' / ')}
            </div>
          )}
          {hiddenFrom.length > 0 && (
            <div className="docperm-text-fs docperm-text-fs--fs-sm-c-danger">
              不可见: {hiddenFrom.join(' / ')}
            </div>
          )}
        </div>
      </div>
    </Modal>
  )
}
