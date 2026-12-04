#!/usr/bin/env node
/**
 * codemod_inline_styles.mjs —— 把 src/ 下的**静态**内联样式搬进样式层（styles/views/*.css）。
 *
 * ── 为什么需要它 ───────────────────────────────────────────────
 * T18 的目标是「改视觉一处生效，而不是翻十个文件」。700+ 处内联样式里绝大多数是静态值，
 * 手搬 46 个文件不现实，而正则替换又会把「动态值」一起吃掉。
 * ⇒ 用 TS 编译器 API 精确定位 JSX 的 style 属性，逐个判定静态性，再决定去留。
 *
 * ── 四条判定纪律（改这个脚本前先读）─────────────────────────────
 * 1. **能静态解析的才算静态**：字面量、以及可解析的 const 引用
 *    （`COLORS.warning` → `var(--warning)`、`...labelStyle` 展开成具体属性）。
 * 2. **拆而不是全留**：一个 style 对象里若混有动态属性 ⇒ 静态部分进 class，
 *    动态部分**原样留在内联**（`style={{ fontWeight: highlight ? 600 : 400 }}`）。
 *    ⇒ 内联里剩下的永远是真正算不出来的那部分。
 * 3. **裸类名 vs 修饰符**：
 *    - 裸 `.base { ... }` —— 仅当 base 在整个 src 里只出现于**这一个被转换的站点**、
 *      且 base 不在 shell.css/office.css 里被定义过、且该元素不携带任何 shell/office 类
 *      （否则裸规则会被那些更具体的选择器反超，视觉会变）。
 *    - 修饰符 `.base.base--slug { ... }` —— 其余情况一律走这里，特异性 0,2,0，
 *      与 styles/views/*.css 在 shell.css/office.css **之后**导入的事实配合，胜负手在「后导入」。
 * 4. **只搬 DOM 元素**（小写标签）。antd v5 是 CSS-in-JS：运行时注入的 <style>
 *    排在静态样式表**之后**，同特异性时 antd 会赢 —— 而内联样式本来是压过 antd 的。
 *    ⇒ 组件上的 style（Card/Tag/Select/SemanticTag…）一律留在内联，搬成 className 会翻车。
 *
 * ── 用法 ───────────────────────────────────────────────────────
 *   node scripts/dev/codemod_inline_styles.mjs            # 只报告（dry-run）
 *   node scripts/dev/codemod_inline_styles.mjs --write    # 真改（幂等：改完再跑 = 0 处）
 */
import ts from 'typescript'
import { readdirSync, readFileSync, writeFileSync, statSync, mkdirSync, existsSync } from 'node:fs'
import { join, relative, basename } from 'node:path'

const ROOT = process.cwd()
const SRC = join(ROOT, 'src')
const WRITE = process.argv.includes('--write')

// ─────────────────────────────────────────────────────────────
// 样式层分组：组件 → CSS 文件
// ─────────────────────────────────────────────────────────────
const CSS_GROUP = {
  ChatWindow: 'chat', ChatRetrievalPage: 'chat', ThinkingProcess: 'chat', TraceRail: 'chat',
  EmployeeActivityBar: 'chat', TransferHandoff: 'chat', Sidebar: 'chat', MessageDock: 'chat',
  NotificationDrawer: 'chat', CitationQualityPanel: 'chat',
  EmployeesRoster: 'employees', EmployeeWorkspace: 'employees', ChiefHome: 'employees',
  OfficeEmployeeDrawer: 'employees', EmployeeAvatar: 'employees', EmployeeStatusChip: 'employees',
  VirtualOffice: 'employees', OfficeDesk: 'employees', StatusDot: 'employees', EmployeesPage: 'employees',
  DocumentManager: 'knowledge', DocumentPreview: 'knowledge', DocumentPermissionModal: 'knowledge',
  DocumentDetailPanel: 'knowledge', DocumentRailGroup: 'knowledge', GraphView: 'knowledge',
  GraphDrawer: 'knowledge', RetrievalConfigDrawer: 'knowledge',
  WorkforceView: 'workforce', OrchestrationPage: 'workforce', ObservabilityPage: 'workforce',
  TraceRunDrawer: 'workforce', DagCanvas: 'workforce', DashboardView: 'workforce', TeamManager: 'workforce',
  UserManager: 'admin', RoleManager: 'admin', ExtensionManager: 'admin', UserMenu: 'admin',
  LoginPage: 'admin', LlmCostPanel: 'admin', ErrorBoundary: 'admin', CodePane: 'admin',
  BrandMark: 'admin', DemoBadge: 'admin',
  App: 'app',
}

const GROUP_TITLE = {
  chat: '对话模块（知识库主表面）',
  employees: '虚拟员工模块',
  knowledge: '知识库文档与图谱',
  workforce: '任务编排与观测',
  admin: '管理、配置与登录',
  app: '应用外壳',
}

const FILE_PREFIX = {
  ThinkingProcess: 'tp', EmployeesRoster: 'roster', EmployeeWorkspace: 'ws', ChatWindow: 'chat',
  ChatRetrievalPage: 'chatpage', ChiefHome: 'chief', OfficeEmployeeDrawer: 'oed',
  ObservabilityPage: 'obs', OrchestrationPage: 'orch', DashboardView: 'dash',
  DocumentManager: 'doc', DocumentPreview: 'preview', DocumentPermissionModal: 'docperm',
  DocumentDetailPanel: 'docdetail', DocumentRailGroup: 'docrg', EmployeeActivityBar: 'eab',
  GraphView: 'graph', GraphDrawer: 'gdrawer', RetrievalConfigDrawer: 'rcfg', WorkforceView: 'wf',
  TraceRunDrawer: 'trd', DagCanvas: 'dag', UserManager: 'usrm', RoleManager: 'role',
  ExtensionManager: 'ext', UserMenu: 'umenu', LoginPage: 'login', LlmCostPanel: 'cost',
  TeamManager: 'team', CodePane: 'code', NotificationDrawer: 'notif', VirtualOffice: 'office',
  EmployeeAvatar: 'avatar', EmployeeStatusChip: 'chip', ErrorBoundary: 'err',
  EmployeesPage: 'emppage', Sidebar: 'side', TraceRail: 'rail', TransferHandoff: 'handoff',
  MessageDock: 'dock', OfficeDesk: 'desk', StatusDot: 'dot', BrandMark: 'brand',
  DemoBadge: 'demo', CitationQualityPanel: 'cite', App: 'app',
}

// ─────────────────────────────────────────────────────────────
// CSS 属性/值序列化
// ─────────────────────────────────────────────────────────────
const UNITLESS = new Set([
  'animationIterationCount', 'aspectRatio', 'borderImageOutset', 'borderImageSlice',
  'borderImageWidth', 'boxFlex', 'boxFlexGroup', 'boxOrdinalGroup', 'columnCount', 'columns',
  'flex', 'flexGrow', 'flexPositive', 'flexShrink', 'flexNegative', 'flexOrder',
  'gridArea', 'gridRow', 'gridRowEnd', 'gridRowSpan', 'gridRowStart',
  'gridColumn', 'gridColumnEnd', 'gridColumnSpan', 'gridColumnStart',
  'fontWeight', 'lineClamp', 'lineHeight', 'opacity', 'order', 'orphans', 'scale',
  'tabSize', 'widows', 'zIndex', 'zoom',
  'fillOpacity', 'floodOpacity', 'stopOpacity', 'strokeDasharray', 'strokeDashoffset',
  'strokeMiterlimit', 'strokeOpacity', 'strokeWidth',
])

function kebab(s) {
  return s.replace(/[A-Z]/g, (c) => '-' + c.toLowerCase())
}

function cssProp(name) {
  const m = /^(Webkit|Moz|ms|O)([A-Z].*)$/.exec(name)
  if (m) return `-${m[1].toLowerCase()}-${kebab(m[2])}`
  return kebab(name)
}

function cssValue(prop, v) {
  if (v.kind === 'str') return v.text
  if (v.kind === 'num') {
    const n = Number(v.text)
    if (n === 0) return '0'
    if (UNITLESS.has(prop)) return v.text
    return `${v.text}px`
  }
  return v.text
}

// ─────────────────────────────────────────────────────────────
// 类名 slug
// ─────────────────────────────────────────────────────────────
const PROP_ABBR = {
  fontSize: 'fs', fontWeight: 'fw', lineHeight: 'lh', color: 'c', background: 'bg',
  backgroundColor: 'bgc', backgroundImage: 'bgi', backgroundSize: 'bgs', backgroundPosition: 'bgp',
  backgroundRepeat: 'bgr', border: 'bd', borderColor: 'bdc', borderRadius: 'br',
  borderWidth: 'bdw', borderStyle: 'bds', borderTop: 'bdt', borderRight: 'bdr',
  borderBottom: 'bdb', borderLeft: 'bdl', padding: 'p', paddingTop: 'pt', paddingRight: 'pr',
  paddingBottom: 'pb', paddingLeft: 'pl', margin: 'm', marginTop: 'mt', marginRight: 'mr',
  marginBottom: 'mb', marginLeft: 'ml', width: 'w', height: 'h', minWidth: 'mw', maxWidth: 'maw',
  minHeight: 'mh', maxHeight: 'mah', display: 'd', flexDirection: 'fd', flexWrap: 'fw2',
  flex: 'fx', alignItems: 'ai', alignSelf: 'as', alignContent: 'ac', justifyContent: 'jc',
  gap: 'g', rowGap: 'rg', columnGap: 'cg', position: 'pos', top: 't', right: 'r', bottom: 'b',
  left: 'l', zIndex: 'z', overflow: 'ov', overflowX: 'ovx', overflowY: 'ovy', textAlign: 'ta',
  textDecoration: 'td', whiteSpace: 'ws', wordBreak: 'wb', overflowWrap: 'ow',
  letterSpacing: 'ls', opacity: 'op', cursor: 'cur', transition: 'tr', animation: 'an',
  transform: 'tf', boxShadow: 'sh', flexShrink: 'fs2', flexGrow: 'fg', order: 'o',
  gridTemplateColumns: 'gtc', gridTemplateRows: 'gtr', gridColumn: 'gc', gridRow: 'gr',
  listStyle: 'lst', verticalAlign: 'va', userSelect: 'us', pointerEvents: 'pe',
  objectFit: 'of', fontFamily: 'ff', fontStyle: 'fst', textTransform: 'tt', float: 'fl',
  clear: 'cl', filter: 'flt', resize: 'rs', outline: 'ol', outlineColor: 'olc',
  outlineWidth: 'olw', outlineStyle: 'ols', visibility: 'vis', content: 'ct',
  aspectRatio: 'ar', flexBasis: 'fb', backdropFilter: 'bf', mixBlendMode: 'mbm',
  isolation: 'iso', inset: 'inset', textOverflow: 'tov', WebkitLineClamp: 'wlc',
}

/**
 * 值词表：把常见 token/关键字翻译成人能读的词。
 * `.tp-step--fs-textxs-c-texttertiary` → `.tp-step--fs-xs-c-muted`
 * —— 机械名没人愿意维护，读得懂的修饰符才配留在代码里。
 */
const VALUE_WORDS = {
  'var(--text-tertiary)': 'muted',
  'var(--text-secondary)': 'secondary',
  'var(--text-primary)': 'primary',
  'var(--text-disabled)': 'disabled',
  'var(--text-xs)': 'xs',
  'var(--text-sm)': 'sm',
  'var(--text-base)': 'base',
  'var(--text-lg)': 'lg',
  'var(--text-xl)': 'xl',
  'var(--brand)': 'brand',
  'var(--danger)': 'danger',
  'var(--success)': 'success',
  'var(--warning)': 'warning',
  'var(--bg-subtle)': 'bg-subtle',
  'var(--bg-hover)': 'bg-hover',
  'var(--border-default)': 'border',
  'var(--border-strong)': 'border-strong',
  flex: 'flex',
  column: 'col',
  row: 'row',
  center: 'center',
  'space-between': 'between',
  'flex-start': 'start',
  'flex-end': 'end',
  none: 'none',
  hidden: 'hidden',
  block: 'block',
  inline: 'inline',
  'inline-flex': 'inline-flex',
  absolute: 'abs',
  relative: 'rel',
  fixed: 'fixed',
  sticky: 'sticky',
  '100%': 'full',
  auto: 'auto',
}

function valueSlug(v) {
  const raw = v.text
  if (VALUE_WORDS[raw]) return VALUE_WORDS[raw]
  let s = raw
  const vm = /^var\(\s*--([\w-]+)\s*\)$/.exec(s)
  if (vm) s = vm[1]
  s = s.toLowerCase()
  s = s.replace(/%/g, 'pct').replace(/\./g, 'd').replace(/#/g, 'hex')
  s = s.replace(/[^a-z0-9-]+/g, '-').replace(/-+/g, '-').replace(/^-|-$/g, '')
  return s || 'v'
}

function styleSlug(decls) {
  const parts = decls.map((d) => `${PROP_ABBR[d.name] || kebab(d.name)}-${valueSlug(d.value)}`)
  const slug = parts.join('-')
  return slug.length > 56 ? `${slug.slice(0, 48)}-${hash(slug)}` : slug
}

function hash(s) {
  let h = 0
  for (let i = 0; i < s.length; i += 1) h = (h * 31 + s.charCodeAt(i)) >>> 0
  return h.toString(36).slice(0,  6)
}

// ─────────────────────────────────────────────────────────────
// 角色猜测（无 className 时生成基础类名）
// ─────────────────────────────────────────────────────────────
const TYPO_PROPS = ['fontSize', 'fontWeight', 'lineHeight', 'color', 'letterSpacing', 'fontFamily', 'textAlign', 'textTransform', 'whiteSpace', 'wordBreak', 'overflowWrap']
const LAYOUT_PROPS = ['display', 'flexDirection', 'flexWrap', 'flex', 'alignItems', 'alignSelf', 'justifyContent', 'gap', 'rowGap', 'columnGap', 'position', 'top', 'right', 'bottom', 'left', 'zIndex', 'overflow', 'overflowX', 'overflowY']
const BOX_PROPS = ['width', 'height', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight', 'margin', 'marginTop', 'marginRight', 'marginBottom', 'marginLeft', 'padding', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'boxSizing']

function guessRole(decls) {
  const props = new Set(decls.map((d) => d.name))
  const has = (arr) => arr.some((p) => props.has(p))
  if (has(TYPO_PROPS) && !has(LAYOUT_PROPS) && !has(BOX_PROPS)) return 'text'
  if (has(LAYOUT_PROPS) && !has(BOX_PROPS)) {
    const fd = decls.find((d) => d.name === 'flexDirection')
    return fd && fd.value.text === 'column' ? 'col' : 'row'
  }
  if (has(BOX_PROPS) && !has(LAYOUT_PROPS)) return 'box'
  return 'block'
}

// ─────────────────────────────────────────────────────────────
// 文件遍历 + 索引
// ─────────────────────────────────────────────────────────────
function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    const st = statSync(p)
    if (st.isDirectory()) walk(p, out)
    else if (/\.tsx?$/.test(p)) out.push(p)
  }
  return out
}

const allSrcFiles = walk(SRC)

/**
 * 统计每个 class token 在**所有 className 属性**里出现的次数（含 cx('a') / 模板字面量）。
 *
 * 为什么不用「全文词频」：className 之外的偶然同名（注释、测试 id、文案）会让计数虚高，
 * 把本可安全用裸规则的类名全赶到修饰符分支去 —— CSS 会瞬间变成一坨 `.x--fs12-c-red`。
 * 而 className 口径的计数正好对应「这个类名会被哪些元素用上」，
 * 这才是裸规则会不会误伤别的元素的判据。
 */
function collectClassNameTokens() {
  const counts = new Map()
  const bump = (tok) => counts.set(tok, (counts.get(tok) || 0) + 1)
  for (const f of allSrcFiles) {
    const text = readFileSync(f, 'utf8')
    const sf = ts.createSourceFile(f, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
    const collectStrings = (node, out) => {
      if (!node) return
      if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) out.push(node.text)
      else if (ts.isTemplateExpression(node)) out.push(node.head.text)
      else if (ts.isJsxExpression(node)) collectStrings(node.expression, out)
      else ts.forEachChild(node, (c) => collectStrings(c, out))
      return out
    }
    const visit = (node) => {
      if (ts.isJsxAttribute(node) && node.name.getText(sf) === 'className') {
        for (const s of collectStrings(node.initializer, [])) {
          for (const tok of s.split(/\s+/)) if (tok) bump(tok)
        }
      }
      ts.forEachChild(node, visit)
    }
    visit(sf)
  }
  return counts
}

function buildDefinedClasses() {
  const set = new Set()
  for (const f of ['styles/shell.css', 'styles/office.css']) {
    const p = join(SRC, f)
    if (!existsSync(p)) continue
    for (const m of readFileSync(p, 'utf8').matchAll(/\.([A-Za-z_][\w-]*)/g)) set.add(m[1])
  }
  return set
}

/**
 * 收集本文件的顶层 const：名字 → { kind:'obj', props:{k:v} } | { kind:'str', value }
 * 只有**字面量**值可解析（`as const` 会被 TS 剥掉，不影响）。
 */
function collectConsts(sf) {
  const consts = new Map()
  for (const st of sf.statements) {
    if (!ts.isVariableStatement(st)) continue
    for (const d of st.declarationList.declarations) {
      if (!ts.isIdentifier(d.name) || !d.initializer) continue
      const init = d.initializer
      if (ts.isObjectLiteralExpression(init)) {
        const props = {}
        let ok = true
        for (const p of init.properties) {
          if (!ts.isPropertyAssignment(p)) { ok = false; break }
          const v = resolveLiteral(p.initializer)
          if (!v) { ok = false; break }
          props[p.name.getText(sf).replace(/^['"]|['"]$/g, '')] = v
        }
        if (ok) consts.set(d.name.text, { kind: 'obj', props })
      } else {
        const v = resolveLiteral(init)
        if (v) consts.set(d.name.text, { kind: 'str', value: v })
      }
    }
  }
  return consts
}

/** 只认字面量（字符串/数字/负数） */
function resolveLiteral(expr) {
  if (ts.isStringLiteral(expr) || ts.isNoSubstitutionTemplateLiteral(expr)) return { kind: 'str', text: expr.text }
  if (ts.isNumericLiteral(expr)) return { kind: 'num', text: expr.text }
  if (ts.isPrefixUnaryExpression(expr) && expr.operator === ts.SyntaxKind.MinusToken && ts.isNumericLiteral(expr.operand)) {
    return { kind: 'num', text: `-${expr.operand.text}` }
  }
  return null
}

/**
 * 解析一个表达式为可静态化的值。
 * 支持：字面量 / `COLORS.warning`（const 对象属性）/ `NAME`（const 字符串）。
 */
function resolveValue(expr, consts) {
  if (ts.isParenthesizedExpression(expr)) return resolveValue(expr.expression, consts)
  const lit = resolveLiteral(expr)
  if (lit) return lit
  if (ts.isPropertyAccessExpression(expr)) {
    const objName = expr.expression.getText()
    const holder = consts.get(objName)
    if (holder && holder.kind === 'obj') {
      const key = expr.name.getText()
      if (holder.props[key]) return holder.props[key]
    }
    return null
  }
  if (ts.isIdentifier(expr)) {
    const holder = consts.get(expr.text)
    if (holder && holder.kind === 'str') return holder.value
    return null
  }
  return null
}

// ─────────────────────────────────────────────────────────────
// 站点分析
// ─────────────────────────────────────────────────────────────
function analyzeFile(absPath) {
  const text = readFileSync(absPath, 'utf8')
  const sf = ts.createSourceFile(absPath, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const consts = collectConsts(sf)
  const sites = []
  const skips = { dynamic: 0, component: 0, classNameExpr: 0, empty: 0 }

  function visit(node) {
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const site = inspectElement(node, sf, consts, skips)
      if (site) sites.push(site)
    }
    ts.forEachChild(node, visit)
  }
  visit(sf)
  return { text, sf, sites, skips }
}

function inspectElement(node, sf, consts, skips) {
  const attrs = node.attributes.properties.filter((p) => ts.isJsxAttribute(p))
  const styleAttr = attrs.find((p) => p.name.getText(sf) === 'style')
  if (!styleAttr) return null

  const init = styleAttr.initializer
  if (!init || !ts.isJsxExpression(init) || !init.expression || !ts.isObjectLiteralExpression(init.expression)) {
    skips.dynamic += 1
    return null
  }
  const obj = init.expression

  // 纪律 4：只搬 DOM 元素
  const tag = node.tagName.getText(sf)
  if (/^[A-Z]/.test(tag)) {
    skips.component += 1
    return null
  }

  // 逐属性拆静态 / 动态
  const items = []
  for (const p of obj.properties) {
    if (ts.isPropertyAssignment(p)) {
      const name = p.name.getText(sf).replace(/^['"]|['"]$/g, '')
      const v = resolveValue(p.initializer, consts)
      if (v) items.push({ type: 'static', name, value: v })
      else items.push({ type: 'dynamic', text: p.getText(sf) })
    } else if (ts.isSpreadAssignment(p)) {
      const name = p.expression.getText(sf)
      const holder = consts.get(name)
      if (holder && holder.kind === 'obj') {
        for (const [k, v] of Object.entries(holder.props)) items.push({ type: 'static', name: k, value: v })
      } else {
        items.push({ type: 'dynamic', text: p.getText(sf) })
      }
    } else {
      items.push({ type: 'dynamic', text: p.getText(sf) })
    }
  }

  const staticItems = items.filter((i) => i.type === 'static')
  const dynamicItems = items.filter((i) => i.type === 'dynamic')
  if (!staticItems.length) {
    skips.dynamic += 1
    return null
  }
  if (!items.length) {
    skips.empty += 1
    return null
  }

  const classAttr = attrs.find((p) => p.name.getText(sf) === 'className')
  let base = null
  let existingClasses = []
  if (classAttr) {
    if (classAttr.initializer && ts.isStringLiteral(classAttr.initializer)) {
      existingClasses = classAttr.initializer.text.trim().split(/\s+/).filter(Boolean)
      base = existingClasses[0] || null
    } else {
      skips.classNameExpr += 1
      return null
    }
  }

  const decls = staticItems.map((i) => ({ name: i.name, value: i.value }))
  const body = decls.map((d) => `  ${cssProp(d.name)}: ${cssValue(d.name, d.value)};`).join('\n')
  return {
    node, styleAttr, classAttr, base, existingClasses, decls, body,
    slug: styleSlug(decls),
    dynamicText: dynamicItems.length ? `{ ${dynamicItems.map((i) => i.text).join(', ')} }` : null,
    tag,
  }
}

// ─────────────────────────────────────────────────────────────
// 主流程
// ─────────────────────────────────────────────────────────────
const tokenIndex = collectClassNameTokens()
const definedClasses = buildDefinedClasses()

const analyses = []
const allAnalyses = []
for (const abs of allSrcFiles) {
  const rel = relative(ROOT, abs).replace(/\\/g, '/')
  const a = analyzeFile(abs)
  allAnalyses.push({ abs, rel, ...a })
  if (a.sites.length) analyses.push({ abs, rel, ...a })
}

// 1) 每个 base 的：站点数 / 不同 body 数
const baseStats = new Map()
for (const a of analyses) {
  for (const s of a.sites) {
    if (!s.base) continue
    if (!baseStats.has(s.base)) baseStats.set(s.base, { sites: 0, bodies: new Set() })
    const st = baseStats.get(s.base)
    st.sites += 1
    st.bodies.add(s.body)
  }
}

// 2) 无 base 的站点生成基础类名
for (const a of analyses) {
  const map = new Map() // base -> { body, decls }
  for (const s of a.sites) {
    if (s.base) continue
    const prefix = FILE_PREFIX[basename(a.abs, '.tsx')] || kebab(basename(a.abs, '.tsx')).slice(0, 10)
    const role = guessRole(s.decls)
    let candidate = `${prefix}-${role}`
    const prev = map.get(candidate)
    if (prev && prev.body !== s.body) {
      // 撞号时不叫 `-2`（纯序号不表意）⇒ 改用「首个有差异的属性」当区分词
      const diff = s.decls.find(
        (d) => !prev.decls.some((p) => p.name === d.name && p.value.text === d.value.text),
      )
      const tag = diff ? PROP_ABBR[diff.name] || kebab(diff.name) : 'v'
      candidate = `${prefix}-${role}-${tag}`
      let i = 2
      while (map.has(candidate) && map.get(candidate).body !== s.body) {
        candidate = `${prefix}-${role}-${tag}-${i}`
        i += 1
      }
    }
    map.set(candidate, { body: s.body, decls: s.decls })
    s.base = candidate
    s.generated = true
  }
}

// 3) 决定 bare / modifier
for (const a of analyses) {
  for (const s of a.sites) {
    const st = baseStats.get(s.base)
    const bodyUnique = st && st.bodies.size === 1
    // ⭐ 裸规则的唯一风险：还有别的元素用着同一个类名，却**没有**这份样式 ⇒ 会被误伤。
    //   判据 = 该类名在所有 className 里的总用量 == 被转换的同款站点数（且这些站点 body 相同）。
    const usages = tokenIndex.get(s.base) || 0
    const tokenUnique = st && st.sites > 0 && usages === st.sites
    const baseDefined = definedClasses.has(s.base)
    const carriesShellClass = s.existingClasses.some((c) => definedClasses.has(c))
    const bare = bodyUnique && tokenUnique && !baseDefined && !carriesShellClass
    s.mode = bare ? 'bare' : 'modifier'
    s.newClass = bare ? s.base : `${s.base}--${s.slug}`
    s.selector = bare ? `.${s.base}` : (carriesShellClass || baseDefined ? `.${s.base}.${s.newClass}` : `.${s.newClass}`)
    s.newClasses = bare ? [s.base] : [s.base, s.newClass]
  }
}

// 4) 汇总
let totalSites = 0
let bare = 0
let modifier = 0
let splitSites = 0
const perFile = []
for (const a of analyses) {
  totalSites += a.sites.length
  let b = 0
  let m = 0
  for (const s of a.sites) {
    if (s.mode === 'bare') b += 1
    else m += 1
    if (s.dynamicText) splitSites += 1
  }
  bare += b
  modifier += m
  perFile.push({ rel: a.rel, total: a.sites.length, bare: b, modifier: m, skips: a.skips })
}
perFile.sort((x, y) => y.total - x.total)

console.log('\n=== 内联样式 → 样式层 codemod 报告 ===')
console.log(`可转换站点：${totalSites}（裸类名 ${bare} / 修饰符 ${modifier}），其中「静态进 class + 动态留内联」${splitSites} 处`)
const skipTotals = { dynamic: 0, component: 0, classNameExpr: 0, empty: 0 }
for (const a of allAnalyses) for (const k of Object.keys(skipTotals)) skipTotals[k] += a.skips[k]
console.log(
  `保留内联：纯动态 ${skipTotals.dynamic} / 组件元素 ${skipTotals.component} / className 是表达式 ${skipTotals.classNameExpr}` +
    `  ⇒ 合计 ${skipTotals.dynamic + skipTotals.component + skipTotals.classNameExpr + skipTotals.empty} 处（**故意留下**，见文件头纪律 1/4）`,
)
if (!totalSites) {
  console.log('✅ 静态内联样式已全部收进样式层 —— 本工具现在是"迁移完了没"的检查器。')
}
console.log('\n--- 每个文件（可转 / 裸 / 修饰 / 保留）---')
for (const r of perFile) {
  console.log(
    `${String(r.total).padStart(3)} ${String(r.bare).padStart(4)} ${String(r.modifier).padStart(4)}   ${r.rel}` +
      `  (保留 ${r.skips.dynamic + r.skips.component + r.skips.classNameExpr})`,
  )
}

if (!WRITE) {
  console.log('\n[dry-run] 未写任何文件。加 --write 执行。')
  process.exit(0)
}

// ─────────────────────────────────────────────────────────────
// 应用
// ─────────────────────────────────────────────────────────────
const cssByGroup = new Map()

for (const a of analyses) {
  const edits = []
  for (const s of a.sites) {
    const group = CSS_GROUP[basename(a.abs, '.tsx')] || 'app'
    if (!cssByGroup.has(group)) cssByGroup.set(group, new Map())
    const gmap = cssByGroup.get(group)
    if (!gmap.has(s.selector)) {
      gmap.set(s.selector, { body: s.body, file: basename(a.rel), order: gmap.size })
    } else if (gmap.get(s.selector).body !== s.body) {
      let i = 2
      let sel = `${s.selector}-${i}`
      while (gmap.has(sel) && gmap.get(sel).body !== s.body) {
        i += 1
        sel = `${s.selector}-${i}`
      }
      s.selector = sel
      s.newClass = sel.slice(1)
      s.newClasses = s.mode === 'bare' ? [sel.slice(1)] : [s.base, sel.slice(1)]
      if (!gmap.has(sel)) gmap.set(sel, { body: s.body, file: basename(a.rel), order: gmap.size })
    }

    // ① className 合并
    if (s.classAttr && ts.isStringLiteral(s.classAttr.initializer)) {
      const merged = [...s.existingClasses]
      for (const c of s.newClasses) if (!merged.includes(c)) merged.push(c)
      const lit = s.classAttr.initializer
      const q = merged.some((c) => c.includes('"')) ? "'" : '"'
      edits.push({ start: lit.getStart(a.sf), end: lit.getEnd(), text: `${q}${merged.join(' ')}${q}` })
    } else {
      // ② 没有 className ⇒ 用 style 属性位置顶上（若还剩动态部分则追加 style）
      const q = s.newClasses.some((c) => c.includes('"')) ? "'" : '"'
      const styleText = s.dynamicText ? ` style={${s.dynamicText}}` : ''
      edits.push({
        start: s.styleAttr.getStart(a.sf),
        end: s.styleAttr.getEnd(),
        text: `className=${q}${s.newClasses.join(' ')}${q}${styleText}`,
      })
      continue
    }

    // ③ style 属性：全部静态 ⇒ 删掉；还剩动态 ⇒ 改写成只含动态项的对象
    const attrStart = s.styleAttr.getStart(a.sf)
    const attrEnd = s.styleAttr.getEnd()
    if (s.dynamicText) {
      edits.push({ start: attrStart, end: attrEnd, text: `style={${s.dynamicText}}` })
    } else {
      const before = a.text.slice(0, attrStart)
      const lineStart = before.lastIndexOf('\n') + 1
      const indentOnly = /^[\t ]*$/.test(a.text.slice(lineStart, attrStart))
      if (indentOnly) {
        // 独占一行 ⇒ 连这行后面的换行一起吃掉（否则会留一个空行）
        let end = attrEnd
        if (a.text.startsWith('\r\n', end)) end += 2
        else if (a.text[end] === '\n') end += 1
        edits.push({ start: lineStart, end, text: '' })
      } else {
        let end = attrEnd
        while (end < a.text.length && (a.text[end] === ' ' || a.text[end] === '\t')) end += 1
        edits.push({ start: attrStart, end, text: '' })
      }
    }
  }

  edits.sort((x, y) => y.start - x.start)
  let out = a.text
  for (const e of edits) out = out.slice(0, e.start) + e.text + out.slice(e.end)
  writeFileSync(a.abs, out, 'utf8')
}

// ── 生成 CSS ──
const viewsDir = join(SRC, 'styles', 'views')
if (!existsSync(viewsDir)) mkdirSync(viewsDir, { recursive: true })

for (const group of ['chat', 'employees', 'knowledge', 'workforce', 'admin', 'app']) {
  const gmap = cssByGroup.get(group)
  if (!gmap || !gmap.size) continue
  const rules = [...gmap.entries()].sort((a, b) => a[1].order - b[1].order)

  // ⭐ 按「声明内容」合并：同一个视觉模式只写一处 ⇒ 改一处生效。
  //   选择器各自保留自己的特异性，合并只影响规则条数，不影响胜负。
  const byBody = new Map()
  for (const [sel, meta] of rules) {
    if (!byBody.has(meta.body)) {
      byBody.set(meta.body, { body: meta.body, sels: [], files: new Set(), order: meta.order })
    }
    const e = byBody.get(meta.body)
    e.sels.push(sel)
    e.files.add(meta.file)
  }
  const merged = [...byBody.values()].sort((a, b) => a.order - b.order)

  const parts = [
    '/* ============================================================',
    ` * styles/views/${group}.css —— ${GROUP_TITLE[group] || group}`,
    ' *',
    ' * 由 scripts/dev/codemod_inline_styles.mjs 从内联样式迁移而来（2026-10-29 · T18）。',
    ' * 纪律：只放类与结构，色值/间距一律 var(--token)；算不出来的动态值留内联。',
    ' * 相同声明已合并成一条规则（选择器列表）⇒ 改一处生效。',
    ' * ============================================================ */',
  ]
  for (const e of merged) {
    parts.push('')
    parts.push(`/* ${[...e.files].join(' · ')} */`)
    e.sels.forEach((sel, i) => {
      parts.push(`${sel}${i < e.sels.length - 1 ? ',' : ''}`)
    })
    parts.push('{')
    parts.push(e.body)
    parts.push('}')
  }
  const outPath = join(viewsDir, `${group}.css`)
  writeFileSync(outPath, parts.join('\n') + '\n', 'utf8')
  console.log(
    `[write] ${relative(ROOT, outPath).replace(/\\/g, '/')}  (${merged.length} 条规则 / ${rules.length} 个选择器)`,
  )
}

console.log('\n[write] 完成。')
