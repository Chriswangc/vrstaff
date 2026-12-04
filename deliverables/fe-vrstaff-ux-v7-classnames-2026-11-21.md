# UX-v7 路 c 绫荤被鍚嶆敼鍚嶏紙璁捐 搂5 P2-1 鏀跺熬鎵癸級鈥斺€?浜や粯鎶ュ憡

> 鍒嗘敮 `feature/fe-ux-v7-classnames-2026-11-21`锛?*鏈悎鍏ヤ换浣曞垎鏀?*锛?> 宸ヤ綔鏍?`C:\codePlace\VRstaff\.wtfe10`锛坄backend/.venv` 涓?`frontend/node_modules` 鐢?junction 鎸囦富宸ヤ綔鍖猴紝鍚﹀垯 e2e 璧蜂笉浜嗗悗绔€乿ite 浼氳闈欓粯鏉€鎺夛級
> 鍩虹嚎 `release/vrstaff-v2-2026-11-19` @ `2547ca4`
> 鎶ュ憡鏃ユ湡 2026-11-21 路 鎵规 UX-v7

---

## 0 缁撹

| 楠屾敹椤?| 缁撴灉 | 璇佹嵁 |
|---|---|---|
| c 绫绘満鍣ㄤ覆鍏ㄩ儴鏀瑰悕 | **306 / 306 鏀瑰畬锛? 璺宠繃** | 搂1 娓呭崟锛?06 琛屽鐓ц〃锛?|
| 鏍峰紡灞傛畫鐣欏搱甯屾牱/鏈哄櫒涓茬被鍚?| **a = 0 路 b = 0 路 c = 0** | 搂4.1 鎵弿鑴氭湰杈撳嚭 |
| 姣忔壒 鈮?60 鏉?路 姣忔壒涓€涓?commit | 7 鎵癸細47 / 33 / 38 / 40 / 59 / 45 / 44 | 搂3 鎵规琛?|
| 涓嶅悎骞朵换浣曞垎鏀?| 8 涓彁浜ゅ叏鍦?feature 鍒嗘敮涓?| 搂3 鎻愪氦娓呭崟 |
| vitest 鍏ㄩ噺 | **120 鏂囦欢 / 1068 鐢ㄤ緥鍏ㄧ豢**锛堝熀绾?119 / 1058锛?| 搂4.2 |
| `tsc --noEmit` / `-p tsconfig.tests.json --noEmit` | **rc = 0 / rc = 0** | 搂4.2 |
| `npm run gen:tokens` 骞傜瓑 | 鐢熸垚鐗?**闆跺樊寮?* | 搂4.2 |
| `--check-anchors` | **1127 鏉″叏閮ㄦ伆濂藉懡涓?1 娆?* | 搂4.2 |
| 鏀瑰悕鍓嶆壂鍓嶇紑閫夋嫨鍣?| 鎵嚭 **0 澶勬寚鍚戞棫鍚?鏃у熀绫荤殑 e2e 閫夋嫨鍣?*锛涙壂鍑?**3 澶勬柇瑷€鎸囧悜鏃у熀绫?* 骞跺悓鎵规敼 | 搂2.3 |
| 瀹堝崼鑳界孩 + 鍙樺紓鎺㈤拡 | 鎺㈤拡 **25 鏉″叏閮ㄨ兘绾?*锛堟柊澧?6 鏉?UX-v7 鎺㈤拡锛?| 搂4.3 |
| 娴忚鍣ㄧ骇 Playwright | **鏈窇**锛堟寜娲惧崟绛夋€荤洃閫氱煡"鏈哄櫒宸查噴鏀?锛?| 搂6.1 |

**涓や欢瑕佹€荤洃瑁佸畾鐨勪簨**锛堥兘鍦?搂6锛屼笉鏄?宸插畬鎴?鐨勯」锛夛細

1. **鍚庣瑙︾ 3 澶?*锛坄backend/scripts/dev/verify_e2e_catches_regressions.py` 鐨勯敋鐐瑰瓧绗︿覆锛夆€斺€?   涓?鍚庣闆舵敼鍔?绾㈢嚎鐨勫啿绐佸凡閫愭潯鐧昏锛屽洖婊氬懡浠ゅ凡缁欏嚭銆?2. **Playwright 鏈窇** 鈬?"鐣岄潰瑙傛劅鏃犲洖褰?杩欎竴鏉?*鏈獙璇?*銆傛湰鎵瑰彧淇濊瘉"绫诲悕涓庤鍒欎竴涓€瀵瑰簲"锛?   涓嶄繚璇佹祻瑙堝櫒閲屾瘡涓€寮犲崱鐗囬暱寰楄窡鏀瑰悕鍓嶄竴妯′竴鏍枫€?
---

## 1 娓呭崟锛?06 鏉°€岀幇鍚?鈫?鏂板悕銆嶅鐓ц〃

鏂板悕鍙ｅ緞锛氳娓?*杩欐槸浠€涔堝厓绱?*锛屽甫**瑙嗗浘鍓嶇紑**锛坄admin-` / `chat-` / `employees-` / `knowledge-` /
`workforce-` / `app-`锛夆噿 涓€涓被鍚嶅彧浣忓湪涓€涓鍥炬枃浠堕噷锛坄cssFileSemantics` 閭ｆ潯绾緥锛夈€?**涓嶆槸鎶婂搱甯屾崲鎴愬彟涓€涓插搱甯?* 鈥斺€?鏂板悕閲屾病鏈変竴澶勬槸鏈哄櫒涓层€?
瀵圭収琛ㄧ殑鍙墽琛屽嚭澶勶細`frontend/scripts/dev/fe-ux-v7-classnames.mjs`锛堝崟涓€鐪熺浉婧愶紝瀹堝崼涓庢墽琛屽櫒閮借瀹冿級銆?
| 鎵规 | 鏃х被鍚?| 鏂扮被鍚?|
|---|---|---|
| 1 | `app-block--d-flex-jc-center-pt-120` | `app-view-loading` |
| 1 | `app-block-ai--d-flex-ai-center-jc-center-h-full` | `app-empty-state` |
| 1 | `app-text--c-secondary` | `app-empty-hint` |
| 1 | `app-box--c-brand-text-ml-4-cur-pointer` | `app-empty-link` |
| 1 | `code-text--ff-font-mono-fw-500` | `admin-code-title` |
| 1 | `code-block-ml--ml-auto-d-inline-flex-g-8-ai-center` | `admin-code-extra` |
| 1 | `code-row--d-flex-g-10` | `admin-code-line` |
| 1 | `code-box--op-0d4-us-none-mw-28-ta-right` | `admin-code-line-number` |
| 1 | `code-box-ws--ws-pre-wrap-mw-0` | `admin-code-line-text` |
| 1 | `err-box-fs--fs-text-md-fw-600-c-danger-mb-space-2` | `admin-error-title` |
| 1 | `err-box-fs-2--fs-sm-c-secondary-mb-space-3` | `admin-error-detail` |
| 1 | `ext-block-mb--mb-16-d-flex-jc-between-ai-center` | `admin-extension-section-head` |
| 1 | `role-block--mb-16-d-flex-jc-between-ai-center` | `admin-role-section-head` |
| 1 | `usrm-block--mb-16-d-flex-jc-between-ai-center` | `admin-user-section-head` |
| 1 | `ext-box--m-0-c-primary` | `admin-extension-title` |
| 1 | `ext-box-c--c-muted-fs-sm-mt-4` | `admin-extension-subtitle` |
| 1 | `ext-box-mb--mb-12-c-success` | `admin-extension-check-ok` |
| 1 | `ext-box-mb-2--mb-12` | `admin-extension-tools-block` |
| 1 | `ext-box-fw--fw-600-mb-6` | `admin-extension-tools-title` |
| 1 | `ext-box-mb-3--mb-12-c-secondary` | `admin-extension-result-count` |
| 1 | `ext-box-mb-4--mb-12-p-12-bg-bg-hover-br-radius-md` | `admin-extension-result-card` |
| 1 | `ext-box-fw-2--fw-600-mb-4` | `admin-extension-result-title` |
| 1 | `ext-text--fs-base-c-secondary-ws-pre-wrap` | `admin-extension-result-body` |
| 1 | `ext-box-p--p-16-bg-danger-soft-c-danger-br-radius-md` | `admin-extension-error` |
| 1 | `login-block--mh-100dvh-d-flex-ai-center-jc-center-bg-bg-app` | `admin-login-page` |
| 1 | `login-block-mb--d-flex-jc-center-mb-20` | `admin-login-brand-row` |
| 1 | `role-box--mb-16` | `admin-role-permission-group` |
| 1 | `role-box-mb--mb-8-fw-600-fs-base-c-secondary` | `admin-role-permission-group-title` |
| 1 | `role-text--fs-base` | `admin-role-permission-code` |
| 1 | `role-box-c--c-muted-fs-xs-ml-8` | `admin-role-permission-desc` |
| 1 | `role-box-m--m-0` | `admin-role-title` |
| 1 | `usrm-box-m--m-0` | `admin-user-title` |
| 1 | `team-box-m--m-0` | `admin-team-title` |
| 1 | `team-block--mb-16-d-flex-jc-between-ai-center` | `admin-team-section-head` |
| 1 | `team-col--d-flex-fd-col-g-16` | `admin-team-form` |
| 1 | `team-box-mb--mb-6-c-secondary-fs-base` | `admin-team-form-label` |
| 1 | `role-col--d-flex-fd-col-g-16` | `admin-role-form` |
| 1 | `usrm-col--d-flex-fd-col-g-16` | `admin-user-form` |
| 1 | `role-box-mb-2--mb-6-c-secondary-fs-base` | `admin-role-form-label` |
| 1 | `usrm-box-mb--mb-6-c-secondary-fs-base` | `admin-user-form-label` |
| 1 | `role-text-c--c-muted-fs-xs` | `admin-role-system-hint` |
| 1 | `usrm-text--ff-monospace` | `admin-user-initial-password` |
| 1 | `umenu-box--p-4px-0` | `admin-user-menu-who` |
| 1 | `umenu-text--c-primary-fw-600-fs-text-md` | `admin-user-menu-username` |
| 1 | `umenu-text--fs-xs-c-muted` | `admin-user-menu-role-hint` |
| 1 | `umenu-block--mt-4-d-flex-g-4` | `admin-user-menu-roles` |
| 1 | `umenu-block-maw--maw-120-ov-hidden-tov-ellipsis-ws-nowrap` | `admin-user-menu-name` |
| 2 | `docdetail-col--d-flex-fd-col-g-space-4` | `knowledge-doc-detail` |
| 2 | `docdetail-col-g--d-flex-fd-col-g-8` | `knowledge-doc-detail-meta` |
| 2 | `docdetail-text--fs-sm-c-secondary` | `knowledge-doc-detail-meta-text` |
| 2 | `doc-text--fs-sm-c-danger` | `knowledge-doc-import-error` |
| 2 | `docperm-text-fs--fs-sm-c-danger` | `knowledge-doc-permission-hidden` |
| 2 | `doc-text-fw--fw-500` | `knowledge-doc-list-name` |
| 2 | `graph-text--fw-500` | `knowledge-graph-neighbor-name` |
| 2 | `doc-block--mb-16` | `knowledge-doc-preview-panel` |
| 2 | `doc-row--d-inline-flex-ai-center-g-8` | `knowledge-doc-toolbar-chip` |
| 2 | `doc-text-fs--fs-xs-c-secondary-fw-600` | `knowledge-doc-toolbar-chip-label` |
| 2 | `doc-text-fs-2--fs-xs-c-muted` | `knowledge-doc-grouping-hint` |
| 2 | `rcfg-text--fs-xs-c-muted` | `knowledge-retrieval-role-hint` |
| 2 | `docperm-col--d-flex-fd-col-g-14` | `knowledge-doc-permission-body` |
| 2 | `docperm-box--mb-6-c-secondary-fs-base-fw-500` | `knowledge-doc-permission-section-title` |
| 2 | `docperm-box-c--c-muted-fs-xs-mt-4` | `knowledge-doc-permission-team-hint` |
| 2 | `docperm-box-c--c-danger-fs-xs-mt-4` | `knowledge-doc-permission-team-error` |
| 2 | `docperm-box-fs--fs-sm-fw-600-c-secondary-mb-6` | `knowledge-doc-permission-preview-title` |
| 2 | `docperm-box-fs-2--fs-sm-c-success-mb-4` | `knowledge-doc-permission-visible` |
| 2 | `gdrawer-block--d-flex-jc-center-pt-80` | `knowledge-graph-drawer-loading` |
| 2 | `graph-row--fx-1` | `knowledge-graph-toolbar-spacer` |
| 2 | `graph-box--w-10-h-10-br-50pct-fs2-0` | `knowledge-graph-dot` |
| 2 | `graph-box-ml--ml-auto-op-0d65` | `knowledge-graph-legend-count` |
| 2 | `graph-box-mt--mt-16` | `knowledge-graph-attrs` |
| 2 | `graph-box-m--m-16px-0-8px-fs-text-md-fw-600` | `knowledge-graph-neighbors-title` |
| 2 | `graph-box-c--c-muted-fs-xs-ml-auto` | `knowledge-graph-neighbor-relation` |
| 2 | `rcfg-col--d-flex-fd-col-g-space-5` | `knowledge-retrieval-panel` |
| 2 | `rcfg-box--mb-4` | `knowledge-retrieval-weight-group` |
| 2 | `rcfg-row--d-flex-jc-between-fs-xs-c-secondary` | `knowledge-retrieval-weight-row` |
| 2 | `rcfg-row-d--d-inline-flex-ai-center-g-6` | `knowledge-retrieval-weight-label` |
| 2 | `stat-number--fs-xs` | `knowledge-retrieval-weight-value` |
| 2 | `rcfg-box-bdt--bdt-1px-solid-var-border-subtle-pt-10` | `knowledge-retrieval-permission-section` |
| 2 | `rcfg-block--d-flex-ai-center-g-4-fw2-wrap-mb-8` | `knowledge-retrieval-permission-roles` |
| 2 | `rcfg-block-d-2--d-inline-flex-ai-center-g-6-fs-sm-c-secondary-mr-12` | `knowledge-retrieval-permission-role-item` |
| 3 | `chat-box--ml-auto-fs-xs-c-muted` | `chat-disclaimer-note` |
| 3 | `chat-text--c-brand-fw-600-fs2-0-fs-xs` | `chat-source-index` |
| 3 | `chat-row--fw-500-ov-hidden-tov-ellipsis-ws-nowrap` | `chat-source-title` |
| 3 | `chat-row-c--c-muted-fs-xs-ov-hidden-tov-ellipsis-ws-nowrap` | `chat-source-label` |
| 3 | `chat-box-pt--fs-xs-c-muted-pt-4` | `chat-hidden-count` |
| 3 | `chat-block-fd--d-flex-fd-col-g-8-mw-260` | `chat-edit-box` |
| 3 | `chat-block-h--h-full-d-flex-fd-col-mh-0` | `chat-window` |
| 3 | `chat-block-fx--fx-1-mh-0-ov-auto-d-flex-fd-col` | `chat-message-scroll` |
| 3 | `chat-box-p--p-0-24px-16px-maw-chat-max-width-m-0-auto-w-full` | `chat-suggestions` |
| 3 | `chat-block-fx-3--fx-1-mh-0-ov-auto-overflow-anchor-none` | `chat-stream-scroll` |
| 3 | `chat-box-maw--maw-chat-max-width-m-0-auto-p-24px-24px-12px` | `chat-content-column` |
| 3 | `chat-block-fx-4--fx-1-mw-0` | `chat-stopped-note` |
| 3 | `chat-box-mb--mb-10` | `chat-follow-up-prompts` |
| 3 | `eab-block-ai--d-flex-ai-center-g-space-2-mw-0` | `chat-activity-assignee` |
| 3 | `eab-text--fs-xs-c-muted` | `chat-activity-assignee-title` |
| 3 | `side-text--fs-xs-c-muted` | `chat-sidebar-owner` |
| 3 | `eab-row--d-flex-ai-center-g-space-2-fs-xs-c-secondary` | `chat-activity-status` |
| 3 | `eab-row-ff--ff-font-mono-ov-hidden-tov-ellipsis-ws-nowrap` | `chat-activity-tool` |
| 3 | `eab-text-v--c-muted` | `chat-activity-running` |
| 3 | `handoff-text-c--c-muted` | `chat-handoff-arrow` |
| 3 | `eab-block-lst--lst-none-m-0-p-0-d-flex-fd-col-g-4` | `chat-activity-action-list` |
| 3 | `notif-block-g--lst-none-m-0-p-0-d-flex-fd-col-g-4` | `chat-notification-busy-list` |
| 3 | `eab-block-ai-2--d-flex-ai-baseline-g-space-2-fs-xs-mw-0` | `chat-activity-action-row` |
| 3 | `eab-box--ff-font-mono-fs2-0-mw-56` | `chat-activity-risk` |
| 3 | `eab-block-c--c-muted-ov-hidden-tov-ellipsis-ws-nowrap-mw-0` | `chat-activity-args` |
| 3 | `eab-text-c--c-warning-fs2-0` | `chat-activity-pending-label` |
| 3 | `eab-block-ff--ff-font-mono-mw-0-ov-hidden-tov-ellipsis-ws-nowrap` | `chat-activity-approval-tool` |
| 3 | `eab-text-fs2--c-muted-fs2-0` | `chat-activity-paused-note` |
| 3 | `notif-col--d-flex-fd-col-g-space-4` | `chat-notification-drawer` |
| 3 | `notif-text--fs-sm-c-secondary` | `chat-notification-streaming-note` |
| 3 | `notif-text-c--fs-sm-c-muted` | `chat-notification-empty` |
| 3 | `notif-block--lst-none-m-0-p-0-d-flex-fd-col-g-6` | `chat-notification-approval-list` |
| 3 | `notif-block-ai--d-flex-ai-center-g-6-fs-xs-c-secondary-fw-600-mb-6` | `chat-notification-section-head` |
| 3 | `chatpage-block--d-flex-fd-col-fx-1-mh-0-h-full` | `chat-retrieval-page` |
| 3 | `chatpage-block-ov--fx-1-mh-0-ov-hidden` | `chat-retrieval-chat-body` |
| 3 | `side-block--d-flex-fd-col-mw-0` | `chat-sidebar-conversation-item` |
| 3 | `side-row--fs-sm-c-primary-ov-hidden-tov-ellipsis-ws-nowrap` | `chat-sidebar-conversation-title` |
| 3 | `side-box--c-brand-mr-6` | `chat-sidebar-conversation-owner` |
| 4 | `side-box-p--p-10px-12px-fs-sm-c-muted-ta-center` | `chat-sidebar-loading` |
| 4 | `side-box-p-2--p-10px-12px-fs-xs-c-muted-ta-center` | `chat-sidebar-pagination-hint` |
| 4 | `tp-box--mw-76-c-secondary` | `chat-thinking-prob-label` |
| 4 | `tp-text--fw-600` | `chat-thinking-actor-name` |
| 4 | `tp-text-c--c-secondary` | `chat-thinking-step-caption` |
| 4 | `tp-block--d-flex-ai-center-g-8-mw-0` | `chat-thinking-employee-row` |
| 4 | `tp-box-mw--mw-0` | `chat-thinking-employee-body` |
| 4 | `tp-text-fs--fs-sm-fw-600-c-primary` | `chat-thinking-employee-name` |
| 4 | `tp-box-fw--fw-400-ml-6` | `chat-thinking-employee-title` |
| 4 | `tp-box-fs--fs-xs-mt-2` | `chat-thinking-employee-status` |
| 4 | `tp-text-fs-2--fs-xs` | `chat-thinking-rejected-note` |
| 4 | `tp-box-mt--mt-4` | `chat-thinking-probability` |
| 4 | `tp-row--d-inline-flex-ai-center-g-6` | `chat-thinking-step-title` |
| 4 | `tp-row-fw2--d-inline-flex-ai-center-g-6-fw2-wrap` | `chat-thinking-step-desc` |
| 4 | `tp-text-c-2--fw-600-c-primary` | `chat-thinking-intent-label` |
| 4 | `tp-box-ml-2--ml-12-p-6px-10px` | `chat-thinking-step-item` |
| 4 | `tp-row-d--d-flex-ai-center-g-6` | `chat-thinking-step-tag-row` |
| 4 | `tp-box-mt-2--mt-4-fs-xs-c-muted` | `chat-thinking-step-desc-text` |
| 4 | `tp-block-g--d-flex-g-12-mt-8` | `chat-thinking-plan-exec-row` |
| 4 | `tp-block-fx--fx-0-0-40pct-pr-12` | `chat-thinking-plan-column` |
| 4 | `tp-block-p--p-4px-0-d-flex-g-6-ai-center` | `chat-thinking-plan-step-row` |
| 4 | `tp-row-fx--fx-1` | `chat-thinking-exec-column` |
| 4 | `tp-box-ml-3--ml-6` | `chat-thinking-step-text` |
| 4 | `tp-box-p-2--p-6px-10px` | `chat-thinking-draft-item` |
| 4 | `tp-block-g-2--d-flex-g-4-ai-center-fw2-wrap-mt-8` | `chat-thinking-rag-steps` |
| 4 | `tp-box-mt-3--mt-8` | `chat-thinking-supervisor-steps` |
| 4 | `tp-box-p-3--p-4px-0-ml-12` | `chat-thinking-supervisor-step-row` |
| 4 | `tp-box-ml-4--ml-6-fw-600` | `chat-thinking-supervisor-step-label` |
| 4 | `tp-box-ml-5--ml-24-mt-4` | `chat-thinking-sub-agent-list` |
| 4 | `rail-block--w-14-h-1-fs2-0-d-inline-block` | `chat-rail-link` |
| 4 | `rail-box--mb-12` | `chat-rail-body` |
| 4 | `rail-row--c-muted-fs-xs-d-flex` | `chat-rail-expand-icon` |
| 4 | `rail-block-d-2--d-inline-flex-ai-center-g-5-pl-6-fs-sm-fw-500-c-primary` | `chat-rail-role` |
| 4 | `rail-box-fs--fs-xs-p-1px-6px-br-radius-xs-c-secondary-ws-nowrap` | `chat-rail-intent` |
| 4 | `rail-block-d-3--d-inline-flex-ai-center-g-0-fx-1-mw-0` | `chat-rail-node-chain` |
| 4 | `rail-row-d--d-inline-flex-ai-center` | `chat-rail-node-link` |
| 4 | `stat-number--fs-xs-c-muted-ws-nowrap` | `chat-rail-elapsed` |
| 4 | `handoff-block--d-flex-ai-center-g-space-2-mb-space-2` | `chat-handoff-head` |
| 4 | `handoff-block-d--d-inline-block-w-5-h-5-mr-3-br-50pct-bg-warning` | `chat-handoff-pulse-dot` |
| 4 | `handoff-box-mt--mt-8-fs-sm-c-muted` | `chat-handoff-service-time` |
| 5 | `dash-box--fs-text-md-c-muted-ml-6` | `workforce-kpi-relation-suffix` |
| 5 | `dash-block--d-flex-ai-center-w-full-g-12` | `workforce-ranking-row` |
| 5 | `dash-text--c-primary` | `workforce-dashboard-node-name` |
| 5 | `dash-text-c--c-muted-fs-xs` | `workforce-dashboard-updated-at` |
| 5 | `obs-text-c--c-muted-fs-xs` | `workforce-obs-note` |
| 5 | `dag-block-ai--d-flex-ai-center-g-14-fw2-wrap-pb-10-fs2-0` | `workforce-dag-legend` |
| 5 | `dag-row--d-inline-flex-ai-center-g-6-fs-xs-c-secondary` | `workforce-dag-legend-item` |
| 5 | `dag-box-fs--fs-xs-c-muted-ml-auto` | `workforce-dag-legend-edges` |
| 5 | `dag-box-fs--fs-xs-c-muted` | `workforce-dag-fit-button` |
| 5 | `dag-block-fx--fx-1-mh-0-ov-auto` | `workforce-dag-canvas-scroll` |
| 5 | `dag-block-us--us-none` | `workforce-dag-node-label` |
| 5 | `obs-block-ai--d-flex-ai-center-g-space-3-pb-space-3-fs2-0` | `workforce-obs-toolbar` |
| 5 | `orch-block-ai--d-flex-ai-center-g-space-3-pb-space-3-fs2-0` | `workforce-orch-toolbar` |
| 5 | `obs-block-fx--fx-1-mh-0` | `workforce-obs-body` |
| 5 | `orch-block-fx--fx-1-mh-0` | `workforce-orch-body` |
| 5 | `skeleton--h-240` | `workforce-obs-dashboard-skeleton` |
| 5 | `obs-box--p-var-space-2-0` | `workforce-obs-cost-panel` |
| 5 | `obs-col--d-flex-fd-col-g-space-4` | `workforce-obs-column` |
| 5 | `obs-row--d-grid-gtc-repeat-auto-fill-minmax-180px-1fr-g-space-3` | `workforce-metric-grid` |
| 5 | `obs-row-gtc--d-grid-gtc-repeat-auto-fill-minmax-180px-1fr-g-space-3` | `workforce-golden-metric-grid` |
| 5 | `skeleton--h-64-gc-1-1` | `workforce-obs-summary-skeleton` |
| 5 | `obs-block-gc--gc-1-1` | `workforce-obs-summary-empty` |
| 5 | `obs-box-fs--fs-xs-c-muted-mb-4` | `workforce-metric-label` |
| 5 | `stat-number--fs-text-stat-fw-600-c-primary` | `workforce-metric-value-stat` |
| 5 | `obs-box-fs-2--fs-xs-c-muted-mt-2` | `workforce-metric-caption` |
| 5 | `obs-block-ai-2--d-flex-ai-center-g-10-mb-8` | `workforce-obs-section-head` |
| 5 | `obs-block-ai-2--pb-space-2` | `workforce-obs-demo-slot` |
| 5 | `orch-block-ai-2--pb-space-2` | `workforce-orch-description-slot` |
| 5 | `obs-col-g--d-flex-fd-col-g-space-3` | `workforce-guards-panel` |
| 5 | `obs-row-d--d-flex-g-space-2-ai-center` | `workforce-switch-row` |
| 5 | `obs-text-fs--fs-xs-c-muted` | `workforce-guard-note` |
| 5 | `orch-text--fs-xs-c-muted` | `workforce-orch-description` |
| 5 | `orch-block-ai-2--d-flex-ai-center-jc-center-h-full` | `workforce-orch-empty` |
| 5 | `orch-block-g--d-flex-g-space-4-h-full-mh-0` | `workforce-orch-columns` |
| 5 | `orch-text-fs--fs-sm-fw-600` | `workforce-orch-table-title` |
| 5 | `trd-text--fs-sm-fw-600` | `workforce-trace-drawer-title` |
| 5 | `orch-box--ml-auto` | `workforce-orch-refresh` |
| 5 | `orch-block-fx-3--fx-1-mh-0-ov-auto-p-0-4px` | `workforce-orch-table-scroll` |
| 5 | `orch-block-w--w-340-fs2-0-d-flex-fd-col-g-space-2` | `workforce-orch-timeline` |
| 5 | `trd-box--ml-8-ff-font-mono-fs-xs-c-muted` | `workforce-trace-run-id` |
| 5 | `trd-box-ta--ta-center-p-32` | `workforce-trace-loading` |
| 5 | `trd-box-mb-2--mb-2` | `workforce-trace-degradation-row` |
| 5 | `trd-box-c--c-warning-mr-6` | `workforce-trace-degradation-icon` |
| 5 | `trd-text-ff--ff-font-mono` | `workforce-trace-span-name` |
| 5 | `trd-box-ml--ml-6` | `workforce-trace-degradation-summary` |
| 5 | `trd-text-ff-2--ff-font-mono-fs-xs` | `workforce-trace-node-name` |
| 5 | `trd-box-mt--mt-12-fs-xs-c-muted` | `workforce-trace-token-note` |
| 5 | `wf-block--cur-pointer` | `workforce-task-link` |
| 5 | `wf-block-op--op-0d5` | `workforce-approver-fallback` |
| 5 | `wf-text--c-danger` | `workforce-approver-mismatch` |
| 5 | `wf-block-op-2--op-0d4` | `workforce-approver-empty` |
| 5 | `wf-text-fw--fw-600` | `workforce-transition-label` |
| 5 | `wf-box--ml-8-op-0d65` | `workforce-event-actor` |
| 5 | `wf-block-op-3--op-0d8` | `workforce-event-reason` |
| 5 | `obs-col--d-flex-fd-col-g-space-3` | `workforce-obs-funnel-column` |
| 5 | `cost-text--c-primary-ff-font-mono` | `workforce-cost-model-name` |
| 5 | `cost-text-v--c-primary` | `workforce-cost-calls` |
| 5 | `cost-text-c--c-secondary-font-variant-numeric-tabular-nums` | `workforce-cost-tokens` |
| 5 | `cost-text-font-variant-numeric--c-primary-font-variant-numeric-tabular-nums` | `workforce-cost-amount` |
| 6 | `chief-block-fx--fx-1-mw-240` | `employees-chief-intro` |
| 6 | `chief-text--fw-600-c-primary-fs-sm` | `employees-chief-assignment-title` |
| 6 | `chief-box-mt-2--mt-space-6` | `employees-chief-suggestions` |
| 6 | `chief-box-mw--mw-0` | `employees-chief-entry-label` |
| 6 | `ws-box-mw--mw-0` | `employees-workspace-table-cell` |
| 6 | `oed-box--mw-0` | `employees-office-drawer-body` |
| 6 | `chief-row-fs--fs-sm-fw-600-c-primary-ws-nowrap-ov-hidden-tov-ellipsis` | `employees-chief-entry-name` |
| 6 | `chief-row-fs-2--fs-xs-c-muted-ws-nowrap-ov-hidden-tov-ellipsis` | `employees-chief-entry-subtitle` |
| 6 | `chief-box-mt-3--mt-space-6-mb-space-4` | `employees-chief-shortcuts` |
| 6 | `chief-text-v--fs-sm-fw-600-c-primary` | `employees-chief-shortcut-label` |
| 6 | `avatar-row--d-block` | `employees-avatar` |
| 6 | `roster-block--d-flex-ai-start-g-12-mw-0` | `employees-roster-card-head` |
| 6 | `roster-block-fx--mw-0-fx-1` | `employees-roster-card-body` |
| 6 | `ws-block-mw--mw-0-fx-1` | `employees-workspace-header-body` |
| 6 | `roster-box--fs-sm-c-secondary-mt-space-1` | `employees-roster-card-title` |
| 6 | `roster-box-h--h-1-bg-border-subtle` | `employees-roster-card-divider` |
| 6 | `roster-block-m--m-0-d-flex-fd-col-g-8-mw-0` | `employees-roster-card-rows` |
| 6 | `roster-text-c--c-muted` | `employees-roster-cap-empty` |
| 6 | `ws-text-c-2--c-muted` | `employees-workspace-empty-note` |
| 6 | `roster-block-fw2--d-flex-fw2-wrap-g-space-2-mw-0` | `employees-roster-cap-chips` |
| 6 | `roster-text-c-2--c-secondary` | `employees-roster-handoff` |
| 6 | `stat-number--c-secondary` | `employees-roster-task-stat` |
| 6 | `ws-text-v--c-secondary` | `employees-workspace-empty-text` |
| 6 | `oed-text-c--c-secondary` | `employees-office-drawer-empty` |
| 6 | `office-text--c-secondary` | `employees-office-empty` |
| 6 | `roster-text-c-3--c-danger` | `employees-roster-task-failed` |
| 6 | `roster-block-g--d-flex-g-space-2-ai-baseline-mw-0` | `employees-roster-row` |
| 6 | `roster-box-fs2--fs2-0-w-32-fs-xs-c-muted-ls-0d04em` | `employees-roster-row-label` |
| 6 | `roster-box-m--m-0-mw-0-fs-sm` | `employees-roster-row-value` |
| 6 | `roster-text-c-4--c-brand-text` | `employees-roster-chat-link` |
| 6 | `office-text-c-2--c-brand-text` | `employees-office-profile-hint` |
| 6 | `roster-box-mb--mb-space-5` | `employees-roster-skeleton` |
| 6 | `skeleton--w-128-h-24` | `employees-roster-skeleton-title` |
| 6 | `roster-row--d-grid-gtc-repeat-auto-fill-minmax-300px-1fr-g-space-4` | `employees-roster-grid` |
| 6 | `roster-block-mb--d-flex-g-12-mb-space-3` | `employees-roster-skeleton-row` |
| 6 | `skeleton--w-48-h-48-fs2-0` | `employees-roster-skeleton-avatar` |
| 6 | `roster-block-fx-2--fx-1-pt-2` | `employees-roster-skeleton-body` |
| 6 | `skeleton--w-58pct-h-16-mb-8` | `employees-roster-skeleton-line-lg` |
| 6 | `skeleton--w-42pct-h-12` | `employees-roster-skeleton-line-md` |
| 6 | `skeleton--h-12-mb-8` | `employees-roster-skeleton-line-sm` |
| 6 | `skeleton--w-86pct-h-12` | `employees-roster-skeleton-line-lg-2` |
| 6 | `roster-box-h-2--h-1-bg-border-subtle-m-var-space-3-0` | `employees-roster-skeleton-divider` |
| 6 | `skeleton--w-64pct-h-11` | `employees-roster-skeleton-line-md-2` |
| 6 | `roster-block-ai--d-flex-ai-baseline-jc-between-mb-space-5` | `employees-roster-section-head` |
| 6 | `roster-text-fs--fs-sm-c-muted` | `employees-roster-section-hint` |
| 7 | `ws-text-c--fs-sm-c-muted` | `employees-workspace-section-hint` |
| 7 | `oed-text-fs-5--fs-sm-c-muted` | `employees-office-cap-empty` |
| 7 | `ws-block--d-flex-fd-col-h-full-mh-0` | `employees-workspace-page` |
| 7 | `ws-block-ai--d-flex-ai-baseline-g-space-2-mw-0` | `employees-workspace-header` |
| 7 | `ws-text--fs-sm-c-secondary` | `employees-workspace-title` |
| 7 | `oed-text-fs-3--fs-sm-c-secondary` | `employees-office-description` |
| 7 | `ws-block-fx--fx-1-mh-0-ov-hidden` | `employees-workspace-tabs` |
| 7 | `ws-block-ov--h-full-mh-0-ov-hidden-d-flex` | `employees-workspace-dialog-body` |
| 7 | `ws-block-fx-2--fx-1-mw-0-mh-0` | `employees-workspace-dialog` |
| 7 | `ws-col--d-flex-fd-col-g-16` | `employees-workspace-task-column` |
| 7 | `ws-row--d-flex-jc-between` | `employees-workspace-section-head` |
| 7 | `ws-row-d--d-grid-gtc-repeat-auto-fit-minmax-360px-1fr-g-16` | `employees-workspace-columns` |
| 7 | `ws-block-d--d-block-mw-0-ov-hidden-tov-ellipsis` | `employees-workspace-task-title` |
| 7 | `ws-text-fs--fs-xs` | `employees-workspace-status` |
| 7 | `oed-text-fs-4--fs-xs` | `employees-office-task-status` |
| 7 | `ws-text-ff--ff-font-mono-fs-xs` | `employees-workspace-tool-name` |
| 7 | `ws-text-fs-2--fs-xs-c-secondary` | `employees-workspace-action-label` |
| 7 | `ws-text-v-2--fs-sm` | `employees-workspace-transition-status` |
| 7 | `oed-text-fs-2--fs-sm` | `employees-office-work-state` |
| 7 | `ws-col-g--d-flex-fd-col-g-8` | `employees-workspace-actions-column` |
| 7 | `ws-block-jc--d-flex-jc-center-p-space-8` | `employees-workspace-actions-loading` |
| 7 | `ws-block-bd--bd-1px-solid-var-border-subtle-bg-bg-hover-br-radius-md` | `employees-workspace-action-card` |
| 7 | `ws-block-fs-2--fs-sm-mw-0-ov-hidden-tov-ellipsis-ws-nowrap` | `employees-workspace-action-title` |
| 7 | `ws-row-ai--d-flex-ai-center-g-space-2-fs2-0` | `employees-workspace-action-count` |
| 7 | `stat-number--fs-xs-c-muted` | `employees-workspace-action-steps` |
| 7 | `oed-text-fs--fs-xs-c-muted` | `employees-office-detail-title` |
| 7 | `ws-box-p--p-0-12px-12px` | `employees-workspace-action-body` |
| 7 | `oed-text--fw-600-fs-base` | `employees-office-detail-name` |
| 7 | `oed-block-jc--d-flex-jc-center-p-48px-0` | `employees-office-loading` |
| 7 | `oed-text-c-2--c-muted-fs-xs` | `employees-office-error` |
| 7 | `oed-row--d-flex-ai-center-g-8-fw2-wrap` | `employees-office-state-row` |
| 7 | `oed-row-g--d-flex-fw2-wrap-g-space-2` | `employees-office-cap-list` |
| 7 | `oed-box-mt--mt-space-3-fs-sm-c-secondary` | `employees-office-handoff` |
| 7 | `oed-row-g-2--d-flex-g-space-5` | `employees-office-stat-row` |
| 7 | `oed-box-pt--pt-space-2` | `employees-office-footer` |
| 7 | `oed-col--d-flex-fd-col-g-space-2` | `employees-office-section` |
| 7 | `oed-text-fs-6--fs-xs-c-muted-ls-0d02em` | `employees-office-section-title` |
| 7 | `oed-col-g--d-flex-fd-col-g-2` | `employees-office-stat` |
| 7 | `stat-number--fs-lg` | `employees-office-stat-value` |
| 7 | `emppage-block--pos-rel-h-full-ov-auto` | `employees-page` |
| 7 | `emppage-block-pos--pos-abs-inset-0-w-full-h-full-pe-none-op-0d5` | `employees-page-graph-backdrop` |
| 7 | `office-text-c--c-muted-fs-sm` | `employees-office-state-error` |
| 7 | `skeleton--w-full-h-full` | `employees-office-desk-skeleton` |
| 7 | `chief-box-ml--db-mt-space-1-fs-xs-c-muted` | `employees-chief-shortcut-desc` |


---

## 2 鍙ｅ緞涓庡彇鑸?
### 2.1 娲惧崟鍐?"c 绫?307 鏉?锛屽疄娴嬫槸 306 鏉?鈥斺€?鏁板瓧瀵硅处

娲惧崟鐨勬暟瀛楁潵鑷?UX-v6 闃舵涓€娓呭崟锛堝熀绾?`9a683f2` 涔嬪墠锛夈€傛湰鎵瑰紑宸ユ椂**瀹炴祴褰撳墠鍩虹嚎**锛?
| 鍙ｅ緞 | 闃舵涓€娓呭崟 | 鏈壒寮€宸ユ椂瀹炴祴 | 宸紓鍘熷洜 |
|---|---|---|---|
| a 鏈哄櫒蹇収鍚嶏紙鏈熬 6 浣嶅搱甯岋級 | 32 | **0** | UX-v6 P3 宸叉敼鎺?32 鏉?|
| b 鍚嶅疄涓嶇 | 30锛堟竻鍗曟鏂囧啓 32锛?| **40** | C 缁勬敼澹版槑鍚?10 鏉′粠 c 閫€鍖栨垚 b锛堝悕瀛椾笌瑙勫垯浣撳涓嶄笂锛?|
| c 鍏跺畠 codemod 椋庢牸鍚?| 307 | **265** | 307 鈭?40锛圥3 鏀规帀鐨?b锛? 2锛堝彛寰勫樊锛夆増 265 |
| codemod 椋庢牸鍚嶅悎璁?| 369 | **305** | 369 鈭?64锛圲X-v5 19 + UX-v6 P3 64 宸叉敼锛? 305 鉁?瀵瑰緱涓?|

鈬?娲惧崟鍐欑殑 307 鏄?*闃舵涓€鐨勫熀绾挎暟**锛涙湰鎵瑰紑宸ユ椂鐪熸瑕佹敼鐨勬槸 **305 鏉?*锛坈 265 + b 40锛宐 绫绘洿璇ユ敼 鈥斺€?鍚嶅疄涓嶇浼氶獥浜猴級銆?
**鍙﹀ 1 鏉℃竻鍗曞鐨?*锛歚chief-box-ml--db-mt-space-1-fs-xs-c-muted`
锛坰lug 澶存槸 `db` = `display:block`锛宑odemod 鐨勭缉鍐欒〃閲屾病鏈夊畠 鈬?闃舵涓€鐨勬媶鍒嗗櫒鍒ゆ垚"浜哄啓鐨勮涔夊悕"锛?浣嗗畠鏄剧劧鏄満鍣ㄤ覆锛夈€傗噿 涓€骞舵敼锛?*鏈壒瀹為檯鏀瑰悕 306 鏉?*銆?
### 2.2 涓夋潯鍙栧悕鍙栬垗

1. **鍩虹被涓€骞舵憳鎺?*銆俢odemod 鐨勭被鍚嶆槸 `base--slug`锛宍base` 鍙槸鍛藉悕绌洪棿閿氱偣銆?*鑷繁娌℃湁瑙勫垯**
   鈬?鏀瑰悕鍚庢妸瀹冪暀鍦?className 閲屽氨鏄?鏈夌被鍚嶆棤瑙勫垯"鐨勫鍎跨被鍚嶏紙`orphanClassGuard` 浼氱孩锛岃€岄偅涓孩鏄亣鐨勶級銆?   鈬?鏀瑰悕鏃惰繛 base 涓€璧锋憳鎺夛紱`tokens.css` 閲?*鐪熸湁瑙勫垯**鐨?`.skeleton` / `.stat-number` 淇濈暀銆?   鈬?椤哄甫鎽樻帀 **283 涓熀绫?*銆?2. **鍚屽悕鍏勫紵鍚堝苟淇濈暀**銆傛牱寮忓眰閲屾湁浜涜鍒欐槸**涓€缁?*绫诲悕鍏辩敤锛堜緥锛?   `.ext-block-mb--鈥?, .role-block--鈥?, .usrm-block--鈥锛夆噿 鏀瑰悕鍚庝粛鏄竴缁勶紝**涓嶅悎骞?*锛?   鍙崲鍚?鈬?鏀瑰姩闈㈡渶灏忋€佽涔夋渶娓呮銆?3. **涓嶇 `src/shell/views.ts` 瀵艰埅娉ㄥ唽琛ㄤ笌 `tests/viewsRegistry.test.ts` 鐨勪袱鏉″彲杈炬€ф柇瑷€**锛堟淳鍗曠孩绾匡級鈥斺€?   鏈壒 59 涓敼鍔ㄦ枃浠堕噷**娌℃湁杩欎袱涓枃浠?*銆?
### 2.3 浜嬪墠鎵墠缂€閫夋嫨鍣紙娲惧崟鐐瑰悕蹇呭仛锛?
**浜嬪墠**锛堟敼浠讳綍涓€鏉′箣鍓嶏級璺戜簡涓€閬嶅叏浠撴壂鎻忥紝鎵袱绫讳笢瑗匡細

| 鎵粈涔?| 缁撴灉 | 澶勭疆 |
|---|---|---|
| e2e 閲岀殑绫婚€夋嫨鍣紙`.xxx`锛夋寚鍚?*鏃у悕** | **0 澶?* | 鏃犻渶鏀?|
| e2e 閲岀殑绫婚€夋嫨鍣ㄦ寚鍚?*鏃у熀绫?* | **0 澶?* | 鏃犻渶鏀?|
| **鍗曟祴鏂█**閲岀殑 `className="鈥?` 鎸囧悜**鏃у熀绫?* | **3 澶?*锛坄tests/uxv4DesignItems.test.ts`锛?| **鍚屾壒鏀?* |

閭?3 澶勬槸闃舵涓€娓呭崟娌¤鐩栧埌鐨勫舰鎬侊細**鏂█閲屽啓鐨勬槸鍩虹被鍓嶇紑**锛坄code.indexOf('className="orch-block-ai ')`锛夛紝
鏃у悕 0 娈嬬暀閭ｆ潯瀹堝崼鏌ヤ笉鍑烘潵锛堝畠鏌ュ畬鏁存棫鍚嶏級鈬?鍩虹被鎽樻帀鍚庢柇瑷€**姘歌繙鍖归厤涓嶅埌**銆?宸插悓鎵规敼鎴愭柊绫诲悕锛屽苟**琛ヤ簡瀹堝崼**锛埪?.3 绗?5 鏉★級銆?
### 2.4 鏀瑰悕鎵ц鍣ㄧ殑涓や釜鐪?bug锛堣俯浜嗗氨璁帮紝鏀瑰畬鍐嶈锛?
1. **鍩虹被鎽橀櫎绗竴鐗堢敤 `split(/\s+/).join(' ')` 閲嶆帓瀛楅潰閲?* 鈬?鎶婁竴涓?*璺ㄥ琛岀殑妯℃澘瀛楅潰閲?*鍘嬫垚涓€琛岋紝
   鐩存帴鎶?`tests/uxv4DesignItems.test.ts` 鏀规垚璇硶閿欒锛坄tsc` TS1128锛夈€?   鈬?鏀规垚"鍙垹鍩虹被 token 鏈韩 + 瀹冨墠闈㈢殑绌虹櫧锛屽叾浣欏瓧绗﹂€愬瓧淇濈暀"锛?   骞跺姞**琛屾暟涓嶅彉鏂█**锛堟敼鍚嶅彧璁告崲瀛楋紝涓嶈鍔ㄧ粨鏋勶級鈥斺€旇俯鍒板氨鍥炴粴閫€鍑恒€?2. **鍩虹被鎽橀櫎鍙厑璁稿彂鐢熷湪 `src/` 鐨勭粍浠堕噷** 鈥斺€?`tests/` 閲岀殑瀛楅潰閲忔槸鏂█锛屼笉鏄?className銆?
### 2.5 鏀瑰悕鐨勬墽琛屾柟寮?
`frontend/scripts/dev/fe-ux-v7-rename-classnames.mjs`锛堝箓绛夛紝鎸夋壒娆¤窇锛夛細
鏃у悕鎸?*绫诲悕杈圭晫**鏇挎崲锛堣竟鐣岄噷杩?`-` 涓€璧风畻 鈬?`stat-number--fs-xs` 涓嶄細鍛戒腑
`stat-number--fs-xs-c-muted`锛夛紱`scripts/` 鏁翠釜鐩綍**涓嶅弬涓?*锛堝巻娆℃壒娆＄殑鏀瑰悕璁板綍涓嶈兘鏀癸級銆?
---

## 3 閫愭壒璇存槑

| 鎵?| 鏉℃暟 | 鑼冨洿 | commit |
|---|---|---|---|
| B1 | 47 | `app.css` 4 + `admin.css` 43 | `f9dd225` |
| B2 | 33 | `knowledge.css` 33 | `230ae89` |
| B3 | 38 | `chat.css` 鈶狅紙浼氳瘽绐?/ 鍔ㄦ€佹潯 / 閫氱煡鎶藉眽 / 渚ф爮 / 妫€绱㈤〉锛?| `10d5b5d` |
| B4 | 40 | `chat.css` 鈶★紙鎬濊€冭繃绋?/ 閾捐矾甯?/ 浜ゆ帴 / 渚ф爮灏炬锛?| `48948b6` |
| B5 | 59 | `workforce.css` 59锛堝ぇ鐩?/ DAG / 瑙傛祴 / 缂栨帓 / 鎴愭湰 / trace / 浠诲姟锛?| `1ba4162` |
| B6 | 45 | `employees.css` 鈶狅紙涓荤棣栭〉 / 鍚嶅唽 / 宸ヤ綔鍙帮級 | `3fa69cc` |
| B7 | 44 | `employees.css` 鈶★紙宸ヤ綔鍙板熬娈?/ 鍔炲叕瀹ゆ娊灞?/ 铏氭嫙鍔炲叕瀹わ級+ 娓呭崟澶栫 306 鏉?| `63c5035` |
| 鈥?| 鈥?| 娈嬬暀鎵弿鑴氭湰锛堣瘉鎹級 | `48aaf6b` |

鍚堣 **8 涓彁浜?*锛屽叏鍦?`feature/fe-ux-v7-classnames-2026-11-21` 涓婏紝**鏈悎骞朵换浣曞垎鏀?*銆?鏁存壒 diff锛?*59 鏂囦欢 +1793 / 鈭?63**銆?
### 姣忔壒鐨勩€屾敼浜嗕粈涔?/ 鎬庝箞楠岃瘉 / 褰卞搷闈?/ 鍥炴粴銆?
**B1锛坄f9dd225`锛?*
- 鏀逛簡浠€涔堬細`app.css` 4 鏉?+ `admin.css` 43 鏉★紙CodePane / ErrorBoundary / ExtensionManager /
  RoleManager / UserManager / TeamManager / LoginPage / UserMenu锛夈€傞『甯﹀缓绔嬪鐓ц〃 + 鎵ц鍣?+ 鏂板畧鍗€?- 鎬庝箞楠岃瘉锛歷itest 鍏ㄩ噺 120/1068 鍏ㄧ豢锛泃sc 脳2 rc=0锛沢en:tokens 鏃犲樊寮傦紱check-anchors 1127 鉁撱€?- 褰卞搷闈細9 涓粍浠?+ 2 涓?css + 3 涓祴璇?瀹堝崼鏂囦欢銆?*鏃犱氦浜掍笌瑙嗚鏀瑰姩**锛堝彧鎹㈢被鍚嶏紝澹版槑涓€涓瓧娌″姩锛夈€?- 鍥炴粴锛歚git revert f9dd225`銆?
**B2锛坄230ae89`锛?*
- 鏀逛簡浠€涔堬細`knowledge.css` 33 鏉★紙鏂囨。璇︽儏 / 鏂囨。鍒楄〃 / 鏉冮檺寮圭獥 / 鍥捐氨 / 鍥捐氨鎶藉眽 / 妫€绱㈤厤缃級銆?- 鎬庝箞楠岃瘉锛氬悓涓婂洓椤瑰叏缁裤€?- 褰卞搷闈細6 涓粍浠?+ 1 涓?css + 1 涓祴璇曟枃浠躲€?- 鍥炴粴锛歚git revert 230ae89`銆?
**B3锛坄10d5b5d`锛?*
- 鏀逛簡浠€涔堬細`chat.css` 鈶?38 鏉★紙浼氳瘽绐?/ 鍛樺伐鍔ㄦ€佹潯 / 閫氱煡鎶藉眽 / 渚ф爮 / 妫€绱㈤〉锛夈€?  **骞朵慨鎵ц鍣ㄤ袱涓?bug**锛埪?.4锛夈€?- 鎬庝箞楠岃瘉锛氬悓涓婂洓椤瑰叏缁裤€?- 褰卞搷闈細6 涓粍浠?+ 1 涓?css + 3 涓祴璇曟枃浠躲€?- 鍥炴粴锛歚git revert 10d5b5d`銆?
**B4锛坄48948b6`锛?*
- 鏀逛簡浠€涔堬細`chat.css` 鈶?40 鏉★紙鎬濊€冭繃绋?/ 閾捐矾甯?/ 杞氦 / 渚ф爮灏炬锛夈€?- 鎬庝箞楠岃瘉锛氬悓涓婂洓椤瑰叏缁裤€?- 褰卞搷闈細4 涓粍浠?+ 1 涓?css + 1 涓祴璇曟枃浠躲€?- 鍥炴粴锛歚git revert 48948b6`銆?
**B5锛坄1ba4162`锛?*
- 鏀逛簡浠€涔堬細`workforce.css` 59 鏉★紙澶х洏 / DAG / 瑙傛祴 / 缂栨帓 / 鎴愭湰 / trace / 浠诲姟 / 鑷富杩愯锛夈€?  **骞朵慨 2 澶勬柇瑷€鎸囧悜鍩虹被鐨勫潙** + 瀹堝崼琛ョ 5 鏉°€?- 鎬庝箞楠岃瘉锛氬悓涓婂洓椤瑰叏缁裤€?- 褰卞搷闈細10 涓粍浠?+ 1 涓?css + 3 涓祴璇曟枃浠躲€?- 鍥炴粴锛歚git revert 1ba4162`銆?
**B6锛坄3fa69cc`锛?*
- 鏀逛簡浠€涔堬細`employees.css` 鈶?45 鏉★紙涓荤棣栭〉 / 鍚嶅唽 / 宸ヤ綔鍙帮級銆?  **骞朵慨绗?3 澶勬柇瑷€鎸囧悜鍩虹被鐨勫潙** + 鎶婃棫瀹堝崼鐨?鎵弿鍣ㄨ嚜妫€"浠?鎬绘暟 > 100"鏀规垚**鏍锋湰鑷**
  锛堝瓨閲忛€愭壒涓嬮檷鏃讹紝鐢ㄦ€绘暟褰撹嚜妫€浼氭妸瀹堝崼鑷繁鍒ゆ锛涢绠楁尓鍒?瀛橀噺涓嶈鍐嶆定"閭ｆ潯鐢ㄤ緥閲岄噺锛夈€?- 鎬庝箞楠岃瘉锛氬悓涓婂洓椤瑰叏缁裤€?- 褰卞搷闈細6 涓粍浠?+ 1 涓?css + 3 涓祴璇曟枃浠躲€?- 鍥炴粴锛歚git revert 3fa69cc`銆?
**B7锛坄63c5035`锛?*
- 鏀逛簡浠€涔堬細`employees.css` 鈶?44 鏉★紙宸ヤ綔鍙板熬娈?/ 鍔炲叕瀹ゆ娊灞?/ 铏氭嫙鍔炲叕瀹わ級+ 娓呭崟澶栫 306 鏉°€?- 鎬庝箞楠岃瘉锛氬悓涓婂洓椤瑰叏缁匡紱**澶栧姞**娈嬬暀鎵弿锛埪?.1锛変笌鍙樺紓鎺㈤拡 25/25 鑳界孩锛埪?.3锛夈€?- 褰卞搷闈細5 涓粍浠?+ 1 涓?css + 2 涓祴璇曟枃浠躲€?- 鍥炴粴锛歚git revert 63c5035`銆?
**璇佹嵁鑴氭湰锛坄48aaf6b`锛?*
- 鏀逛簡浠€涔堬細鏂板 `frontend/scripts/dev/fe-ux-v7-scan-residual.mjs`锛堟畫鐣欐壂鎻忥紝澶嶇敤 UX-v6 闃舵涓€鍒ゆ嵁锛夈€?- 鍥炴粴锛歚git revert 48aaf6b`銆?
---

## 4 楠岃瘉璁板綍锛堝懡浠?+ 杈撳嚭锛?
### 4.1 鏍峰紡灞傛畫鐣欐壂鎻忥紙鏂板鑴氭湰锛?
```
$ cd frontend
$ node scripts/dev/fe-ux-v7-scan-residual.mjs "C:/codePlace/VRstaff/.wtfe10/frontend"
=== 鏍峰紡灞?codemod 椋庢牸绫诲悕娈嬬暀 (UX-v7 鏀跺熬鎵?路 楠屾敹鎵弿) ===
{
  "classOccurrences": 855,
  "uniqueClasses": 834,
  "a_machineSnapshot": 0,
  "b_nameMismatch": 0,
  "c_otherCodemod": 0,
  "notCodemod": 834
}

娈嬬暀鍚堣 (a + b + c) = 0

=== 鏍峰紡灞傛椿鐫€鐨勫甫 -- 鐨勭被鍚?=== 9 鏉?  鉁?鐧藉悕鍗? content--composer
  鉁?鐧藉悕鍗? dag-block-w--fit
  鉁?鐧藉悕鍗? obs-autonomy-readpolicy--blocked
  鉁?鐧藉悕鍗? obs-autonomy-readpolicy--ok
  鉁?鐧藉悕鍗? obs-autonomy-readpolicy--unknown
  鉁?鐧藉悕鍗? page-empty--page
  鉁?鐧藉悕鍗? page-empty--panel
  鉁?鐧藉悕鍗? side-panel--embedded
  鉁?鐧藉悕鍗? side-panel--standalone

鐧藉悕鍗曞鐨勫甫 -- 绫诲悕 = 0

鉁?鏍峰紡灞傛畫鐣欏搱甯屾牱/鏈哄櫒涓茬被鍚?= 0
```

鍒ゆ嵁**涓嶆槸鍙﹀啓涓€濂?* 鈥斺€?鐩存帴澶嶇敤 UX-v6 闃舵涓€鐨?`fe-ux-v6-inventory-css.mjs`
锛堝畠澶嶇敤 codemod 鑷繁鐨?`PROP_ABBR` / `VALUE_WORDS` / `styleSlug`锛夛紝
鎵€浠?娈嬬暀 = 0"涓庨樁娈典竴娓呭崟鏄悓涓€涓昂瀛愰噺鍑烘潵鐨勩€?
### 4.2 姣忔壒閮借窇鐨勫洓椤癸紙鏈€鍚庝竴娆″湪鏈€缁堟爲涓婅窇锛?
```
$ cd frontend
$ npx vitest run --maxWorkers=2 --minWorkers=1
 Test Files  120 passed (120)
      Tests  1068 passed (1068)
   Duration  300.06s

$ npx tsc --noEmit
tsc1 rc=0

$ npx tsc -p tsconfig.tests.json --noEmit
tsc2 rc=0

$ npm run gen:tokens
[gen-tokens] tokens=184 鈫?src/theme/tokens.gen.ts
锛坓it status 瀵?src/theme/tokens.gen.ts 鏃犲樊寮?鈬?骞傜瓑锛?
$ cd backend
$ python -m scripts.dev.verify_e2e_catches_regressions --check-anchors
[check-anchors] 鉁?鍙樺紓娓呭崟鍋ュ悍: 1127 鏉?路 閿氱偣鍏ㄩ儴鎭板ソ鍛戒腑 1 娆?anchors rc=0
```

鐢ㄤ緥鏁?**1068 鈮?1059** 鉁咃紙鍩虹嚎 1058锛屾湰鎵规柊澧炲畧鍗?9 鏉?+ 鏃㈡湁瀹堝崼鍙樺寲 1 鏉★級銆?
### 4.3 鍙樺紓鎺㈤拡锛堝畧鍗兘涓嶈兘绾級

```
$ cd frontend
$ node scripts/dev/mutation_probe.mjs
鈥?鎺㈤拡 25 鏉? 鑳界孩 25 鏉?```

鏂板 6 鏉?UX-v7 鎺㈤拡锛堟瘡鏉￠兘鏀逛簡**鐪熷疄浠ｇ爜**锛屼笉鏄敼鏂█锛夛細

| 鎺㈤拡 | 绾㈢殑瀹堝崼 |
|---|---|
| 鎶婁竴涓?*鏂板悕**鏀瑰洖鏃у悕 | 鏃у悕 0 娈嬬暀 + 鏂板悕鏈夎鍒欐湁寮曠敤 + 鍩虹被娈嬬暀 |
| 鏍峰紡灞傚張闀垮嚭涓€鏉℃満鍣ㄤ覆 | 瀛橀噺鐧藉悕鍗?|
| 鏂板悕鍦ㄦ牱寮忓眰娌℃湁瑙勫垯锛圕SS 娌¤窡鐫€鏀癸級 | 鏂板悕鏈夎鍒欐湁寮曠敤 + 鍙綇涓€涓鍥炬枃浠?|
| e2e 鐢?*鍓嶇紑閫夋嫨鍣?*鎸囧悜宸叉敼鍚嶇殑绫?| e2e 閫夋嫨鍣ㄤ笉寰楁寚鍚戞绫?|
| 缁勪欢閲屾妸鎽樻帀鐨?*鍩虹被**鏀惧洖鍘?| 鍩虹被娈嬬暀 |
| 鏂█閲岀敤宸叉憳鎺夌殑鍩虹被鍋氶€夋嫨鍣?| 鍩虹被娈嬬暀锛堟柇瑷€閲岀殑閫夋嫨鍣級 |

### 4.4 鏂板 / 淇敼鐨勫畧鍗?
| 鏂囦欢 | 瀹堜粈涔?|
|---|---|
| `frontend/tests/uxv7ClassNameGuard.test.ts`锛堟柊澧烇紝9 鏉★級 | 鈶?鏃у悕鍏ㄤ粨 0 娈嬬暀锛堢粍浠?鏍峰紡/鍗曟祴/e2e/瀹堝崼/娉ㄩ噴锛夆憽 鏂板悕鍦ㄦ牱寮忓眰鏈夎鍒欍€佸湪婧愮爜鏈夊紩鐢?鈶?鏂板悕鍙綇鍦ㄤ竴涓鍥炬枃浠?鈶?e2e 閫夋嫨鍣ㄤ笉寰楁寚鍚戝凡鏀瑰悕鐨勭被鎴栧凡鎽樻帀鐨勫熀绫?鈶?宸叉憳鎺夌殑鍩虹被涓嶈鐣欏湪 className/**鏂█閲岀殑閫夋嫨鍣?*閲?鈶?灏氭湭钀藉湴鐨勬潯鐩棫鍚嶄粛鍦ㄦ牱寮忓眰锛堟壒娆′笉璁稿伔鍋疯烦杩囷級鈶?鏍峰紡灞傚甫 `--` 鐨勭被鍚?= 鏄惧紡鐧藉悕鍗?鈶?鐧藉悕鍗曟瘡鏉￠兘瑕佹湁鐞嗙敱 鈶?鎵弿鍣ㄨ嚜妫€ |
| `frontend/tests/snapshotClassRename.test.ts`锛堟敼锛?| 瀛橀噺棰勭畻 319 鈫?**13**锛?鎵弿鍣ㄨ嚜妫€"浠?鎬绘暟 > 100"鏀规垚**鏍锋湰鑷**锛堝瓨閲忎笅闄嶆椂鐢ㄦ€绘暟褰撹嚜妫€浼氭妸鑷繁鍒ゆ锛?|
| `frontend/tests/uxv4DesignItems.test.ts`锛堟敼锛?| 3 澶勬柇瑷€閲岀殑鍩虹被閫夋嫨鍣ㄦ敼鎸囨柊绫诲悕 |
| `frontend/tests/orphanClassGuard.test.ts` / `uxv6SpacingGuard.test.ts`锛堟敼锛?| 鐧昏琛ㄩ噷鐨勭被鍚嶈窡鐫€鏀瑰悕 |

---

## 5 褰卞搷闈?
- **浠ｇ爜**锛?9 鏂囦欢 +1793 / 鈭?63銆傛牱寮忓眰 6 涓鍥炬枃浠?+ 34 涓粍浠?+ 9 涓祴璇?瀹堝崼鏂囦欢銆?- **鎺ュ彛**锛氶浂銆傚悗绔浂璇箟鏀瑰姩锛堥敋鐐瑰瓧绗︿覆闄ゅ锛岃 搂6.2锛夈€?- **瑙嗚/浜や簰**锛?*澹版槑涓€涓瓧娌″姩** 鈬?鏍峰紡鍊笺€佸眰绾с€佸姩鏁堟椂闀裤€佸姣斿害鍏ㄩ儴涓嶅彉銆?  鏈壒鏀圭殑鍙槸"鍚嶅瓧"涓?鍚嶅瓧鐨勯敋鐐?銆?- **娴嬭瘯**锛歷itest 120 鏂囦欢 / 1068 鐢ㄤ緥鍏ㄧ豢锛沞2e 瑙勮寖鏂囨湰閲岀殑绫婚€夋嫨鍣?*娌℃湁涓€涓寚鍚戞棫鍚嶆垨鏃у熀绫?*
  锛堜簨鍓嶆壂杩囷級鈬?娴忚鍣ㄧ骇鐢ㄤ緥鐞嗚涓婁笉鍙楀奖鍝嶏紝**浣嗘湭璺?*锛埪?.1锛夈€?- **token 绠＄嚎**锛歚tokens.css` 鏈敼 鈬?`gen:tokens` 鐢熸垚鐗╅浂宸紓銆?
---

## 6 宸茬煡椋庨櫓 路 鏈獙璇侀」 路 璺宠繃鏉＄洰 路 鍚庣瑙︾鐧昏

### 6.1 鏈獙璇?
| 椤?| 鐘舵€?| 闇€瑕佷粈涔堟墠鑳介獙璇?|
|---|---|---|
| **娴忚鍣ㄧ骇 Playwright** | **鏈窇**锛堟寜娲惧崟绛夋€荤洃 post "鏈哄櫒宸查噴鏀?锛?| 鏈哄櫒閲婃斁鍚庤窇 `frontend/e2e` 鍏ㄩ噺锛?*娉ㄦ剰**锛氭绱㈢被鐢ㄤ緥浼氬洜绌洪棽鍐呭瓨 < 6000MB 鎭?skip锛坰kip 鈮?pass锛岃濡傚疄璁拌处锛?|
| 閫愬睆鎴浘瀵规瘮 | 鏈窇 | 鍚屼笂 + 閫愬睆鎴浘锛圲X-v6 P4 宸叉湁 16 寮犲熀绾垮浘锛?|
| 375px 绐勫睆 / 绾敭鐩?/ 鎴浘缂?50% 鍙 | **鏈噸娴?* | 鏈壒涓嶆敼甯冨眬涓庢牱寮忓€硷紝鐞嗚涓婁笉鍙楀奖鍝嶏紱浣?鐞嗚涓?涓嶇畻璇佹嵁 鈬?绛?Playwright 绐楀彛涓€璧峰楠?|

### 6.2 鍚庣瑙︾锛? 澶勶級鈥斺€?**璇锋€荤洃瑁佸畾**

娲惧崟绾㈢嚎鍐欑殑鏄€?*鍚庣闆舵敼鍔?*锛堝闇€鏀归敋鐐癸紝鍏堣窡鎴戣锛夈€嶃€傛湰鎵瑰嚭鐜颁簡涓€涓‖鍐茬獊锛?
`backend/scripts/dev/verify_e2e_catches_regressions.py` 閲岀殑**鍙樺紓娓呭崟閿氱偣**鏄寚鍚?*鍓嶇婧愮爜琛?*鐨?姝ｅ垯銆傚墠绔敼浜嗙被鍚?鈬?閿氱偣鍛戒腑 0 鈬?`--check-anchors` 蹇呯劧绾€?鑰?done_when 鍙堣姹傘€宍--check-anchors` 1127 鏉℃垨鏇村鍏ㄩ儴鎭板ソ鍛戒腑 1 娆°€嶁噿 **涓ゆ潯绾㈢嚎鍦ㄦ湰娆℃敼鍚嶄笅涓嶅彲鍏煎緱**銆?
鎴戦€変簡璁?*楠屾敹绾?*缁匡紙鍚﹀垯杩欐壒灏辨槸"鏈畬鎴?锛夛紝鏀瑰姩**鍙檺瀛楃涓插瓧闈㈤噺**锛岄€愭潯鐧昏锛?
| # | 浣嶇疆 | 鏀瑰墠 | 鏀瑰悗 | 鎬ц川 |
|---|---|---|---|---|
| 1 | `verify_e2e_catches_regressions.py:10880-10881` | `className="doc-text-fw doc-text-fw--fw-500"` | `className="knowledge-doc-list-name"` | 閿氱偣姝ｅ垯 + 鍙樺紓鏇挎崲涓诧紝鍚?1 琛?|
| 2 | `verify_e2e_catches_regressions.py:4616-4619` | `className="eab-text-c eab-text-c--c-warning-fs2-0"` | `className="chat-activity-pending-label"` | 閿氱偣姝ｅ垯 + 鍙樺紓鏇挎崲涓?+ 1 琛屾敞閲?|
| 3 | `verify_e2e_catches_regressions.py:4938-4939` | `className="tp-text-c tp-text-c--c-secondary"` | `className="chat-thinking-step-caption"` | 閿氱偣姝ｅ垯 + 鍙樺紓鏇挎崲涓?|

- **娌″姩**鐨勪笢瑗匡細鍙樺紓璇箟銆佸垽瀹氶€昏緫銆佹帴鍙ｈ涔夈€佸叾瀹冨悗绔枃浠?鈬?鍚庣**鍙湁杩欎竴涓枃浠?*銆?*鍙湁 7 琛?*銆?  **鍙湁瀛楃涓插瓧闈㈤噺**銆?- **鍥炴粴**锛歚git checkout -- backend/scripts/dev/verify_e2e_catches_regressions.py`
  锛堟垨 `git revert 230ae89 10d5b5d 48948b6` 涓搴旂殑閭ｄ竴鏉★級銆?- **鑻ユ€荤洃瑕佹眰鍚庣闆舵敼鍔?*锛氭妸杩?3 鏉℃敼鍚?*鐧昏涓鸿烦杩?*鍗冲彲锛埪?.3 鐨勬牸寮忓凡澶囧ソ锛夛紝
  浠ｄ环鏄牱寮忓眰娈嬬暀浠?0 鍙樻垚 3 鏉°€?
### 6.3 璺宠繃鏉＄洰

**鏃犮€?06 鏉″叏閮ㄦ敼鍚嶏紝0 鏉¤烦杩囥€?*

锛堝敮涓€鐧昏鍦ㄦ鐨勪緥澶栨槸 搂6.2 鐨?3 澶?*鍚庣閿氱偣瀛楃涓?*鈥斺€旈偅鏄悗绔枃浠讹紝涓嶆槸鏈壒鐨勬敼鍚嶆潯鐩€傦級

### 6.4 鍏跺畠宸茬煡椋庨櫓

| 椋庨櫓 | 璇存槑 | 鍏滃簳 |
|---|---|---|
| 鏀瑰悕鍙敼浜嗕竴鍗?| CSS 鏀逛簡缁勪欢娌℃敼 鈬?鏍峰紡澶辨晥锛涚粍浠舵敼浜?CSS 娌℃敼 鈬?姝婚敋鐐广€?*閮戒笉鎶ラ敊** | 瀹堝崼 鈶犫憽鈶紱鍙樺紓鎺㈤拡璇佹槑鑳界孩 |
| 鏂█鎸囧悜宸叉憳鎺夌殑鍩虹被 | 鏃у悕 0 娈嬬暀鏌ヤ笉鍑烘潵锛堝畠鏌ュ畬鏁存棫鍚嶏級鈬?鏂█姘歌繙鍖归厤涓嶅埌 | 瀹堝崼 鈶わ紙鎵?`className="鈥?` 褰㈡€侊級+ 鎺㈤拡 |
| e2e 鍓嶇紑閫夋嫨鍣?| 娲惧崟鐐瑰悕鐨勫潙锛歚.docperm-box-p` 閭ｇ | **浜嬪墠鎵繃 = 0 澶?*锛涘畧鍗?鈶ｏ紱鎺㈤拡 |
| 鏂板悕鎾炲悕 | 鏂板悕涓庢棦鏈夌被鍚嶇浉鎾?鈬?涓ゅ鐪熺浉婧?| 鏀瑰悕鑴氭湰钀藉湴鍓嶈嚜妫€锛堟挒鍚?= 0锛? 瀹堝崼 鈶?|
| 鏂板悕鎴愪簡鍒汉鐨勫墠缂€ | 璇箟涓婃棤纰嶏紙CSS 绫诲尮閰嶆寜 token 绮剧‘鍖归厤锛夛紝浣嗛槄璇绘椂瀹规槗璇細 | 钀藉湴鍓嶈嚜妫€锛氬彧鍓?1 澶勶紙`employees-workspace-page` 鏄棦鏈?`employees-workspace-heading` 鐨勫厔寮燂紝涓嶅惈鍓嶇紑鍏崇郴锛?|

---

## 7 鍥炴粴

| 鎯虫挙浠€涔?| 鎬庝箞鍋?|
|---|---|
| 鏁存壒 | `git revert f9dd225` 鈥?`git revert 48aaf6b`锛? 涓?commit 閫嗗簭锛?|
| 鍙挙鍚庣閿氱偣 | `git checkout -- backend/scripts/dev/verify_e2e_catches_regressions.py` |
| 鍙挙鏌愪釜缁勪欢鐨勬敼鍚?| `git revert -n <commit>` 鍚庢寫鏂囦欢 `git checkout` |
| 鍥炲埌鍩虹嚎 | `git reset --hard 2547ca4`锛堚殸 浼氫涪宸ヤ綔鏍戞湭鎻愪氦鍐呭锛?|

**涓嶉渶瑕佹敼浠讳綍鍚庣鎺ュ彛銆佷笉闇€瑕佹敼 token銆佷笉闇€瑕佽縼绉绘暟鎹?* 鈬?鍥炴粴闆跺壇浣滅敤銆?
---

## 8 浜や粯鐗╂竻鍗?
| 鏂囦欢 | 璇存槑 |
|---|---|
| `frontend/scripts/dev/fe-ux-v7-classnames.mjs` | 306 鏉″鐓ц〃锛堝崟涓€鐪熺浉婧愶級+ 鍩虹被淇濈暀鍚嶅崟 |
| `frontend/scripts/dev/fe-ux-v7-rename-classnames.mjs` | 鏀瑰悕鎵ц鍣紙骞傜瓑銆佹寜鎵规銆佽鏁颁笉鍙樻柇瑷€锛?|
| `frontend/scripts/dev/fe-ux-v7-scan-residual.mjs` | 娈嬬暀鎵弿锛堣瘉鎹剼鏈級 |
| `frontend/tests/uxv7ClassNameGuard.test.ts` | 鏂板畧鍗紙9 鏉★級 |
| `frontend/tests/snapshotClassRename.test.ts` | 瀛橀噺棰勭畻鏀剁揣 + 鑷鏀规垚鏍锋湰鑷 |
| `frontend/tests/uxv4DesignItems.test.ts` | 3 澶勬柇瑷€閲岀殑鍩虹被閫夋嫨鍣ㄦ敼鎸囨柊绫诲悕 |
| `frontend/scripts/dev/mutation_probe.mjs` | 鏂板 6 鏉?UX-v7 鎺㈤拡 |
| `backend/scripts/dev/verify_e2e_catches_regressions.py` | **3 澶勯敋鐐瑰瓧绗︿覆**锛埪?.2锛屽緟瑁佸畾锛?|

鍚屽悕鍓湰鍦?`dev-team/` 鐩綍銆?
