#!/usr/bin/env node
/**
 * fe-ux-v6-gen-token-map.mjs — 生成 P2 的「36 条含字面量声明」token 映射表 (Markdown)
 *
 * ⭐ 为什么用脚本生成这张表:
 *   36 条里每一处都要写清「旧值 → 新 token → 视觉差多少」,
 *   手抄 36 行必然出错 (值抄错/漏行/行号漂)。
 *   ⇒ 机器从**同一份清单 JSON** 取值, 人只写「判断」(去向 + 理由)。
 *
 * 用法: node fe-ux-v6-gen-token-map.mjs <inventory.json> > token-map.rows.md
 */
import { readFileSync, writeFileSync } from 'node:fs'

const inv = JSON.parse(readFileSync(process.argv[2], 'utf8'))
const OUT = process.argv[3] || null
const lines = []
const say = (s = '') => lines.push(s)

/**
 * 处置表: key = `<文件相对 src/>:<对象名>.<键>.<属性>`
 * value = { to, delta, note }
 */
const DISPOSAL = {
  // ── CitationQualityPanel.tsx ──
  'components/CitationQualityPanel.tsx:styles.metricLabel.marginBottom': {
    to: 'var(--space-1)', delta: '0px (4px → 4px)', note: '刻度内',
  },
  'components/CitationQualityPanel.tsx:styles.metricValue.fontWeight': {
    to: 'var(--weight-display)', delta: '0 (600 → 600)', note: '刻度内',
  },
  'components/CitationQualityPanel.tsx:styles.metricValue.gap': {
    to: 'var(--space-2)', delta: '0px (8px → 8px)', note: '刻度内',
  },
  'components/CitationQualityPanel.tsx:styles.metricSub.fontWeight': {
    to: 'var(--weight-body)', delta: '+50/1000 (400 → 450)', note: '阶梯只有 450/600 两档 ⇒ 取 450; 12px 小字上不可辨',
  },
  'components/CitationQualityPanel.tsx:styles.note.marginTop': {
    to: 'var(--space-3)', delta: '0px (12px → 12px)', note: '刻度内',
  },
  'components/CitationQualityPanel.tsx:styles.note.lineHeight': {
    to: 'var(--leading-body)', delta: '-0.1 (1.6 → 1.5)', note: '正文行高刻度',
  },

  // ── DashboardView.tsx ──
  'components/DashboardView.tsx:styles.header.marginBottom': {
    to: 'var(--space-5)', delta: '0px (20px → 20px)', note: '刻度内',
  },
  'components/DashboardView.tsx:styles.title.margin': {
    to: '0', delta: '0', note: '复位值 (清浏览器默认 h2 外边距), 不是刻度值 ⇒ 保留 0',
  },
  'components/DashboardView.tsx:styles.title.fontWeight': {
    to: 'var(--weight-display)', delta: '0 (600 → 600)', note: '刻度内',
  },
  'components/DashboardView.tsx:styles.subtitle.marginTop': {
    to: 'var(--space-1)', delta: '0px (4px → 4px)', note: '刻度内',
  },
  'components/DashboardView.tsx:styles.kpiTitle.fontWeight': {
    to: 'var(--weight-body)', delta: '-50/1000 (500 → 450)', note: 'KPI 标签不是标题 (标题走 600); 取 450 ⇒ 标签与 KPI 数字(600)的层级差**拉大**而不是塌掉',
  },
  'components/DashboardView.tsx:styles.subTitle.fontWeight': {
    to: 'var(--weight-display)', delta: '0 (600 → 600)', note: '刻度内',
  },
  'components/DashboardView.tsx:styles.subTitle.marginBottom': {
    to: 'var(--space-2)', delta: '0px (8px → 8px)', note: '刻度内',
  },

  // ── DocumentManager.tsx ──
  'components/DocumentManager.tsx:styles.inner.maxWidth': {
    to: '**删除**', delta: '0 (1100px 从不生效)', note: '⭐ **评审 #14 改判**: 文档抽屉只有 560px 宽 (DRAWER_WIDTHS.document = min(560px, 100vw)), 而 DocumentManager 只在 AppDrawer 的 document 档渲染 ⇒ 这个上限**永远不生效** ⇒ 删掉 max-width, 只留 margin: 0 auto。证据写进 knowledge.css 的注释',
  },
  'components/DocumentManager.tsx:styles.title.fontWeight': {
    to: 'var(--weight-display)', delta: '0 (600 → 600)', note: '刻度内',
  },
  'components/DocumentManager.tsx:styles.subtitle.lineHeight': {
    to: 'var(--leading-body)', delta: '-0.1 (1.6 → 1.5)', note: '正文行高刻度',
  },
  'components/DocumentManager.tsx:styles.dropIcon.fontSize': {
    to: 'var(--text-2xl)', delta: '-4px (36px → 32px)', note: '⚠️ 这是**图标**尺寸 (antd 图标靠 font-size 定尺), 但字号阶梯封顶 32 ⇒ 取 --text-2xl; 空态图标小 4px 仍够分量',
  },

  // ── DocumentPreview.tsx ──
  'components/DocumentPreview.tsx:styles.body.minHeight': {
    to: '360px (保留 px)', delta: '0', note: '⚠️ **容器高度, 不是间距刻度** ⇒ 保留 px',
  },
  'components/DocumentPreview.tsx:styles.center.gap': {
    to: 'var(--space-3)', delta: '0px (12px → 12px)', note: '刻度内',
  },
  'components/DocumentPreview.tsx:styles.center.padding': {
    to: 'var(--space-12)', delta: '0px (48px → 48px)', note: '刻度内',
  },
  'components/DocumentPreview.tsx:styles.errorBox.padding': {
    to: 'var(--space-6)', delta: '0px (24px → 24px)', note: '刻度内',
  },
  'components/DocumentPreview.tsx:styles.pre.margin': {
    to: '0', delta: '0', note: '复位值, 不是刻度值 ⇒ 保留 0',
  },
  'components/DocumentPreview.tsx:styles.pre.padding': {
    to: 'var(--space-4)', delta: '0px (16px → 16px)', note: '刻度内',
  },
  'components/DocumentPreview.tsx:styles.pre.lineHeight': {
    to: 'var(--leading-body)', delta: '-0.1 (1.6 → 1.5)', note: '正文行高刻度',
  },

  // ── GraphView.tsx ──
  'components/GraphView.tsx:styles.loadingOverlay.inset': {
    to: '0', delta: '0', note: '复位值, 不是刻度值 ⇒ 保留 0',
  },
  'components/GraphView.tsx:styles.center.inset': {
    to: '0', delta: '0', note: '复位值, 不是刻度值 ⇒ 保留 0',
  },
  'components/GraphView.tsx:styles.legend.top': {
    to: 'var(--space-4)', delta: '0px (16px → 16px)', note: '刻度内',
  },
  'components/GraphView.tsx:styles.legend.right': {
    to: 'var(--space-4)', delta: '0px (16px → 16px)', note: '刻度内',
  },
  'components/GraphView.tsx:styles.legend.gap': {
    to: 'var(--space-1)', delta: '0px (4px → 4px)', note: '刻度内',
  },
  'components/GraphView.tsx:styles.legend.minWidth': {
    to: '120px (保留 px)', delta: '0', note: '⚠️ **图例容器宽度, 不是间距刻度** ⇒ 保留 px',
  },
  'components/GraphView.tsx:styles.legendTitle.fontWeight': {
    to: 'var(--weight-display)', delta: '0 (600 → 600)', note: '刻度内',
  },
  'components/GraphView.tsx:styles.legendTitle.marginBottom': {
    to: 'var(--space-1)', delta: '+2px (2px → 4px)', note: '⚠️ 2px **不在 4px 刻度上** ⇒ 归位到 --space-1 (唯一的下一档); 图例标题与条目之间多 2px',
  },

  // ── LlmCostPanel.tsx ──
  'components/LlmCostPanel.tsx:styles.metricLabel.marginBottom': {
    to: 'var(--space-1)', delta: '0px (4px → 4px)', note: '刻度内',
  },
  'components/LlmCostPanel.tsx:styles.metricValue.fontWeight': {
    to: 'var(--weight-display)', delta: '0 (600 → 600)', note: '刻度内',
  },
  'components/LlmCostPanel.tsx:styles.note.marginTop': {
    to: 'var(--space-3)', delta: '0px (12px → 12px)', note: '刻度内',
  },
  'components/LlmCostPanel.tsx:styles.note.lineHeight': {
    to: 'var(--leading-body)', delta: '-0.1 (1.6 → 1.5)', note: '正文行高刻度',
  },

  // ── ThinkingProcess.tsx (flat 形态的 23 条) ──
  // ⭐ 这 23 条**阶段一漏数了**: 清单脚本在 flat 分支把 needsToken 的
  //   "属性名"参数传成了"值" ⇒ 属性正则一条都匹配不上 ⇒ flat 形态的字面量
  //   从来没被数进去 (阶段一的"36 条"是**少算**的)。已修 (见
  //   fe-ux-v6-inventory-styles.mjs 的 flat 分支)。
  'components/ThinkingProcess.tsx:containerStyle.marginBottom': {
    to: 'var(--space-3)', delta: '+2px (10px → 12px)', note: '评审 22:55 的映射: 10px → --space-3(12px) 或 --space-2(8px) 取视觉最近 ⇒ 本批统一"等距取更宽"',
  },
  'components/ThinkingProcess.tsx:headerStyle.fontWeight': {
    to: 'var(--weight-display)', delta: '0 (600 → 600)', note: '刻度内',
  },
  'components/ThinkingProcess.tsx:headerStyle.marginBottom': {
    to: 'var(--space-2)', delta: '+2px (6px → 8px)', note: '评审 22:55 的映射: 6px → 4 或 8 ⇒ 取 8 (等距取更宽)',
  },
  'components/ThinkingProcess.tsx:headerStyle.gap': {
    to: 'var(--space-2)', delta: '+2px (6px → 8px)', note: '同上',
  },
  'components/ThinkingProcess.tsx:subHeaderStyle.fontWeight': {
    to: 'var(--weight-display)', delta: '0 (600 → 600)', note: '刻度内',
  },
  'components/ThinkingProcess.tsx:subHeaderStyle.marginBottom': {
    to: 'var(--space-2)', delta: '+2px (6px → 8px)', note: '同上',
  },
  'components/ThinkingProcess.tsx:stepRowStyle.gap': {
    to: 'var(--space-2)', delta: '+2px (6px → 8px)', note: '同上',
  },
  'components/ThinkingProcess.tsx:stepRowStyle.lineHeight': {
    to: 'var(--leading-body)', delta: '0 (1.5 → 1.5)', note: '刻度内',
  },
  'components/ThinkingProcess.tsx:stepBlockStyle.marginBottom': {
    to: 'var(--space-2)', delta: '+2px (6px → 8px)', note: '同上',
  },
  'components/ThinkingProcess.tsx:stepIndexStyle.fontWeight': {
    to: 'var(--weight-display)', delta: '0 (600 → 600)', note: '刻度内',
  },
  'components/ThinkingProcess.tsx:stepDescStyle.marginLeft': {
    to: 'var(--space-1)', delta: '+2px (2px → 4px)', note: '评审 22:55 的映射: 2px → 4 (归 0 会切字)',
  },
  'components/ThinkingProcess.tsx:detailBoxStyle.marginTop': {
    to: 'var(--space-1)', delta: '0px (4px → 4px)', note: '刻度内',
  },
  'components/ThinkingProcess.tsx:detailBoxStyle.marginLeft': {
    to: 'var(--space-6)', delta: '+2px (22px → 24px)', note: '评审 22:55 的映射: 22px → --space-6(24px)',
  },
  'components/ThinkingProcess.tsx:detailRowStyle.gap': {
    to: 'var(--space-2)', delta: '0px (8px → 8px)', note: '刻度内',
  },
  'components/ThinkingProcess.tsx:detailKeyStyle.minWidth': {
    to: '72px (保留 px)', delta: '0', note: '⚠️ 键名列宽是**容器尺寸** ⇒ 保留 px',
  },
  'components/ThinkingProcess.tsx:probRowStyle.gap': {
    to: 'var(--space-2)', delta: '0px (8px → 8px)', note: '刻度内',
  },
  'components/ThinkingProcess.tsx:probTrackStyle.height': {
    to: '5px (保留 px)', delta: '0', note: '⚠️ 概率条是 5px 细条, 改刻度会变成另一根条 ⇒ 保留 px',
  },
  'components/ThinkingProcess.tsx:probTrackStyle.borderRadius': {
    to: 'var(--radius-xs)', delta: '-1px (3px → 2px)', note: '⭐ **守卫强制**: 样式层的 border-radius 不许字面量 (tests/antdComponentTokens.test.ts F7-c) ⇒ 取 --radius-xs (2px)',
  },
  'components/ThinkingProcess.tsx:probValueStyle.minWidth': {
    to: '30px (保留 px)', delta: '0', note: '⚠️ 数值列宽是**容器尺寸** ⇒ 保留 px',
  },
  'components/ThinkingProcess.tsx:probHintStyle.marginTop': {
    to: 'var(--space-1)', delta: '+2px (2px → 4px)', note: '评审 22:55 的映射: 2px → 4',
  },
  'components/ThinkingProcess.tsx:probHintStyle.lineHeight': {
    to: 'var(--leading-body)', delta: '-0.1 (1.4 → 1.5)', note: '正文行高刻度',
  },
  'components/ThinkingProcess.tsx:streamingBoxStyle.gap': {
    to: 'var(--space-2)', delta: '+2px (6px → 8px)', note: '评审 22:55 的映射: 6px → 4 或 8 ⇒ 取 8',
  },
  'components/ThinkingProcess.tsx:streamingBoxStyle.marginBottom': {
    to: 'var(--space-3)', delta: '+2px (10px → 12px)', note: '评审 22:55 的映射: 10px → 12 或 8 ⇒ 取 12',
  },
}

const rows = []
let missing = 0
for (const obj of inv.styleObjects) {
  for (const leaf of obj.leaves) {
    if (!leaf.needsToken || !leaf.needsToken.length) continue
    const key = obj.shape === 'flat'
      ? `${obj.file.replace('src/', '')}:${obj.name}.${leaf.key}`
      : `${obj.file.replace('src/', '')}:${obj.name}.${leaf.owner ?? ''}.${leaf.key}`
    const d = DISPOSAL[key]
    if (!d) {
      missing += 1
      rows.push({ key, value: leaf.value, to: '**⚠️ 未登记**', delta: '-', note: '这张表漏了这一条' })
      continue
    }
    rows.push({ key, value: leaf.value, to: d.to, delta: d.delta, note: d.note })
  }
}

say(`| # | 位置 (文件:对象.键.属性) | 旧值 | 新值 (token) | 视觉差 | 依据 |`)
say(`|---|---|---|---|---|---|`)
rows.forEach((r, i) => {
  say(`| ${i + 1} | \`${r.key}\` | \`${r.value}\` | \`${r.to}\` | ${r.delta} | ${r.note} |`)
})
say(``)
say(`合计 ${rows.length} 条; 未登记 ${missing} 条。`)

// 统计
const byToken = {}
for (const r of rows) {
  const k = r.to.replace(/\s*\(.*\)$/, '')
  byToken[k] = (byToken[k] || 0) + 1
}
say(``)
say(`按去向统计:`)
for (const [k, v] of Object.entries(byToken).sort((a, b) => b[1] - a[1])) say(`  ${k}: ${v}`)

const text = lines.join('\n')
if (OUT) writeFileSync(OUT, text, 'utf8')
else console.log(text)
process.exit(missing ? 1 : 0)
