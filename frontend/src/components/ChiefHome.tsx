/**
 * ============================================================
 * ChiefHome.tsx — 主管 · 首页 (2026-10-26)
 * ============================================================
 *
 * 为什么要有这一页:
 *   点「主管」直接落进一个**空对话框**, 用户面对一个输入框不知道能问什么、
 *   主管能干什么、团队里有谁。首页是主管的**门面**: 先看到身份与能力,
 *   常见问题一键直达(带问题自动发), 团队成员一屏速览, 再进对话。
 *
 * ⭐ 主管不是 EmployeeSpec (见 views.ts 的注释), 所以这页的一切都是
 *   **固定文案 + 已有 store 的数据拼装**, 不新增任何后端字段:
 *   - 常见问题: profile store 的领域建议词(与 chat 空态同源, 不是第二份)
 *   - 团队速览: workforce store 的名册(与名册页同源)
 *   - 快捷入口: 视图注册表里的既有视图
 *
 * 交互契约:
 *   - 「开始对话」/ 常见问题点击 → jumpToChatWithQuestion: 一次原子跳转
 *     (pendingView='chat' + pendingQuestion), chat 视图的 ChatWindow 挂载后
 *     取走并发送 —— 与 jumpToEmployee 同一条"跳转两半"纪律。
 *   - 团队卡片点击 → jumpToEmployee(该员工工作台) —— 找人办事直达。
 * ============================================================
 */

import { useEffect } from 'react'
import { Button } from 'antd'
import { ArrowRightOutlined, MessageOutlined } from '@ant-design/icons'
import { EmployeeAvatar } from './EmployeeAvatar'
import FetchNotice from './FetchNotice'
import { fetchPhase } from './fetchState'
import { useNavigationStore } from '../stores/navigation'
import { useProfileStore } from '../stores/profile'
import { useWorkforceStore } from '../stores/workforce'

/**
 * 主管的能力条 —— 固定**四**件事, 与后端 supervisor 的职责一一对应。
 *
 * ⭐⭐ 2026-11-19 批次 UX-v3 (设计 P0-9): 三条 → **四条**。
 *   能力条与下面的「常见问题」「团队」「快捷入口」四个区块共用**同一个**
 *   列数 token (--card-cols = 4) ⇒ 四行卡宽一致、右缘对齐。
 *   三条时第四格空着 ⇒ 这一行比别行短一截, 右缘对不齐。
 * ⭐ 第四条「过程留痕」是可兑现的: 主管派出去的每一次动作都进
 *   ActionBus 审计流水 (编排页「动作账本」可查) —— 不是许诺。
 */
const CHIEF_ABILITIES = [
  { key: 'dispatch', title: '智能派单', desc: '把问题派给最合适的专业 Agent' },
  { key: 'consult', title: '咨询员工', desc: '向虚拟员工发起咨询, 追问直到答全' },
  { key: 'synthesize', title: '综合作答', desc: '汇总多方答复, 给出完整答案' },
  { key: 'audit', title: '过程留痕', desc: '每一步动作都进审计流水, 事后可追溯' },
] as const

/**
 * 快捷入口 —— 既有视图, 不发明新去处
 *
 * ⭐⭐ 2026-11-19 批次 UX-v3 (设计 P0-9): 三条 → **四条** (补「观测面板」)。
 *   观测是主管的日常动作之一 (派单完要看链路耗时与引用合规),
 *   而且它是**既有视图** ⇒ 不新增 view id, 可达性契约不动。
 */
const QUICK_LINKS = [
  { key: 'tasks', view: 'tasks', label: '任务台', desc: '看任务执行与状态' },
  { key: 'approvals', view: 'approvals', label: '审批中心', desc: '处理待审批动作' },
  { key: 'office', view: 'office', label: '虚拟办公室', desc: '谁在忙、谁在等' },
  { key: 'observability', view: 'observability', label: '观测面板', desc: '看链路耗时与引用合规' },
] as const

function SectionTitle({ children }: { children: React.ReactNode }) {
  return (
    <h2
      className="chief-box chief-box--m-0-0-var-space-3-ff-font-display-fs-base-fw-600-1v590c"
    >
      {children}
    </h2>
  )
}

export default function ChiefHome() {
  const jumpToView = useNavigationStore((s) => s.jumpToView)
  const jumpToEmployee = useNavigationStore((s) => s.jumpToEmployee)
  const jumpToChatWithQuestion = useNavigationStore((s) => s.jumpToChatWithQuestion)

  const welcome = useProfileStore((s) => s.welcome)
  const suggestions = useProfileStore((s) => s.suggestions)
  const fetchProfile = useProfileStore((s) => s.fetchProfile)

  const employees = useWorkforceStore((s) => s.employees)
  const loadingRoster = useWorkforceStore((s) => s.loadingRoster)
  const rosterError = useWorkforceStore((s) => s.rosterError)
  const loadRoster = useWorkforceStore((s) => s.loadRoster)

  // ⭐⭐⭐ 「团队是空的」与「团队取不到」是两件事 (批次 8-Y 实测缺陷)。
  //
  //   以前这里是 `{employees.length > 0 && …}` ⇒ 接口挂了整块**消失**,
  //   页面上既没有「取不到」也没有「没有」⇒ **沉默的失败**:
  //   用户根本不知道有"团队"这一节, 更不知道是接口挂了。
  //   而名册页 (EmployeesRoster) 走共享判定会说「取不到」⇒ 同一份名册、两种口径。
  //
  //   ⇒ 这里也走 fetchPhase (判定只有一处, 见 components/fetchState.ts),
  //     失败时明说「取不到」并给重试; 真的没有才什么都不渲染。
  const rosterPhase = fetchPhase({
    loading: loadingRoster,
    error: rosterError,
    count: employees.length,
  })

  // profile 缺席(接口没到/失败)时也要能进门: 欢迎语有本地兜底,
  // 建议词区为空则不渲染 —— 与名册的降级纪律同款(缺省不猜)。
  useEffect(() => {
    void fetchProfile()
  }, [fetchProfile])

  useEffect(() => {
    if (employees.length === 0) void loadRoster()
  }, [employees.length, loadRoster])

  return (
    <div
      className="chief-block"
      data-testid="chief-home"
    >
      {/* ---------- Hero: 主管身份卡 ---------- */}
      <div
        className="chief-block-d chief-block-d--d-flex-ai-center-g-space-4-p-space-5-bg-bg-subtl-1kq63g"
        data-testid="chief-hero"
      >
        <EmployeeAvatar employeeId="chief" size={64} title="主管" />
        <div className="chief-block-fx chief-block-fx--fx-1-mw-240">
          <h1
            className="chief-box-m chief-box-m--m-0-ff-font-display-fs-text-2xl-fw-600-ls-0d02em-1bwyws"
          >
            {/* ⭐⭐ 标题的兜底只有**角色名**「主管」——
                它不含任何**领域**内容, 换域后依然成立 ⇒ 不是第二真相源
                (先例: chatEmptyState 用 employee.display_name 当标题)。
                ⚠️ 但 **description 不许兜底** (批次 8-Y 实测缺陷):
                原来兜底的是「团队的主管：把您的问题派给最合适的专业 Agent
                或虚拟员工，必要时发起咨询并综合作答。」——
                那是**能力宣称**: profile 接口挂了的时候整条对话链路也不通,
                页面却仍在宣称主管能派单/咨询/综合作答
                ⇒ 「界面不许许诺做不到的事」。
                而且下面**能力条**已经列了同样三条 ⇒ 它本来就是第二份重复宣称。
                D6 的 owner 是 stores/profile.ts:
                「取不到就保持未加载态, 不回退任何本地文案」(见 api/profile.ts)。 */}
            {welcome?.title ?? '主管'}
          </h1>
          {welcome?.description ? (
            <p
              className="chief-box-m-2 chief-box-m-2--m-var-space-2-0-0-fs-sm-c-secondary-lh-1d6"
            >
              {welcome.description}
            </p>
          ) : null}
        </div>
        <Button
          type="primary"
          size="large"
          icon={<MessageOutlined />}
          data-testid="chief-start-chat"
          onClick={() => jumpToView('chat')}
        >
          开始对话
        </Button>
      </div>

      {/* ---------- 能力条 ---------- */}
      <div
        className="chief-block-d-2 chief-block-d-2--d-grid-gtc-repeat-card-cols-minmax-0-1fr-g-sp-8siquq"
        data-testid="chief-abilities"
      >
        {CHIEF_ABILITIES.map((a) => (
          <div
            key={a.key}
            className="chief-box-p chief-box-p--p-space-4-bg-bg-subtle-bd-1px-solid-var-border-d-159rlg"
          >
            <div className="chief-text chief-text--fw-600-c-primary-fs-sm">
              {a.title}
            </div>
            <div
              className="chief-box-mt chief-box-mt--mt-space-1-fs-sm-c-secondary-lh-1d6"
            >
              {a.desc}
            </div>
          </div>
        ))}
      </div>

      {/* ---------- 常见问题 ---------- */}
      {suggestions.length > 0 && (
        <div className="chief-box-mt-2 chief-box-mt-2--mt-space-6" data-testid="chief-suggestions-section">
          <SectionTitle>常见问题 · 点一下直接问</SectionTitle>
          <div
            className="chief-row chief-row--d-flex-fw-wrap-g-space-3"
          >
            {suggestions.map((s) => (
              <div
                key={s.key}
                role="button"
                tabIndex={0}
                data-testid={`chief-suggestion-${s.key}`}
                className="panel-hover panel-hover--d-flex-ai-center-jc-between-g-space-2-p-var-spac-bzo9rj chief-row-item chief-row-item--fb-1-1-card-cols"
                onClick={() => jumpToChatWithQuestion(s.label)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    jumpToChatWithQuestion(s.label)
                  }
                }}
              >
                <span className="chief-box-mw chief-box-mw--mw-0">{s.label}</span>
                <ArrowRightOutlined style={{ color: 'var(--text-tertiary)', flexShrink: 0 }} />
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ---------- 团队速览 ----------
          ⭐⭐⭐ 「取不到」必须说成「取不到」(批次 8-Y)。
            这里曾经是 `{employees.length > 0 && …}` ⇒ 名册接口一挂, 整块**消失**,
            页面上既没有「取不到」也没有「没有」⇒ 沉默的失败。
            现在: 取不到 ⇒ 说「取不到」+ 给重试; 真的没有 ⇒ 什么都不渲染
            (真的没员工时, 没有团队可看是事实, 不是谎)。 */}
      {(rosterPhase === 'error' || employees.length > 0) && (
        <div className="chief-box-mt-2 chief-box-mt-2--mt-space-6" data-testid="chief-team-section">
          <SectionTitle>团队 · 点成员直达工作台</SectionTitle>
          {rosterPhase === 'error' ? (
            <FetchNotice
              phase={rosterPhase}
              error={rosterError}
              onRetry={() => void loadRoster()}
              compact
            />
          ) : (
            <div
              className="chief-row-gtc chief-row-gtc--d-flex-fw-wrap-g-space-3"
            >
              {employees.map((e) => (
                <div
                  key={e.employee_id}
                  role="button"
                  tabIndex={0}
                  data-testid={`chief-member-${e.employee_id}`}
                  className="panel-hover panel-hover--d-flex-ai-center-g-space-3-p-var-space-3-var-spa-xuoh65 chief-row-item chief-row-item--fb-1-1-card-cols"
                  onClick={() => jumpToEmployee(e.employee_id)}
                  onKeyDown={(ev) => {
                    if (ev.key === 'Enter' || ev.key === ' ') {
                      ev.preventDefault()
                      jumpToEmployee(e.employee_id)
                    }
                  }}
                >
                  <EmployeeAvatar
                    employeeId={e.avatar || e.employee_id}
                    size={32}
                    title={e.display_name}
                  />
                  <div className="chief-box-mw chief-box-mw--mw-0">
                    <div
                      className="chief-row-fs chief-row-fs--fs-sm-fw-600-c-primary-ws-nowrap-ov-hidden-tov-ellipsis"
                    >
                      {e.display_name}
                    </div>
                    <div
                      className="chief-row-fs-2 chief-row-fs-2--fs-xs-c-muted-ws-nowrap-ov-hidden-tov-ellipsis"
                      /* ⭐⭐ 2026-11-19 批次 UX-v4 (PRD F-10-b): 副标题被 ellipsis
                         截断时**必须给出全文的入口** —— 静默截断 = 末尾信息丢失。
                         ⇒ title 给全文 (悬停可见), 同时 aria-label 让读屏也拿得到。 */
                      title={e.description || e.title || '—'}
                      aria-label={e.description || e.title || '—'}
                    >
                      {e.description || e.title || '—'}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ---------- 快捷入口 ---------- */}
      <div className="chief-box-mt-3 chief-box-mt-3--mt-space-6-mb-space-4">
        <SectionTitle>快捷入口</SectionTitle>
        <div
          className="chief-row-gtc-2 chief-row-gtc-2--d-grid-gtc-repeat-card-cols-minmax-0-1fr-g-space-3"
        >
          {QUICK_LINKS.map((l) => (
            <div
              key={l.key}
              role="button"
              tabIndex={0}
              data-testid={`chief-quicklink-${l.key}`}
              className="panel-hover panel-hover--d-flex-ai-baseline-jc-between-g-space-2-p-var-sp-1py7d9"
              onClick={() => jumpToView(l.view)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault()
                  jumpToView(l.view)
                }
              }}
            >
              <div className="chief-box-mw chief-box-mw--mw-0">
                <span className="chief-text-v chief-text-v--fs-sm-fw-600-c-primary">
                  {l.label}
                </span>
                <span className="chief-box-ml chief-box-ml--db-mt-space-1-fs-xs-c-muted">
                  {l.desc}
                </span>
              </div>
              <ArrowRightOutlined style={{ color: 'var(--text-tertiary)', flexShrink: 0 }} />
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
