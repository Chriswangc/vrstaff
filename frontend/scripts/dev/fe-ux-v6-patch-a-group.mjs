#!/usr/bin/env node
/**
 * fe-ux-v6-patch-a-group.mjs — UX-v6 P2 (A 组): 模块级样式对象收编进样式层
 *
 * ⭐ 搬法 (阶段一 §2.6 的两条路线):
 *   · map 形态 (6 个对象 / 46 个语义键): 每个语义键 ⇒ 一条类名, 规则体写死,
 *     组件改成 className。
 *   · flat 形态 (17 个对象, 全在 ThinkingProcess.tsx): 一个对象一条类名。
 *     阶段一判为"运行时"的 3 条叶子 (detailBoxStyle.borderLeft /
 *     streamingBoxStyle.background / streamingBoxStyle.border) 实测是模块常量
 *     COLORS.primary / subtle / border, 值就是 var(--brand) / var(--bg-hover) /
 *     var(--border-default) ⇒ **静态**, 直接写进 CSS, 不新增 cssVars 站点。
 *
 * ⭐ 为什么每条替换都带命中次数:
 *   少改一处 = 样式对象还留在组件里 (验收数不对);
 *   多改一处 = 改到了别的东西 ⇒ 命中数 ≠ 1 直接退出非 0。
 *
 * 用法: node fe-ux-v6-patch-a-group.mjs <frontend-root>
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const FRONTEND = process.argv[2] || 'C:/codePlace/VRstaff/.wtfe8/frontend'

/** 读文件 */
function read(rel) {
  return readFileSync(join(FRONTEND, rel), 'utf8')
}

/**
 * 删掉一个模块级 const 对象声明 (从 `const <name>` 到配对的 `}`)。
 * @returns 删掉后的文本; 找不到或配对失败时抛错。
 */
function dropConst(text, name) {
  const re = new RegExp(`^const ${name}(?::[^=]+)?= \\{`, 'm')
  const m = re.exec(text)
  if (!m) throw new Error(`找不到 const ${name} 的声明`)
  const open = text.indexOf('{', m.index)
  let depth = 0
  let end = -1
  for (let i = open; i < text.length; i += 1) {
    if (text[i] === '{') depth += 1
    else if (text[i] === '}') {
      depth -= 1
      if (depth === 0) { end = i; break }
    }
  }
  if (end < 0) throw new Error(`const ${name} 的花括号没配对`)
  // 连同后面的空行一起删掉
  let tail = end + 1
  while (text[tail] === '\r' || text[tail] === '\n') tail += 1
  return text.slice(0, m.index) + text.slice(tail)
}

// ============================================================
// 作业表
// ============================================================

const JOBS = [
  // ────────────────────────── CitationQualityPanel.tsx ──────────────────────────
  {
    tsx: 'src/components/CitationQualityPanel.tsx',
    css: 'src/styles/views/workforce.css',
    // 期望命中次数 (来自阶段一清单)
    expect: {
      'styles.cardExtra': 1,
      'styles.metricLabel': 3,
      'styles.metricValue': 3,
      'styles.metricSub': 2,
      'styles.note': 1,
    },
    map: {
      'styles.cardExtra': 'cqp-card-extra',
      'styles.metricLabel': 'cqp-metric-label',
      'styles.metricValue': 'cqp-metric-value',
      'styles.metricSub': 'cqp-metric-sub',
      'styles.note': 'cqp-note',
    },
    drop: ['styles'],
    cssBlock: `
/* ============================================================
   CitationQualityPanel.tsx — 引用质量面板 (UX-v6 P2: 模块级样式对象收编)
   ------------------------------------------------------------
   ⭐ 这些声明原来住在一个 \`const styles = {...}\` 里 (组件内联样式)。
   ⇒ 现在声明住在样式层, 组件只留 className —— 改样式不用再动组件。
   ============================================================ */
.cqp-card-extra
{
  font-size: var(--text-xs);
  color: var(--text-tertiary);
}

.cqp-metric-label
{
  font-size: var(--text-xs);
  color: var(--text-tertiary);
  margin-bottom: var(--space-1);
}

.cqp-metric-value
{
  font-size: var(--text-stat);
  font-weight: var(--weight-display);
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.cqp-metric-sub
{
  font-size: var(--text-xs);
  font-weight: var(--weight-body);
  color: var(--text-tertiary);
}

.cqp-note
{
  margin-top: var(--space-3);
  font-size: var(--text-xs);
  color: var(--text-tertiary);
  line-height: var(--leading-body);
}
`,
  },

  // ────────────────────────── LlmCostPanel.tsx ──────────────────────────
  {
    tsx: 'src/components/LlmCostPanel.tsx',
    css: 'src/styles/views/workforce.css',
    expect: {
      'styles.cardExtra': 1,
      'styles.metricLabel': 4,
      'styles.metricValue': 4,
      'styles.note': 1,
    },
    map: {
      'styles.cardExtra': 'cost-card-extra',
      'styles.metricLabel': 'cost-metric-label',
      'styles.metricValue': 'cost-metric-value',
      'styles.note': 'cost-note',
    },
    drop: ['styles'],
    cssBlock: `
/* ============================================================
   LlmCostPanel.tsx — LLM 成本账目面板 (UX-v6 P2: 模块级样式对象收编)
   ============================================================ */
.cost-card-extra
{
  font-size: var(--text-xs);
  color: var(--text-tertiary);
}

.cost-metric-label
{
  font-size: var(--text-xs);
  color: var(--text-tertiary);
  margin-bottom: var(--space-1);
}

.cost-metric-value
{
  font-size: var(--text-stat);
  font-weight: var(--weight-display);
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
  display: flex;
  align-items: center;
}

.cost-note
{
  margin-top: var(--space-3);
  font-size: var(--text-xs);
  color: var(--text-tertiary);
  line-height: var(--leading-body);
}
`,
  },

  // ────────────────────────── DashboardView.tsx ──────────────────────────
  {
    tsx: 'src/components/DashboardView.tsx',
    css: 'src/styles/views/workforce.css',
    expect: {
      'styles.page': 2,
      'styles.center': 1,
      'styles.header': 1,
      'styles.title': 1,
      'styles.subtitle': 1,
      'styles.kpiTitle': 4,
      'styles.cardExtra': 6,
      'styles.subTitle': 2,
    },
    map: {
      'styles.page': 'dash-page',
      'styles.center': 'dash-center',
      'styles.header': 'dash-header',
      'styles.title': 'dash-title',
      'styles.subtitle': 'dash-subtitle',
      'styles.kpiTitle': 'dash-kpi-title',
      'styles.cardExtra': 'dash-card-extra',
      'styles.subTitle': 'dash-section-title',
    },
    drop: ['styles'],
    cssBlock: `
/* ============================================================
   DashboardView.tsx — 运行大盘 (UX-v6 P2: 模块级样式对象收编)
   ============================================================ */
.dash-page
{
  overflow: auto;
  height: 100%;
  background: var(--bg-app);
}

.dash-header
{
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  margin-bottom: var(--space-5);
}

.dash-title
{
  margin: 0;
  font-size: var(--text-xl);
  font-weight: var(--weight-display);
  color: var(--text-primary);
  letter-spacing: -0.01em;
}

.dash-subtitle
{
  font-size: var(--text-sm);
  color: var(--text-tertiary);
  margin-top: var(--space-1);
  display: block;
}

.dash-kpi-title
{
  font-size: var(--text-sm);
  color: var(--text-secondary);
  font-weight: var(--weight-body);
}

.dash-card-extra
{
  font-size: var(--text-xs);
  color: var(--text-tertiary);
}

.dash-section-title
{
  font-size: var(--text-sm);
  font-weight: var(--weight-display);
  color: var(--text-secondary);
  margin-bottom: var(--space-2);
  letter-spacing: 0.2px;
}

.dash-center
{
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
}
`,
  },

  // ────────────────────────── DocumentManager.tsx ──────────────────────────
  {
    tsx: 'src/components/DocumentManager.tsx',
    css: 'src/styles/views/knowledge.css',
    expect: {
      'styles.container': 1,
      'styles.inner': 1,
      'styles.title': 1,
      'styles.subtitle': 1,
      'styles.dropZoneContent': 1,
      'styles.dropIcon': 1,
      'styles.dropText': 1,
      'styles.dropHint': 1,
      'styles.processingTip': 1,
    },
    map: {
      'styles.container': 'doc-page',
      'styles.inner': 'doc-page-inner',
      'styles.title': 'doc-page-title',
      'styles.subtitle': 'doc-page-subtitle',
      'styles.dropZoneContent': 'doc-dropzone',
      'styles.dropIcon': 'doc-drop-icon',
      'styles.dropText': 'doc-drop-text',
      'styles.dropHint': 'doc-drop-hint',
      'styles.processingTip': 'doc-processing-tip',
    },
    // ⚠️ styles.dragger **不搬** —— 它是 antd <Dragger> 的 style prop:
    //   antd 的 CSS-in-JS 给 `.ant-upload-wrapper .ant-upload-drag` 写了
    //   background / border / border-radius, 悬停态还有更高特异性的描边色;
    //   内联样式压得住它, 单类名压不住 ⇒ 搬进类名等于把 antd 的默认描边
    //   (灰实线 + 品牌色悬停) 放回来。
    //   ⇒ 这一处登记为**豁免**(见 inlineStyleBudget.test.ts 的 EXCEPTIONS
    //   与交付报告「豁免 #1」), 声明仍以内联对象字面量给出。
    extra: [
      [
        'style={styles.dragger}',
        `style={{
              background: 'var(--bg-canvas)',
              border: '1px dashed var(--border-strong)',
              borderRadius: 'var(--radius-lg)',
              marginBottom: 'var(--space-6)',
              padding: 'var(--space-8) var(--space-6)',
            }}`,
      ],
    ],
    drop: ['styles'],
    cssBlock: `
/* ============================================================
   DocumentManager.tsx — 知识库文档管理 (UX-v6 P2: 模块级样式对象收编)
   ============================================================ */
.doc-page
{
  padding: var(--space-6);
  height: 100%;
  overflow-y: auto;
}

.doc-page-inner
{
  /* ⚠️ 1100px 是**容器宽度**不是间距刻度 ⇒ 保留 px (见 P2 token 映射表 #14)。
     备注: 文档抽屉只有 560px 宽 ⇒ 这个上限当前永远不生效 (死约束)。 */
  max-width: 1100px;
  margin: 0 auto;
}

.doc-page-title
{
  font-size: var(--text-xl);
  font-weight: var(--weight-display);
  margin-bottom: var(--space-1);
}

.doc-page-subtitle
{
  color: var(--text-tertiary);
  font-size: var(--text-sm);
  margin-bottom: var(--space-5);
  line-height: var(--leading-body);
}

.doc-dropzone
{
  text-align: center;
}

.doc-drop-icon
{
  /* 36px → 32px: 字号阶梯封顶 32 (见 P2 token 映射表 #17) */
  font-size: var(--text-2xl);
  color: var(--text-tertiary);
  margin-bottom: var(--space-2);
}

.doc-drop-text
{
  font-size: var(--text-md);
  color: var(--text-primary);
  margin-bottom: var(--space-1);
}

.doc-drop-hint
{
  font-size: var(--text-xs);
  color: var(--text-tertiary);
}

.doc-processing-tip
{
  margin-top: var(--space-3);
  font-size: var(--text-sm);
  color: var(--text-secondary);
  text-align: center;
}
`,
  },

  // ────────────────────────── DocumentPreview.tsx ──────────────────────────
  {
    tsx: 'src/components/DocumentPreview.tsx',
    css: 'src/styles/views/knowledge.css',
    expect: {
      'styles.body': 2,
      'styles.center': 1,
      'styles.loadingText': 1,
      'styles.errorBox': 2,
      'styles.frame': 2,
      'styles.scrollArea': 1,
      'styles.pre': 1,
    },
    map: {
      'styles.body': 'doc-preview-body',
      'styles.center': 'doc-preview-center',
      'styles.loadingText': 'doc-preview-loading-text',
      'styles.errorBox': 'doc-preview-error',
      'styles.frame': 'doc-preview-frame',
      'styles.scrollArea': 'doc-preview-scroll',
      'styles.pre': 'doc-preview-pre',
    },
    drop: ['styles'],
    cssBlock: `
/* ============================================================
   DocumentPreview.tsx — 文档原文件预览 (UX-v6 P2: 模块级样式对象收编)
   ============================================================ */
.doc-preview-body
{
  /* ⚠️ 360px 是**容器高度**不是间距刻度 ⇒ 保留 px (见 P2 token 映射表 #18) */
  min-height: 360px;
  max-height: 70vh;
  display: flex;
  flex-direction: column;
}

.doc-preview-center
{
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  padding: var(--space-12);
}

.doc-preview-loading-text
{
  font-size: var(--text-sm);
  color: var(--text-tertiary);
}

.doc-preview-error
{
  padding: var(--space-6);
  text-align: center;
  /* ⭐ 凹陷面用 --bg-hover, **不是** --bg-subtle ——
     浅色主题下 --bg-subtle 就是白(#FFFFFF), 而这里浮在白面板上
     ⇒ 白卡涂白 = 隐形 (tokens.css 纪律 2)。 */
  background: var(--bg-hover);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
}

.doc-preview-frame
{
  width: 100%;
  height: 70vh;
  border: none;
  border-radius: var(--radius-lg);
  background: var(--bg-canvas);
}

.doc-preview-scroll
{
  flex: 1;
  overflow-y: auto;
  padding: 8px 4px;
}

.doc-preview-pre
{
  flex: 1;
  overflow-y: auto;
  margin: 0;
  padding: var(--space-4);
  /* ⭐ 代码块是**凹陷面** ⇒ 用 --bg-hover(tokens.css 纪律 2 明写"代码块");
     此前用 --bg-subtle = 白 ⇒ 落在白面板上等于没画底。 */
  background: var(--bg-hover);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
  font-family: var(--font-mono, monospace);
  font-size: var(--text-sm);
  line-height: var(--leading-body);
  white-space: pre-wrap;
  word-break: break-word;
}
`,
  },

  // ────────────────────────── GraphView.tsx ──────────────────────────
  {
    tsx: 'src/components/GraphView.tsx',
    css: 'src/styles/views/knowledge.css',
    expect: {
      'styles.layout': 1,
      'styles.toolbar': 1,
      'styles.stats': 1,
      'styles.canvasWrap': 1,
      'styles.loadingOverlay': 1,
      'styles.center': 1,
      'styles.canvas': 1,
      'styles.legend': 1,
      'styles.legendTitle': 1,
      'styles.attrRow': 1,
      'styles.attrKey': 1,
      'styles.neighborRow': 1,
    },
    map: {
      'styles.layout': 'graph-layout',
      'styles.toolbar': 'graph-toolbar',
      'styles.stats': 'graph-stats',
      'styles.canvasWrap': 'graph-canvas-wrap',
      'styles.loadingOverlay': 'graph-loading-overlay',
      'styles.center': 'graph-center',
      'styles.canvas': 'graph-canvas',
      'styles.legend': 'graph-legend',
      'styles.legendTitle': 'graph-legend-title',
      'styles.attrRow': 'graph-attr-row',
      'styles.attrKey': 'graph-attr-key',
      'styles.neighborRow': 'graph-neighbor-row',
    },
    drop: ['styles'],
    cssBlock: `
/* ============================================================
   GraphView.tsx — 知识图谱 (UX-v6 P2: 模块级样式对象收编)
   ============================================================ */
.graph-layout
{
  display: flex;
  flex-direction: column;
  height: 100%;
  /* ⭐ 浅色主题下, 图谱是一张**浮在浅灰画布上的白卡**(工具条 + 画布合成
     一张卡: 工具条只有上/左/右边, 画布只有下/左/右边)。
     暗色版是全出血的 —— 那时 bg-canvas 与 bg-app 只差一点点, 看不出接缝;
     浅色下全出血的白会顶到视口边缘, 失去边界。 */
  padding: var(--space-4);
  background: var(--bg-app);
  box-sizing: border-box;
}

.graph-toolbar
{
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-4);
  background: var(--bg-canvas);
  border: 1px solid var(--border-default);
  border-bottom: none;
  border-radius: var(--radius-lg) var(--radius-lg) 0 0;
  flex-shrink: 0;
}

.graph-stats
{
  font-size: var(--text-xs);
  color: var(--text-tertiary);
}

.graph-canvas-wrap
{
  flex: 1;
  position: relative;
  background: var(--bg-canvas);
  border: 1px solid var(--border-default);
  border-radius: 0 0 var(--radius-lg) var(--radius-lg);
  overflow: hidden;
}

.graph-loading-overlay
{
  position: absolute;
  inset: 0;
  z-index: 10;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  /* ⚠️ 原值 rgba(255,255,255,0.85) 是**硬编码白色** —— 暗色模式下加载
     图谱会先闪一整块白屏, 再变成黑底, 视觉上像闪退。
     --bg-glass 亮暗双主题都已正确定义 (亮 rgba(255,255,255,.72) / 暗 rgba(9,9,11,.72))。 */
  background: var(--bg-glass);
}

.graph-center
{
  position: absolute;
  inset: 0;
  z-index: 10;
  display: flex;
  align-items: center;
  justify-content: center;
}

.graph-canvas
{
  width: 100%;
  height: 100%;
}

.graph-legend
{
  position: absolute;
  top: var(--space-4);
  right: var(--space-4);
  padding: var(--space-3);
  background: var(--bg-canvas);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-md);
  /* 2026-11-07: 1000 与 antd Drawer 同值, 靠 DOM 顺序裁决 —— 收敛到 20:
     容器内仍压住 G6 画布与 loading 层(10), 又绝不与任何抽屉平级。 */
  z-index: 20;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  /* ⚠️ 120px 是**图例容器宽度**不是间距刻度 ⇒ 保留 px (见 P2 token 映射表 #30) */
  min-width: 120px;
  max-height: calc(100% - 32px);
  overflow-y: auto;
}

.graph-legend-title
{
  font-size: var(--text-xs);
  color: var(--text-tertiary);
  font-weight: var(--weight-display);
  /* 2px → 4px: 2px 不在 4px 刻度上 (见 P2 token 映射表 #32) */
  margin-bottom: var(--space-1);
  letter-spacing: 0.3px;
}

.graph-attr-row
{
  margin-bottom: var(--space-2);
  font-size: var(--text-sm);
}

.graph-attr-key
{
  color: var(--text-tertiary);
  margin-right: var(--space-2);
  font-size: var(--text-xs);
}

.graph-neighbor-row
{
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 6px 0;
  font-size: var(--text-sm);
  border-bottom: 1px solid var(--border-subtle);
}
`,
  },

  // ────────────────────────── ThinkingProcess.tsx ──────────────────────────
  {
    tsx: 'src/components/ThinkingProcess.tsx',
    css: 'src/styles/views/chat.css',
    expect: {
      containerStyle: 7,
      headerStyle: 7,
      subHeaderStyle: 2,
      stepRowStyle: 1,
      stepBlockStyle: 1,
      stepIndexStyle: 1,
      miniTagStyle: 4,
      stepDescStyle: 2,
      detailBoxStyle: 9,
      detailRowStyle: 1,
      detailKeyStyle: 3,
      detailValStyle: 1,
      probRowStyle: 1,
      probTrackStyle: 1,
      probValueStyle: 1,
      probHintStyle: 1,
      streamingBoxStyle: 1,
    },
    map: {
      containerStyle: 'tp-process-container',
      headerStyle: 'tp-process-header',
      subHeaderStyle: 'tp-process-subheader',
      stepRowStyle: 'tp-step-row',
      stepBlockStyle: 'tp-step-block',
      stepIndexStyle: 'tp-step-index',
      miniTagStyle: 'tp-mini-tag',
      stepDescStyle: 'tp-step-desc',
      detailBoxStyle: 'tp-detail-box',
      detailRowStyle: 'tp-detail-row',
      detailKeyStyle: 'tp-detail-key',
      detailValStyle: 'tp-detail-val',
      probRowStyle: 'tp-prob-row',
      probTrackStyle: 'tp-prob-track',
      probValueStyle: 'tp-prob-value',
      probHintStyle: 'tp-prob-hint',
      streamingBoxStyle: 'tp-streaming-box',
    },
    // probLabelStyle / probFillStyle 是**死对象**(定义了但没人引用) ⇒ 直接删
    drop: [
      'containerStyle',
      'headerStyle',
      'subHeaderStyle',
      'stepRowStyle',
      'stepBlockStyle',
      'stepIndexStyle',
      'miniTagStyle',
      'stepDescStyle',
      'detailBoxStyle',
      'detailRowStyle',
      'detailKeyStyle',
      'detailValStyle',
      'probRowStyle',
      'probLabelStyle',
      'probTrackStyle',
      'probFillStyle',
      'probValueStyle',
      'probHintStyle',
      'streamingBoxStyle',
    ],
    cssBlock: `
/* ============================================================
   ThinkingProcess.tsx — 思考过程 (UX-v6 P2: 模块级样式对象收编)
   ------------------------------------------------------------
   ⚠️ 容器刻意**没有**边框和底色了。
     原来是一个 \`1px dashed\` + 灰底的独立盒子, 视觉上等于"这块信息是外挂的、
     可折叠的、不重要"。现在思考详情是 TraceRail 展开态的**内容区**,
     外框由链路带提供 —— 虚线盒与链路带首尾相接, 变成两个套在一起的框。
   ============================================================ */
.tp-process-container
{
  padding: 2px 0;
  margin-bottom: 10px;
  font-size: var(--text-sm);
}

.tp-process-header
{
  font-size: var(--text-xs);
  font-weight: var(--weight-display);
  color: var(--text-tertiary);
  letter-spacing: 0.4px;
  margin-bottom: 6px;
  display: flex;
  align-items: center;
  gap: 6px;
  /* ⚠️ 原来这里有 textTransform: uppercase —— 中文没有大写形式,
     这条 CSS 对本组件唯一的实际使用者(中文标签)是纯噪音。 */
}

.tp-process-subheader
{
  font-size: var(--text-xs);
  font-weight: var(--weight-display);
  color: var(--text-secondary);
  margin-bottom: 6px;
}

.tp-step-row
{
  display: flex;
  align-items: flex-start;
  gap: 6px;
  color: var(--text-secondary);
  line-height: var(--leading-body);
  padding: 2px 0;
}

.tp-step-block
{
  margin-bottom: 6px;
}

.tp-step-index
{
  color: var(--brand);
  font-weight: var(--weight-display);
  flex-shrink: 0;
}

/* ⭐ 用 .ant-tag 复合选择器 (0,2,0) 压过 antd 的 .ant-tag (0,1,0):
   antd 给 Tag 定了 line-height: 20px / padding-inline / margin-inline-end,
   而这个"迷你意图标签"要的是更紧凑的一档 —— 组件内联样式时代是内联压 antd,
   搬进类名后必须靠特异性保住。 */
.ant-tag.tp-mini-tag
{
  margin: 0 0 0 4px;
  font-size: var(--text-xs);
  line-height: var(--leading-body);
  padding: 0 4px;
}

.tp-step-desc
{
  color: var(--text-tertiary);
  font-size: var(--text-xs);
  margin-left: 2px;
}

.tp-detail-box
{
  margin-top: 4px;
  margin-left: 22px;
  padding: 6px 8px;
  /* ⚠️ 原来这里写的是 \`2px solid \${COLORS.primary}\` —— COLORS.primary
     就是 'var(--brand)' (模块常量) ⇒ 静态, 直接落成 token 引用。 */
  border-left: 2px solid var(--brand);
  /* ⚠️ 浅色下凹陷面用 bg-hover —— bg-subtle 是白, 白卡上白底等于没底 */
  background: var(--bg-hover);
  border-radius: var(--radius-lg);
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.tp-detail-row
{
  display: flex;
  align-items: baseline;
  gap: 8px;
  padding: 1px 0;
  flex-wrap: wrap;
}

.tp-detail-key
{
  color: var(--text-tertiary);
  min-width: 72px;
  flex-shrink: 0;
}

.tp-detail-val
{
  flex: 1;
  color: var(--text-primary);
}

.tp-prob-row
{
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 1px 0;
}

.tp-prob-track
{
  flex: 1;
  height: 5px;
  background: var(--border-default);
  border-radius: 3px;
  overflow: hidden;
}

.tp-prob-value
{
  min-width: 30px;
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.tp-prob-hint
{
  color: var(--text-tertiary);
  font-size: var(--text-xs);
  margin-top: 2px;
  line-height: var(--leading-body);
}

.tp-streaming-box
{
  padding: 8px 12px;
  /* 原来写的是 COLORS.subtle / COLORS.border —— 都是 'var(--bg-hover)' /
     'var(--border-default)' (模块常量) ⇒ 静态, 直接落成 token 引用。 */
  background: var(--bg-hover);
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-lg);
  color: var(--text-tertiary);
  font-size: var(--text-sm);
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 10px;
}
`,
  },
]

// ============================================================
// 执行
// ============================================================

const failures = []
const cssAppend = new Map()
let totalSites = 0

for (const job of JOBS) {
  let text = read(job.tsx)
  for (const [key, cls] of Object.entries(job.map)) {
    const from = `style={${key}}`
    const hits = text.split(from).length - 1
    const want = job.expect[key]
    if (hits !== want) {
      failures.push(`${job.tsx} · ${from} 命中 ${hits} 次 (期望 ${want})`)
      continue
    }
    totalSites += hits
    text = text.split(from).join(`className="${cls}"`)
  }
  for (const name of job.drop) {
    try {
      text = dropConst(text, name)
    } catch (e) {
      failures.push(`${job.tsx} · 删对象 ${name}: ${e.message}`)
    }
  }
  for (const [from, to] of job.extra ?? []) {
    const hits = text.split(from).length - 1
    if (hits !== 1) {
      failures.push(`${job.tsx} · 额外替换「${from}」命中 ${hits} 次 (期望 1)`)
      continue
    }
    totalSites += hits
    text = text.replace(from, to)
  }
  writeFileSync(join(FRONTEND, job.tsx), text, 'utf8')
  if (!cssAppend.has(job.css)) cssAppend.set(job.css, [])
  cssAppend.get(job.css).push(job.cssBlock.trimEnd())
  console.log(`OK  ${job.tsx} · ${Object.keys(job.map).length} 个键 · 删 ${job.drop.length} 个对象`)
}

for (const [file, blocks] of cssAppend) {
  const text = read(file)
  const header = `\n/* ============================================================\n   UX-v6 P2 (A 组) —— 模块级样式对象收编进样式层\n   ============================================================ */\n`
  writeFileSync(join(FRONTEND, file), `${text.replace(/\s*$/, '')}\n${header}\n${blocks.join('\n\n')}\n`, 'utf8')
  console.log(`OK  ${file} · 追加 ${blocks.length} 段 CSS`)
}

console.log(`\n迁移站点 ${totalSites} 处`)
if (failures.length) {
  console.error('\n失败:')
  for (const f of failures) console.error(`  ✗ ${f}`)
  process.exit(1)
}
