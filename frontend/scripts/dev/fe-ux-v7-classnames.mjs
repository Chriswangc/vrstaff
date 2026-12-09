/**
 * ============================================================
 * fe-ux-v7-classnames.mjs — 设计 §5 P2-1 收尾批 · c 类类名改名对照表
 * ============================================================
 *
 * 批次 UX-v7 (2026-11-21) · 承接 UX-v6 阶段一清单 §3.5 的 c 类。
 *
 * ⭐ 为什么单独一个文件:
 *   对照表是**改名记录**, 不是"旧名还在用" ⇒ 守卫的"旧名 0 残留"扫描
 *   必须把它排除 (同 UX-v5 / UX-v6 P3 的做法)。
 *
 * ⭐ 口径 (设计 §5 P2-1 + UX-v5 P2-1):
 *   ① 新名说清"**这是什么元素**", 不是"它长什么样";
 *   ② 新名带**视图前缀** (admin-/chat-/employees-/knowledge-/workforce-/app-)
 *      ⇒ 一个类名只住在一个视图文件里 (cssFileSemantics 那条纪律);
 *   ③ 新名**不是**把哈希换成另一串哈希;
 *   ④ **基类一并摘除**: codemod 的 `base--slug` 里, `base` 只是命名空间锚点,
 *      它自己没有规则 ⇒ 改名后连同 base 一起从 className 里摘掉
 *      (只留 tokens.css 里真有规则的 `.skeleton` / `.stat-number`)。
 *
 * ⭐ 批次划分: 每批 ≤ 60 条, 每批一个 commit。
 *   ⭐ 下面的数字是**当前表里的实际条数** (`node -e` 导入本文件即可复核),
 *     不是历史申报值 —— 2026-12-09 视觉重构从 B4 摘掉了 17 条随死 UI 一起
 *     消失的类名 (见下方 B4 段注释), 顺带把这里的计数改成实测值。
 *   B1 app+admin 43 · B2 knowledge 33 · B3 chat① 38 · B4 chat② 23
 *   B5 workforce 53 · B6 employees① 45 · B7 employees② 44 = 279 条
 */

/** 视图前缀 → 样式层文件 (用于"一个类名只住在一个视图文件"自查)。 */
export const VIEW_OF = {
  app: 'src/styles/views/app.css',
  admin: 'src/styles/views/admin.css',
  chat: 'src/styles/views/chat.css',
  employees: 'src/styles/views/employees.css',
  knowledge: 'src/styles/views/knowledge.css',
  workforce: 'src/styles/views/workforce.css',
}

/**
 * 改名对照表 (旧名 → 新名), 按批次顺序排。
 * ⭐ 每条都必须**同名实**: 新名对应的是同一个 DOM 元素、同一份声明。
 */
export const RENAMES = [
  // ─────────── B1 · app.css (4) ───────────
  { b: 1, old: 'app-block--d-flex-jc-center-pt-120', new: 'app-view-loading' },
  { b: 1, old: 'app-block-ai--d-flex-ai-center-jc-center-h-full', new: 'app-empty-state' },
  { b: 1, old: 'app-text--c-secondary', new: 'app-empty-hint' },
  { b: 1, old: 'app-box--c-brand-text-ml-4-cur-pointer', new: 'app-empty-link' },

  // ─────────── B1 · admin.css (43) ───────────
  { b: 1, old: 'code-text--ff-font-mono-fw-500', new: 'admin-code-title' },
  { b: 1, old: 'code-block-ml--ml-auto-d-inline-flex-g-8-ai-center', new: 'admin-code-extra' },
  { b: 1, old: 'code-row--d-flex-g-10', new: 'admin-code-line' },
  { b: 1, old: 'code-box--op-0d4-us-none-mw-28-ta-right', new: 'admin-code-line-number' },
  { b: 1, old: 'code-box-ws--ws-pre-wrap-mw-0', new: 'admin-code-line-text' },
  { b: 1, old: 'err-box-fs--fs-text-md-fw-600-c-danger-mb-space-2', new: 'admin-error-title' },
  { b: 1, old: 'err-box-fs-2--fs-sm-c-secondary-mb-space-3', new: 'admin-error-detail' },
  { b: 1, old: 'ext-block-mb--mb-16-d-flex-jc-between-ai-center', new: 'admin-extension-section-head' },
  { b: 1, old: 'role-block--mb-16-d-flex-jc-between-ai-center', new: 'admin-role-section-head' },
  { b: 1, old: 'usrm-block--mb-16-d-flex-jc-between-ai-center', new: 'admin-user-section-head' },
  { b: 1, old: 'ext-box--m-0-c-primary', new: 'admin-extension-title' },
  { b: 1, old: 'ext-box-c--c-muted-fs-sm-mt-4', new: 'admin-extension-subtitle' },
  { b: 1, old: 'ext-box-mb--mb-12-c-success', new: 'admin-extension-check-ok' },
  { b: 1, old: 'ext-box-mb-2--mb-12', new: 'admin-extension-tools-block' },
  { b: 1, old: 'ext-box-fw--fw-600-mb-6', new: 'admin-extension-tools-title' },
  { b: 1, old: 'ext-box-p--p-16-bg-danger-soft-c-danger-br-radius-md', new: 'admin-extension-error' },
  { b: 1, old: 'login-block--mh-100dvh-d-flex-ai-center-jc-center-bg-bg-app', new: 'admin-login-page' },
  { b: 1, old: 'login-block-mb--d-flex-jc-center-mb-20', new: 'admin-login-brand-row' },
  { b: 1, old: 'role-box--mb-16', new: 'admin-role-permission-group' },
  { b: 1, old: 'role-box-mb--mb-8-fw-600-fs-base-c-secondary', new: 'admin-role-permission-group-title' },
  { b: 1, old: 'role-text--fs-base', new: 'admin-role-permission-code' },
  { b: 1, old: 'role-box-c--c-muted-fs-xs-ml-8', new: 'admin-role-permission-desc' },
  { b: 1, old: 'role-box-m--m-0', new: 'admin-role-title' },
  { b: 1, old: 'usrm-box-m--m-0', new: 'admin-user-title' },
  { b: 1, old: 'team-box-m--m-0', new: 'admin-team-title' },
  { b: 1, old: 'team-block--mb-16-d-flex-jc-between-ai-center', new: 'admin-team-section-head' },
  { b: 1, old: 'team-col--d-flex-fd-col-g-16', new: 'admin-team-form' },
  { b: 1, old: 'team-box-mb--mb-6-c-secondary-fs-base', new: 'admin-team-form-label' },
  { b: 1, old: 'role-col--d-flex-fd-col-g-16', new: 'admin-role-form' },
  { b: 1, old: 'usrm-col--d-flex-fd-col-g-16', new: 'admin-user-form' },
  { b: 1, old: 'role-box-mb-2--mb-6-c-secondary-fs-base', new: 'admin-role-form-label' },
  { b: 1, old: 'usrm-box-mb--mb-6-c-secondary-fs-base', new: 'admin-user-form-label' },
  { b: 1, old: 'role-text-c--c-muted-fs-xs', new: 'admin-role-system-hint' },
  { b: 1, old: 'usrm-text--ff-monospace', new: 'admin-user-initial-password' },
  { b: 1, old: 'umenu-box--p-4px-0', new: 'admin-user-menu-who' },
  { b: 1, old: 'umenu-text--c-primary-fw-600-fs-text-md', new: 'admin-user-menu-username' },
  { b: 1, old: 'umenu-text--fs-xs-c-muted', new: 'admin-user-menu-role-hint' },
  { b: 1, old: 'umenu-block--mt-4-d-flex-g-4', new: 'admin-user-menu-roles' },
  { b: 1, old: 'umenu-block-maw--maw-120-ov-hidden-tov-ellipsis-ws-nowrap', new: 'admin-user-menu-name' },

  // ─────────── B2 · knowledge.css (33) ───────────
  { b: 2, old: 'docdetail-col--d-flex-fd-col-g-space-4', new: 'knowledge-doc-detail' },
  { b: 2, old: 'docdetail-col-g--d-flex-fd-col-g-8', new: 'knowledge-doc-detail-meta' },
  { b: 2, old: 'docdetail-text--fs-sm-c-secondary', new: 'knowledge-doc-detail-meta-text' },
  { b: 2, old: 'doc-text--fs-sm-c-danger', new: 'knowledge-doc-import-error' },
  { b: 2, old: 'docperm-text-fs--fs-sm-c-danger', new: 'knowledge-doc-permission-hidden' },
  { b: 2, old: 'doc-text-fw--fw-500', new: 'knowledge-doc-list-name' },
  { b: 2, old: 'graph-text--fw-500', new: 'knowledge-graph-neighbor-name' },
  { b: 2, old: 'doc-block--mb-16', new: 'knowledge-doc-preview-panel' },
  { b: 2, old: 'doc-row--d-inline-flex-ai-center-g-8', new: 'knowledge-doc-toolbar-chip' },
  { b: 2, old: 'doc-text-fs--fs-xs-c-secondary-fw-600', new: 'knowledge-doc-toolbar-chip-label' },
  { b: 2, old: 'doc-text-fs-2--fs-xs-c-muted', new: 'knowledge-doc-grouping-hint' },
  { b: 2, old: 'rcfg-text--fs-xs-c-muted', new: 'knowledge-retrieval-role-hint' },
  { b: 2, old: 'docperm-col--d-flex-fd-col-g-14', new: 'knowledge-doc-permission-body' },
  { b: 2, old: 'docperm-box--mb-6-c-secondary-fs-base-fw-500', new: 'knowledge-doc-permission-section-title' },
  { b: 2, old: 'docperm-box-c--c-muted-fs-xs-mt-4', new: 'knowledge-doc-permission-team-hint' },
  { b: 2, old: 'docperm-box-c--c-danger-fs-xs-mt-4', new: 'knowledge-doc-permission-team-error' },
  { b: 2, old: 'docperm-box-fs--fs-sm-fw-600-c-secondary-mb-6', new: 'knowledge-doc-permission-preview-title' },
  { b: 2, old: 'docperm-box-fs-2--fs-sm-c-success-mb-4', new: 'knowledge-doc-permission-visible' },
  { b: 2, old: 'gdrawer-block--d-flex-jc-center-pt-80', new: 'knowledge-graph-drawer-loading' },
  { b: 2, old: 'graph-row--fx-1', new: 'knowledge-graph-toolbar-spacer' },
  { b: 2, old: 'graph-box--w-10-h-10-br-50pct-fs2-0', new: 'knowledge-graph-dot' },
  { b: 2, old: 'graph-box-ml--ml-auto-op-0d65', new: 'knowledge-graph-legend-count' },
  { b: 2, old: 'graph-box-mt--mt-16', new: 'knowledge-graph-attrs' },
  { b: 2, old: 'graph-box-m--m-16px-0-8px-fs-text-md-fw-600', new: 'knowledge-graph-neighbors-title' },
  { b: 2, old: 'graph-box-c--c-muted-fs-xs-ml-auto', new: 'knowledge-graph-neighbor-relation' },
  { b: 2, old: 'rcfg-col--d-flex-fd-col-g-space-5', new: 'knowledge-retrieval-panel' },
  { b: 2, old: 'rcfg-box--mb-4', new: 'knowledge-retrieval-weight-group' },
  { b: 2, old: 'rcfg-row--d-flex-jc-between-fs-xs-c-secondary', new: 'knowledge-retrieval-weight-row' },
  { b: 2, old: 'rcfg-row-d--d-inline-flex-ai-center-g-6', new: 'knowledge-retrieval-weight-label' },
  { b: 2, old: 'stat-number--fs-xs', new: 'knowledge-retrieval-weight-value' },
  { b: 2, old: 'rcfg-box-bdt--bdt-1px-solid-var-border-subtle-pt-10', new: 'knowledge-retrieval-permission-section' },
  { b: 2, old: 'rcfg-block--d-flex-ai-center-g-4-fw2-wrap-mb-8', new: 'knowledge-retrieval-permission-roles' },
  { b: 2, old: 'rcfg-block-d-2--d-inline-flex-ai-center-g-6-fs-sm-c-secondary-mr-12', new: 'knowledge-retrieval-permission-role-item' },

  // ─────────── B3 · chat.css ① (1-40) ───────────
  { b: 3, old: 'chat-box--ml-auto-fs-xs-c-muted', new: 'chat-disclaimer-note' },
  { b: 3, old: 'chat-text--c-brand-fw-600-fs2-0-fs-xs', new: 'chat-source-index' },
  { b: 3, old: 'chat-row--fw-500-ov-hidden-tov-ellipsis-ws-nowrap', new: 'chat-source-title' },
  { b: 3, old: 'chat-row-c--c-muted-fs-xs-ov-hidden-tov-ellipsis-ws-nowrap', new: 'chat-source-label' },
  { b: 3, old: 'chat-box-pt--fs-xs-c-muted-pt-4', new: 'chat-hidden-count' },
  { b: 3, old: 'chat-block-fd--d-flex-fd-col-g-8-mw-260', new: 'chat-edit-box' },
  { b: 3, old: 'chat-block-h--h-full-d-flex-fd-col-mh-0', new: 'chat-window' },
  { b: 3, old: 'chat-block-fx--fx-1-mh-0-ov-auto-d-flex-fd-col', new: 'chat-message-scroll' },
  { b: 3, old: 'chat-box-p--p-0-24px-16px-maw-chat-max-width-m-0-auto-w-full', new: 'chat-suggestions' },
  { b: 3, old: 'chat-block-fx-3--fx-1-mh-0-ov-auto-overflow-anchor-none', new: 'chat-stream-scroll' },
  { b: 3, old: 'chat-box-maw--maw-chat-max-width-m-0-auto-p-24px-24px-12px', new: 'chat-content-column' },
  { b: 3, old: 'chat-block-fx-4--fx-1-mw-0', new: 'chat-stopped-note' },
  { b: 3, old: 'chat-box-mb--mb-10', new: 'chat-follow-up-prompts' },
  { b: 3, old: 'eab-block-ai--d-flex-ai-center-g-space-2-mw-0', new: 'chat-activity-assignee' },
  { b: 3, old: 'eab-text--fs-xs-c-muted', new: 'chat-activity-assignee-title' },
  { b: 3, old: 'side-text--fs-xs-c-muted', new: 'chat-sidebar-owner' },
  { b: 3, old: 'eab-row--d-flex-ai-center-g-space-2-fs-xs-c-secondary', new: 'chat-activity-status' },
  { b: 3, old: 'eab-row-ff--ff-font-mono-ov-hidden-tov-ellipsis-ws-nowrap', new: 'chat-activity-tool' },
  { b: 3, old: 'eab-text-v--c-muted', new: 'chat-activity-running' },
  { b: 3, old: 'handoff-text-c--c-muted', new: 'chat-handoff-arrow' },
  { b: 3, old: 'eab-block-lst--lst-none-m-0-p-0-d-flex-fd-col-g-4', new: 'chat-activity-action-list' },
  { b: 3, old: 'notif-block-g--lst-none-m-0-p-0-d-flex-fd-col-g-4', new: 'chat-notification-busy-list' },
  { b: 3, old: 'eab-block-ai-2--d-flex-ai-baseline-g-space-2-fs-xs-mw-0', new: 'chat-activity-action-row' },
  { b: 3, old: 'eab-box--ff-font-mono-fs2-0-mw-56', new: 'chat-activity-risk' },
  { b: 3, old: 'eab-block-c--c-muted-ov-hidden-tov-ellipsis-ws-nowrap-mw-0', new: 'chat-activity-args' },
  { b: 3, old: 'eab-text-c--c-warning-fs2-0', new: 'chat-activity-pending-label' },
  { b: 3, old: 'eab-block-ff--ff-font-mono-mw-0-ov-hidden-tov-ellipsis-ws-nowrap', new: 'chat-activity-approval-tool' },
  { b: 3, old: 'eab-text-fs2--c-muted-fs2-0', new: 'chat-activity-paused-note' },
  { b: 3, old: 'notif-col--d-flex-fd-col-g-space-4', new: 'chat-notification-drawer' },
  { b: 3, old: 'notif-text--fs-sm-c-secondary', new: 'chat-notification-streaming-note' },
  { b: 3, old: 'notif-text-c--fs-sm-c-muted', new: 'chat-notification-empty' },
  { b: 3, old: 'notif-block--lst-none-m-0-p-0-d-flex-fd-col-g-6', new: 'chat-notification-approval-list' },
  { b: 3, old: 'notif-block-ai--d-flex-ai-center-g-6-fs-xs-c-secondary-fw-600-mb-6', new: 'chat-notification-section-head' },
  { b: 3, old: 'chatpage-block--d-flex-fd-col-fx-1-mh-0-h-full', new: 'chat-retrieval-page' },
  { b: 3, old: 'chatpage-block-ov--fx-1-mh-0-ov-hidden', new: 'chat-retrieval-chat-body' },
  { b: 3, old: 'side-block--d-flex-fd-col-mw-0', new: 'chat-sidebar-conversation-item' },
  { b: 3, old: 'side-row--fs-sm-c-primary-ov-hidden-tov-ellipsis-ws-nowrap', new: 'chat-sidebar-conversation-title' },
  { b: 3, old: 'side-box--c-brand-mr-6', new: 'chat-sidebar-conversation-owner' },

  // ─────────── B4 · chat.css ② (41-78) ───────────
  // ⭐ 2026-12-09 视觉重构 (批次 1a): 本批原有 40 条, 其中 **17 条随死 UI 一起删除**
  //   —— 思考面板的意图徽标 / 概率条 / 员工卡 / 步骤标题与描述、链路带的连接线 /
  //   角色徽标 / 意图徽标 / 节点链, 读的都是后端**永不下发**的键
  //   (`data.intent` / `data.kind` / `data.probabilities` / `data.entities` …)。
  //   它们的 CSS 规则与组件引用已一并删除 ⇒ 对照表里的条目必须跟着摘掉,
  //   否则守卫的「新名要有规则 + 要有引用」会指着一批已经不存在的类名报红。
  //   ⚠️ 代价: 这 17 个旧机器名的「0 残留」覆盖随之消失 (已确认接受)。
  { b: 4, old: 'side-box-p--p-10px-12px-fs-sm-c-muted-ta-center', new: 'chat-sidebar-loading' },
  { b: 4, old: 'side-box-p-2--p-10px-12px-fs-xs-c-muted-ta-center', new: 'chat-sidebar-pagination-hint' },
  { b: 4, old: 'tp-text--fw-600', new: 'chat-thinking-actor-name' },
  { b: 4, old: 'tp-box-ml-2--ml-12-p-6px-10px', new: 'chat-thinking-step-item' },
  { b: 4, old: 'tp-row-d--d-flex-ai-center-g-6', new: 'chat-thinking-step-tag-row' },
  { b: 4, old: 'tp-box-mt-2--mt-4-fs-xs-c-muted', new: 'chat-thinking-step-desc-text' },
  { b: 4, old: 'tp-block-g--d-flex-g-12-mt-8', new: 'chat-thinking-plan-exec-row' },
  { b: 4, old: 'tp-block-fx--fx-0-0-40pct-pr-12', new: 'chat-thinking-plan-column' },
  { b: 4, old: 'tp-block-p--p-4px-0-d-flex-g-6-ai-center', new: 'chat-thinking-plan-step-row' },
  { b: 4, old: 'tp-row-fx--fx-1', new: 'chat-thinking-exec-column' },
  { b: 4, old: 'tp-box-ml-3--ml-6', new: 'chat-thinking-step-text' },
  { b: 4, old: 'tp-box-p-2--p-6px-10px', new: 'chat-thinking-draft-item' },
  { b: 4, old: 'tp-block-g-2--d-flex-g-4-ai-center-fw2-wrap-mt-8', new: 'chat-thinking-rag-steps' },
  { b: 4, old: 'tp-box-mt-3--mt-8', new: 'chat-thinking-supervisor-steps' },
  { b: 4, old: 'tp-box-p-3--p-4px-0-ml-12', new: 'chat-thinking-supervisor-step-row' },
  { b: 4, old: 'tp-box-ml-4--ml-6-fw-600', new: 'chat-thinking-supervisor-step-label' },
  { b: 4, old: 'tp-box-ml-5--ml-24-mt-4', new: 'chat-thinking-sub-agent-list' },
  { b: 4, old: 'rail-box--mb-12', new: 'chat-rail-body' },
  { b: 4, old: 'rail-row--c-muted-fs-xs-d-flex', new: 'chat-rail-expand-icon' },
  { b: 4, old: 'stat-number--fs-xs-c-muted-ws-nowrap', new: 'chat-rail-elapsed' },
  { b: 4, old: 'handoff-block--d-flex-ai-center-g-space-2-mb-space-2', new: 'chat-handoff-head' },
  { b: 4, old: 'handoff-block-d--d-inline-block-w-5-h-5-mr-3-br-50pct-bg-warning', new: 'chat-handoff-pulse-dot' },
  { b: 4, old: 'handoff-box-mt--mt-8-fs-sm-c-muted', new: 'chat-handoff-service-time' },

  // ─────────── B5 · workforce.css (59) ───────────
  { b: 5, old: 'dash-box--fs-text-md-c-muted-ml-6', new: 'workforce-kpi-relation-suffix' },
  { b: 5, old: 'dash-block--d-flex-ai-center-w-full-g-12', new: 'workforce-ranking-row' },
  { b: 5, old: 'dash-text--c-primary', new: 'workforce-dashboard-node-name' },
  { b: 5, old: 'dash-text-c--c-muted-fs-xs', new: 'workforce-dashboard-updated-at' },
  { b: 5, old: 'obs-text-c--c-muted-fs-xs', new: 'workforce-obs-note' },
  { b: 5, old: 'obs-block-ai--d-flex-ai-center-g-space-3-pb-space-3-fs2-0', new: 'workforce-obs-toolbar' },
  { b: 5, old: 'orch-block-ai--d-flex-ai-center-g-space-3-pb-space-3-fs2-0', new: 'workforce-orch-toolbar' },
  { b: 5, old: 'obs-block-fx--fx-1-mh-0', new: 'workforce-obs-body' },
  { b: 5, old: 'orch-block-fx--fx-1-mh-0', new: 'workforce-orch-body' },
  { b: 5, old: 'skeleton--h-240', new: 'workforce-obs-dashboard-skeleton' },
  { b: 5, old: 'obs-box--p-var-space-2-0', new: 'workforce-obs-cost-panel' },
  { b: 5, old: 'obs-col--d-flex-fd-col-g-space-4', new: 'workforce-obs-column' },
  { b: 5, old: 'obs-row--d-grid-gtc-repeat-auto-fill-minmax-180px-1fr-g-space-3', new: 'workforce-metric-grid' },
  { b: 5, old: 'obs-row-gtc--d-grid-gtc-repeat-auto-fill-minmax-180px-1fr-g-space-3', new: 'workforce-golden-metric-grid' },
  { b: 5, old: 'skeleton--h-64-gc-1-1', new: 'workforce-obs-summary-skeleton' },
  { b: 5, old: 'obs-block-gc--gc-1-1', new: 'workforce-obs-summary-empty' },
  { b: 5, old: 'obs-box-fs--fs-xs-c-muted-mb-4', new: 'workforce-metric-label' },
  { b: 5, old: 'stat-number--fs-text-stat-fw-600-c-primary', new: 'workforce-metric-value-stat' },
  { b: 5, old: 'obs-box-fs-2--fs-xs-c-muted-mt-2', new: 'workforce-metric-caption' },
  { b: 5, old: 'obs-block-ai-2--d-flex-ai-center-g-10-mb-8', new: 'workforce-obs-section-head' },
  { b: 5, old: 'obs-block-ai-2--pb-space-2', new: 'workforce-obs-demo-slot' },
  { b: 5, old: 'orch-block-ai-2--pb-space-2', new: 'workforce-orch-description-slot' },
  { b: 5, old: 'obs-col-g--d-flex-fd-col-g-space-3', new: 'workforce-guards-panel' },
  { b: 5, old: 'obs-row-d--d-flex-g-space-2-ai-center', new: 'workforce-switch-row' },
  { b: 5, old: 'obs-text-fs--fs-xs-c-muted', new: 'workforce-guard-note' },
  { b: 5, old: 'orch-text--fs-xs-c-muted', new: 'workforce-orch-description' },
  { b: 5, old: 'orch-block-ai-2--d-flex-ai-center-jc-center-h-full', new: 'workforce-orch-empty' },
  { b: 5, old: 'orch-block-g--d-flex-g-space-4-h-full-mh-0', new: 'workforce-orch-columns' },
  { b: 5, old: 'orch-text-fs--fs-sm-fw-600', new: 'workforce-orch-table-title' },
  { b: 5, old: 'trd-text--fs-sm-fw-600', new: 'workforce-trace-drawer-title' },
  { b: 5, old: 'orch-box--ml-auto', new: 'workforce-orch-refresh' },
  { b: 5, old: 'orch-block-fx-3--fx-1-mh-0-ov-auto-p-0-4px', new: 'workforce-orch-table-scroll' },
  { b: 5, old: 'orch-block-w--w-340-fs2-0-d-flex-fd-col-g-space-2', new: 'workforce-orch-timeline' },
  { b: 5, old: 'trd-box--ml-8-ff-font-mono-fs-xs-c-muted', new: 'workforce-trace-run-id' },
  { b: 5, old: 'trd-box-ta--ta-center-p-32', new: 'workforce-trace-loading' },
  { b: 5, old: 'trd-box-mb-2--mb-2', new: 'workforce-trace-degradation-row' },
  { b: 5, old: 'trd-box-c--c-warning-mr-6', new: 'workforce-trace-degradation-icon' },
  { b: 5, old: 'trd-text-ff--ff-font-mono', new: 'workforce-trace-span-name' },
  { b: 5, old: 'trd-box-ml--ml-6', new: 'workforce-trace-degradation-summary' },
  { b: 5, old: 'trd-text-ff-2--ff-font-mono-fs-xs', new: 'workforce-trace-node-name' },
  { b: 5, old: 'trd-box-mt--mt-12-fs-xs-c-muted', new: 'workforce-trace-token-note' },
  { b: 5, old: 'wf-block--cur-pointer', new: 'workforce-task-link' },
  { b: 5, old: 'wf-block-op--op-0d5', new: 'workforce-approver-fallback' },
  { b: 5, old: 'wf-text--c-danger', new: 'workforce-approver-mismatch' },
  { b: 5, old: 'wf-block-op-2--op-0d4', new: 'workforce-approver-empty' },
  { b: 5, old: 'wf-text-fw--fw-600', new: 'workforce-transition-label' },
  { b: 5, old: 'wf-box--ml-8-op-0d65', new: 'workforce-event-actor' },
  { b: 5, old: 'wf-block-op-3--op-0d8', new: 'workforce-event-reason' },
  { b: 5, old: 'obs-col--d-flex-fd-col-g-space-3', new: 'workforce-obs-funnel-column' },
  { b: 5, old: 'cost-text--c-primary-ff-font-mono', new: 'workforce-cost-model-name' },
  { b: 5, old: 'cost-text-v--c-primary', new: 'workforce-cost-calls' },
  { b: 5, old: 'cost-text-c--c-secondary-font-variant-numeric-tabular-nums', new: 'workforce-cost-tokens' },
  { b: 5, old: 'cost-text-font-variant-numeric--c-primary-font-variant-numeric-tabular-nums', new: 'workforce-cost-amount' },

  // ─────────── B6 · employees.css ① (1-44) ───────────
  { b: 6, old: 'chief-block-fx--fx-1-mw-240', new: 'employees-chief-intro' },
  { b: 6, old: 'chief-text--fw-600-c-primary-fs-sm', new: 'employees-chief-assignment-title' },
  { b: 6, old: 'chief-box-mt-2--mt-space-6', new: 'employees-chief-suggestions' },
  { b: 6, old: 'chief-box-mw--mw-0', new: 'employees-chief-entry-label' },
  { b: 6, old: 'ws-box-mw--mw-0', new: 'employees-workspace-table-cell' },
  { b: 6, old: 'oed-box--mw-0', new: 'employees-office-drawer-body' },
  { b: 6, old: 'chief-row-fs--fs-sm-fw-600-c-primary-ws-nowrap-ov-hidden-tov-ellipsis', new: 'employees-chief-entry-name' },
  { b: 6, old: 'chief-row-fs-2--fs-xs-c-muted-ws-nowrap-ov-hidden-tov-ellipsis', new: 'employees-chief-entry-subtitle' },
  { b: 6, old: 'chief-box-mt-3--mt-space-6-mb-space-4', new: 'employees-chief-shortcuts' },
  { b: 6, old: 'chief-text-v--fs-sm-fw-600-c-primary', new: 'employees-chief-shortcut-label' },
  { b: 6, old: 'avatar-row--d-block', new: 'employees-avatar' },
  { b: 6, old: 'roster-block--d-flex-ai-start-g-12-mw-0', new: 'employees-roster-card-head' },
  { b: 6, old: 'roster-block-fx--mw-0-fx-1', new: 'employees-roster-card-body' },
  { b: 6, old: 'ws-block-mw--mw-0-fx-1', new: 'employees-workspace-header-body' },
  { b: 6, old: 'roster-box--fs-sm-c-secondary-mt-space-1', new: 'employees-roster-card-title' },
  { b: 6, old: 'roster-box-h--h-1-bg-border-subtle', new: 'employees-roster-card-divider' },
  { b: 6, old: 'roster-block-m--m-0-d-flex-fd-col-g-8-mw-0', new: 'employees-roster-card-rows' },
  { b: 6, old: 'roster-text-c--c-muted', new: 'employees-roster-cap-empty' },
  { b: 6, old: 'ws-text-c-2--c-muted', new: 'employees-workspace-empty-note' },
  { b: 6, old: 'roster-block-fw2--d-flex-fw2-wrap-g-space-2-mw-0', new: 'employees-roster-cap-chips' },
  { b: 6, old: 'roster-text-c-2--c-secondary', new: 'employees-roster-handoff' },
  { b: 6, old: 'stat-number--c-secondary', new: 'employees-roster-task-stat' },
  { b: 6, old: 'ws-text-v--c-secondary', new: 'employees-workspace-empty-text' },
  { b: 6, old: 'oed-text-c--c-secondary', new: 'employees-office-drawer-empty' },
  { b: 6, old: 'office-text--c-secondary', new: 'employees-office-empty' },
  { b: 6, old: 'roster-text-c-3--c-danger', new: 'employees-roster-task-failed' },
  { b: 6, old: 'roster-block-g--d-flex-g-space-2-ai-baseline-mw-0', new: 'employees-roster-row' },
  { b: 6, old: 'roster-box-fs2--fs2-0-w-32-fs-xs-c-muted-ls-0d04em', new: 'employees-roster-row-label' },
  { b: 6, old: 'roster-box-m--m-0-mw-0-fs-sm', new: 'employees-roster-row-value' },
  { b: 6, old: 'roster-text-c-4--c-brand-text', new: 'employees-roster-chat-link' },
  { b: 6, old: 'office-text-c-2--c-brand-text', new: 'employees-office-profile-hint' },
  { b: 6, old: 'roster-box-mb--mb-space-5', new: 'employees-roster-skeleton' },
  { b: 6, old: 'skeleton--w-128-h-24', new: 'employees-roster-skeleton-title' },
  { b: 6, old: 'roster-row--d-grid-gtc-repeat-auto-fill-minmax-300px-1fr-g-space-4', new: 'employees-roster-grid' },
  { b: 6, old: 'roster-block-mb--d-flex-g-12-mb-space-3', new: 'employees-roster-skeleton-row' },
  { b: 6, old: 'skeleton--w-48-h-48-fs2-0', new: 'employees-roster-skeleton-avatar' },
  { b: 6, old: 'roster-block-fx-2--fx-1-pt-2', new: 'employees-roster-skeleton-body' },
  { b: 6, old: 'skeleton--w-58pct-h-16-mb-8', new: 'employees-roster-skeleton-line-lg' },
  { b: 6, old: 'skeleton--w-42pct-h-12', new: 'employees-roster-skeleton-line-md' },
  { b: 6, old: 'skeleton--h-12-mb-8', new: 'employees-roster-skeleton-line-sm' },
  { b: 6, old: 'skeleton--w-86pct-h-12', new: 'employees-roster-skeleton-line-lg-2' },
  { b: 6, old: 'roster-box-h-2--h-1-bg-border-subtle-m-var-space-3-0', new: 'employees-roster-skeleton-divider' },
  { b: 6, old: 'skeleton--w-64pct-h-11', new: 'employees-roster-skeleton-line-md-2' },
  { b: 6, old: 'roster-block-ai--d-flex-ai-baseline-jc-between-mb-space-5', new: 'employees-roster-section-head' },
  { b: 6, old: 'roster-text-fs--fs-sm-c-muted', new: 'employees-roster-section-hint' },

  // ─────────── B7 · employees.css ② (45-88) ───────────
  { b: 7, old: 'ws-text-c--fs-sm-c-muted', new: 'employees-workspace-section-hint' },
  { b: 7, old: 'oed-text-fs-5--fs-sm-c-muted', new: 'employees-office-cap-empty' },
  { b: 7, old: 'ws-block--d-flex-fd-col-h-full-mh-0', new: 'employees-workspace-page' },
  { b: 7, old: 'ws-block-ai--d-flex-ai-baseline-g-space-2-mw-0', new: 'employees-workspace-header' },
  { b: 7, old: 'ws-text--fs-sm-c-secondary', new: 'employees-workspace-title' },
  { b: 7, old: 'oed-text-fs-3--fs-sm-c-secondary', new: 'employees-office-description' },
  { b: 7, old: 'ws-block-fx--fx-1-mh-0-ov-hidden', new: 'employees-workspace-tabs' },
  { b: 7, old: 'ws-block-ov--h-full-mh-0-ov-hidden-d-flex', new: 'employees-workspace-dialog-body' },
  { b: 7, old: 'ws-block-fx-2--fx-1-mw-0-mh-0', new: 'employees-workspace-dialog' },
  { b: 7, old: 'ws-col--d-flex-fd-col-g-16', new: 'employees-workspace-task-column' },
  { b: 7, old: 'ws-row--d-flex-jc-between', new: 'employees-workspace-section-head' },
  { b: 7, old: 'ws-row-d--d-grid-gtc-repeat-auto-fit-minmax-360px-1fr-g-16', new: 'employees-workspace-columns' },
  { b: 7, old: 'ws-block-d--d-block-mw-0-ov-hidden-tov-ellipsis', new: 'employees-workspace-task-title' },
  { b: 7, old: 'ws-text-fs--fs-xs', new: 'employees-workspace-status' },
  { b: 7, old: 'oed-text-fs-4--fs-xs', new: 'employees-office-task-status' },
  { b: 7, old: 'ws-text-ff--ff-font-mono-fs-xs', new: 'employees-workspace-tool-name' },
  { b: 7, old: 'ws-text-fs-2--fs-xs-c-secondary', new: 'employees-workspace-action-label' },
  { b: 7, old: 'ws-text-v-2--fs-sm', new: 'employees-workspace-transition-status' },
  { b: 7, old: 'oed-text-fs-2--fs-sm', new: 'employees-office-work-state' },
  { b: 7, old: 'ws-col-g--d-flex-fd-col-g-8', new: 'employees-workspace-actions-column' },
  { b: 7, old: 'ws-block-jc--d-flex-jc-center-p-space-8', new: 'employees-workspace-actions-loading' },
  { b: 7, old: 'ws-block-bd--bd-1px-solid-var-border-subtle-bg-bg-hover-br-radius-md', new: 'employees-workspace-action-card' },
  { b: 7, old: 'ws-block-fs-2--fs-sm-mw-0-ov-hidden-tov-ellipsis-ws-nowrap', new: 'employees-workspace-action-title' },
  { b: 7, old: 'ws-row-ai--d-flex-ai-center-g-space-2-fs2-0', new: 'employees-workspace-action-count' },
  { b: 7, old: 'stat-number--fs-xs-c-muted', new: 'employees-workspace-action-steps' },
  { b: 7, old: 'oed-text-fs--fs-xs-c-muted', new: 'employees-office-detail-title' },
  { b: 7, old: 'ws-box-p--p-0-12px-12px', new: 'employees-workspace-action-body' },
  { b: 7, old: 'oed-text--fw-600-fs-base', new: 'employees-office-detail-name' },
  { b: 7, old: 'oed-block-jc--d-flex-jc-center-p-48px-0', new: 'employees-office-loading' },
  { b: 7, old: 'oed-text-c-2--c-muted-fs-xs', new: 'employees-office-error' },
  { b: 7, old: 'oed-row--d-flex-ai-center-g-8-fw2-wrap', new: 'employees-office-state-row' },
  { b: 7, old: 'oed-row-g--d-flex-fw2-wrap-g-space-2', new: 'employees-office-cap-list' },
  { b: 7, old: 'oed-box-mt--mt-space-3-fs-sm-c-secondary', new: 'employees-office-handoff' },
  { b: 7, old: 'oed-row-g-2--d-flex-g-space-5', new: 'employees-office-stat-row' },
  { b: 7, old: 'oed-box-pt--pt-space-2', new: 'employees-office-footer' },
  { b: 7, old: 'oed-col--d-flex-fd-col-g-space-2', new: 'employees-office-section' },
  { b: 7, old: 'oed-text-fs-6--fs-xs-c-muted-ls-0d02em', new: 'employees-office-section-title' },
  { b: 7, old: 'oed-col-g--d-flex-fd-col-g-2', new: 'employees-office-stat' },
  { b: 7, old: 'stat-number--fs-lg', new: 'employees-office-stat-value' },
  { b: 7, old: 'emppage-block--pos-rel-h-full-ov-auto', new: 'employees-page' },
  { b: 7, old: 'emppage-block-pos--pos-abs-inset-0-w-full-h-full-pe-none-op-0d5', new: 'employees-page-graph-backdrop' },
  { b: 7, old: 'office-text-c--c-muted-fs-sm', new: 'employees-office-state-error' },
  { b: 7, old: 'skeleton--w-full-h-full', new: 'employees-office-desk-skeleton' },
  // 清单外的第 306 条: UX-v6 阶段一的**机器判据漏掉**的一条 ——
  // `chief-box-ml--db-mt-space-1-fs-xs-c-muted` 的 slug 头是 `db` (display:block),
  // codemod 缩写表里没有它 ⇒ 拆分器判成"人写的语义名" ⇒ 没进 c 类 307 条。
  // 但它显然是机器串 (`db-mt-space-1-fs-xs-c-muted` = display:block;margin-top:…;
  // font-size:…;color:…) ⇒ 一并改名, 否则样式层仍留着一条乱码。
  { b: 7, old: 'chief-box-ml--db-mt-space-1-fs-xs-c-muted', new: 'employees-chief-shortcut-desc' },
]

/**
 * 保留的基类 —— 它们在 tokens.css 里**真有规则**, 不是命名空间锚点。
 * 其余基类 (codemod 的 `base` 锚点) 改名后一并从 className 里摘掉。
 */
export const KEEP_BASES = new Set(['skeleton', 'stat-number'])

/** 批次号 → 该批的条数 (自查用)。 */
export function batchCounts() {
  const out = {}
  for (const r of RENAMES) out[r.b] = (out[r.b] || 0) + 1
  return out
}
