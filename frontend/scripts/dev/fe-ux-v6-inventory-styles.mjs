#!/usr/bin/env node
/**
 * fe-ux-v6-inventory-styles.mjs —— UX-v6 阶段一 · 清单 ①
 *
 * 口径 (与派单对齐):
 *   scope   = frontend/src 下所有 .tsx 文件 (真实站点, 不含 .css/.ts 注释里的示例)
 *   站点    = JSX 里形如 `style={` 的属性出现次数 (含跨行写法)
 *   对象    = 模块级 `const styles = {...}` / `const xxxStyle = {...}`
 *
 * 形态 (shape):
 *   flat = 对象的键直接是 CSS 属性 (display / fontSize / ...)
 *   map  = 对象的键是语义名, 值是 CSSProperties 对象 (如 styles.metricLabel -> {fontSize,color})
 *
 * 判定判据:
 *   静态声明 = 值是**字面量**: number | 字符串字面量 | 无插值模板 | 纯字面量对象(递归)
 *   运行时值 = 其它一切 (标识符 / 函数调用 / 成员访问 / 条件式 / 数组下标 / 带插值模板)
 *
 * 只读: 不写盘(除 --out 指定文件)。用法:
 *   node fe-ux-v6-inventory-styles.mjs <frontend-root> <out.json> [out.md]
 */
import { readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { join, relative } from 'node:path'

const FRONTEND = process.argv[2] || 'C:/codePlace/VRstaff/frontend'
const SRC = join(FRONTEND, 'src')
const SKIP_DIRS = new Set(['.mimosa', 'node_modules', '.git', 'dist', 'coverage', '.vite'])

/* ───────────────────────── 词法分析 ───────────────────────── */
function tokenize(src) {
  const toks = []
  let i = 0
  const n = src.length
  while (i < n) {
    const c = src[i]
    if (c === '/' && src[i + 1] === '/') {
      const s = i
      while (i < n && src[i] !== '\n') i++
      toks.push({ type: 'comment', value: src.slice(s, i), start: s, end: i }); continue
    }
    if (c === '/' && src[i + 1] === '*') {
      const s = i
      i += 2
      while (i < n && !(src[i] === '*' && src[i + 1] === '/')) i++
      i = Math.min(n, i + 2)
      toks.push({ type: 'comment', value: src.slice(s, i), start: s, end: i }); continue
    }
    if (c === '"' || c === "'") {
      const s = i, q = c
      i++
      while (i < n) {
        if (src[i] === '\\') { i += 2; continue }
        if (src[i] === q) { i++; break }
        i++
      }
      toks.push({ type: 'string', value: src.slice(s, i), start: s, end: i }); continue
    }
    if (c === '`') {
      const s = i
      i++
      while (i < n) {
        if (src[i] === '\\') { i += 2; continue }
        if (src[i] === '`') { i++; break }
        if (src[i] === '$' && src[i + 1] === '{') {
          i += 2
          let d = 1
          while (i < n && d > 0) { if (src[i] === '{') d++; else if (src[i] === '}') d--; i++ }
          continue
        }
        i++
      }
      toks.push({ type: 'template', value: src.slice(s, i), start: s, end: i }); continue
    }
    if (/[A-Za-z_$]/.test(c)) {
      const s = i
      while (i < n && /[A-Za-z0-9_$]/.test(src[i])) i++
      toks.push({ type: 'ident', value: src.slice(s, i), start: s, end: i }); continue
    }
    if (/[0-9]/.test(c)) {
      const s = i
      while (i < n && /[0-9.]/.test(src[i])) i++
      toks.push({ type: 'number', value: src.slice(s, i), start: s, end: i }); continue
    }
    if (/\s/.test(c)) { i++; continue }
    toks.push({ type: 'punct', value: c, start: i, end: i + 1 })
    i++
  }
  return toks
}

const OPEN = { '{': '}', '(': ')', '[': ']' }

function matchBrace(toks, start) {
  const stack = []
  for (let i = start; i < toks.length; i++) {
    const t = toks[i]
    if (t.type !== 'punct') continue
    if (OPEN[t.value]) stack.push(OPEN[t.value])
    else if (t.value === '}' || t.value === ')' || t.value === ']') {
      const want = stack.pop()
      if (want === t.value) { if (!stack.length) return i }
      else return -1
    }
  }
  return -1
}

/** 解析对象字面量 (toks[start] == '{') */
function parseObject(toks, start) {
  const end = matchBrace(toks, start)
  if (end < 0) return null
  const entries = []
  let depth = 0
  let chunk = []
  const flush = () => {
    const ts = chunk.filter((t) => t.type !== 'comment')
    chunk = []
    if (!ts.length) return
    let key = null
    let vi = 0
    if ((ts[0].type === 'ident' || ts[0].type === 'string') && ts[1] && ts[1].type === 'punct' && ts[1].value === ':') {
      key = ts[0].value.replace(/^["']|["']$/g, '')
      vi = 2
    }
    entries.push({ key, valueToks: ts.slice(vi), valueText: ts.slice(vi).map((t) => t.value).join(' ') })
  }
  for (let i = start + 1; i < end; i++) {
    const t = toks[i]
    if (t.type === 'punct' && OPEN[t.value]) { depth++; chunk.push(t); continue }
    if (t.type === 'punct' && (t.value === '}' || t.value === ')' || t.value === ']')) { depth--; chunk.push(t); continue }
    if (t.type === 'punct' && t.value === ',' && depth === 0) { flush(); continue }
    chunk.push(t)
  }
  flush()
  return { entries, end }
}

function isObjectLiteral(vt) {
  const ts = vt.filter((t) => t.type !== 'comment')
  return ts.length >= 2 && ts[0].type === 'punct' && ts[0].value === '{' && ts[ts.length - 1].value === '}'
}

function classifyValue(valueToks) {
  const ts = valueToks.filter((t) => t.type !== 'comment')
  if (!ts.length) return 'empty'
  if (ts.length === 1) {
    const x = ts[0]
    if (x.type === 'number') return 'static'
    if (x.type === 'string') return 'static'
    if (x.type === 'template') return x.value.includes('${') ? 'runtime' : 'static'
    return 'runtime'
  }
  if (isObjectLiteral(ts)) {
    const obj = parseObject(ts, 0)
    if (!obj) return 'runtime'
    const inner = obj.entries.filter((e) => e.key !== null)
    if (!inner.length) return 'runtime'
    return inner.every((e) => classifyValue(e.valueToks) === 'static') ? 'static' : 'runtime'
  }
  return 'runtime'
}

const NEEDS_TOKEN = [
  { prop: /^fontSize$/, value: /^\d+(\.\d+)?$/, what: 'font-size 字面量' },
  { prop: /^fontWeight$/, value: /^\d+$/, what: 'font-weight 字面量' },
  { prop: /^(padding|margin|gap|rowGap|columnGap|paddingTop|paddingBottom|paddingLeft|paddingRight|marginTop|marginBottom|marginLeft|marginRight|top|left|right|bottom|width|height|minWidth|maxWidth|minHeight|maxHeight|inset)$/, value: /^-?\d+(\.\d+)?$/, what: '间距/尺寸字面量' },
  { prop: /^borderRadius$/, value: /^-?\d+(\.\d+)?$/, what: 'radius 字面量' },
  { prop: /^lineHeight$/, value: /^\d+(\.\d+)?$/, what: 'line-height 字面量' },
  { prop: /^(transition|transitionDuration|animationDuration|animation)$/, value: /^\d/, what: 'duration 字面量' },
]
function needsToken(prop, value) {
  const hits = new Set()
  const v = String(value).trim().replace(/^["'`]|["'`]$/g, '')
  for (const t of NEEDS_TOKEN) {
    if (!t.prop.test(prop)) continue
    if (t.value.test(v)) hits.add(t.what)
  }
  return [...hits]
}

const CSS_PROPS = new Set(`display position top right bottom left width height minWidth maxWidth minHeight maxHeight
margin marginTop marginRight marginBottom marginLeft padding paddingTop paddingRight paddingBottom paddingLeft
gap rowGap columnGap flex flexDirection flexWrap flexGrow flexShrink flexBasis alignItems justifyContent
alignSelf alignContent gridTemplateColumns gridTemplateRows gridColumn gridRow fontSize fontWeight fontFamily
fontStyle lineHeight letterSpacing textAlign verticalAlign color background backgroundColor backgroundImage
border borderTop borderRight borderBottom borderLeft borderRadius boxShadow opacity overflow overflowY overflowX
zIndex transition transitionDuration animation animationDuration cursor whiteSpace wordBreak textOverflow
textTransform textShadow textDecoration listStyle listStyleType transform outline outlineWidth inset objectFit
pointerEvents userSelect scrollBehavior touchAction writingMode content filter backdropFilter clipPath isolation
mixBlendMode willChange aspectRatio resize appearance caretColor tabSize accentColor colorScheme fill stroke strokeWidth`
  .split(/\s+/).filter(Boolean))

/* ───────────────────────── 扫描 ───────────────────────── */
function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    if (SKIP_DIRS.has(name)) continue
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

const report = {
  frontend: FRONTEND,
  scope: 'frontend/src 下全部 .tsx (真实站点)',
  totals: { styleAttr: 0, cssVars: 0, stylesDot: 0, constStyle: 0, merged: 0, inlineObj: 0, other: 0 },
  files: [],
  styleObjects: [],
  offChannelObjects: [],
  nonTsxHits: [],
}

const allSrc = walk(SRC)
for (const abs of allSrc.filter((f) => !f.endsWith('.tsx'))) {
  const text = readFileSync(abs, 'utf8')
  const n = (text.match(/style=\{/g) || []).length
  if (n) report.nonTsxHits.push({ file: relative(FRONTEND, abs).replace(/\\/g, '/'), count: n, note: '注释/文档里的示例文本, 非真实站点' })
}

for (const abs of allSrc.filter((f) => f.endsWith('.tsx'))) {
  const text = readFileSync(abs, 'utf8')
  const rel = relative(FRONTEND, abs).replace(/\\/g, '/')
  const toks = tokenize(text)
  const lineOf = (idx) => text.slice(0, toks[idx].start).split('\n').length
  const sites = []

  for (let i = 0; i < toks.length; i++) {
    const t = toks[i]
    if (t.type !== 'ident' || t.value !== 'style') continue
    if (!toks[i + 1] || toks[i + 1].type !== 'punct' || toks[i + 1].value !== '=') continue
    if (!toks[i + 2] || toks[i + 2].type !== 'punct' || toks[i + 2].value !== '{') continue
    const end = matchBrace(toks, i + 2)
    if (end < 0) continue
    const exprToks = toks.slice(i + 3, end)
    const expr = exprToks.map((x) => x.value).join(' ')
    let kind = 'other'
    let key = null
    if (exprToks[0]?.type === 'ident' && exprToks[0].value === 'cssVars') kind = 'cssVars'
    else if (exprToks[0]?.type === 'ident' && exprToks[0].value === 'styles') {
      kind = 'stylesDot'
      key = exprToks[2]?.type === 'ident' ? exprToks[2].value : '?'
    } else if (exprToks.length === 1 && exprToks[0].type === 'ident') { kind = 'ident'; key = exprToks[0].value }
    else if (exprToks[0]?.type === 'punct' && exprToks[0].value === '{') kind = 'inlineObj'
    sites.push({ line: lineOf(i), kind, key, expr: expr.length > 110 ? expr.slice(0, 110) + '…' : expr })
    i = end
  }
  if (!sites.length) continue

  /* ── 模块级样式对象 ── */
  const objects = new Map()
  for (let i = 0; i < toks.length; i++) {
    const t = toks[i]
    if (t.type !== 'ident' || t.value !== 'const') continue
    const nameTok = toks[i + 1]
    if (!nameTok || nameTok.type !== 'ident') continue
    let j = i + 2
    if (toks[j]?.type === 'punct' && toks[j].value === ':') {
      let k = j + 1
      let depth = 0
      while (k < toks.length) {
        const x = toks[k]
        if (x.type === 'punct' && OPEN[x.value]) depth++
        else if (x.type === 'punct' && (x.value === '}' || x.value === ')' || x.value === ']')) depth--
        else if (x.type === 'punct' && x.value === '=' && depth === 0) break
        k++
      }
      j = k
    }
    if (toks[j]?.type !== 'punct' || toks[j].value !== '=') continue
    if (toks[j + 1]?.type !== 'punct' || toks[j + 1].value !== '{') continue
    const obj = parseObject(toks, j + 1)
    if (!obj) continue
    const entries = obj.entries.filter((e) => e.key !== null)
    if (!entries.length) continue

    const flatEntries = entries.filter((e) => CSS_PROPS.has(e.key))
    const mapEntries = entries.filter((e) => isObjectLiteral(e.valueToks))
    let shape = 'other'
    if (flatEntries.length >= entries.length * 0.6) shape = 'flat'
    else if (mapEntries.length >= entries.length * 0.6) shape = 'map'

    /* 叶子声明 */
    const leaves = []
    if (shape === 'map') {
      for (const e of mapEntries) {
        const inner = parseObject(e.valueToks.filter((x) => x.type !== 'comment'), 0)
        const innerEntries = inner ? inner.entries.filter((x) => x.key !== null) : []
        const kinds = innerEntries.map((x) => classifyValue(x.valueToks))
        const allStatic = kinds.length > 0 && kinds.every((k) => k === 'static')
        for (const x of innerEntries) {
          leaves.push({
            owner: e.key, key: x.key,
            kind: classifyValue(x.valueToks),
            value: x.valueText.length > 70 ? x.valueText.slice(0, 70) + '…' : x.valueText,
            needsToken: needsToken(x.key, x.valueText),
          })
        }
        if (!innerEntries.length) {
          leaves.push({ owner: e.key, key: '(空)', kind: 'empty', value: e.valueText, needsToken: [] })
        }
        e._allStatic = allStatic
      }
    } else if (shape === 'flat') {
      for (const e of entries) {
        leaves.push({
          owner: null, key: e.key,
          kind: classifyValue(e.valueToks),
          value: e.valueText.length > 70 ? e.valueText.slice(0, 70) + '…' : e.valueText,
          // ⭐ 2026-11-20 批次 UX-v6 P2: 这里原来写的是 needsToken(e.valueText) ——
          //   把**值**当成了属性名传进去 ⇒ 属性正则一条都匹配不上 ⇒
          //   flat 形态 (ThinkingProcess 的 17 个对象) 的字面量**从来没被数进去**。
          //   ⇒ 阶段一的「36 条」是**少算**的 (漏了 flat 形态)。
          needsToken: needsToken(e.key, e.valueText),
        })
      }
    }

    objects.set(nameTok.value, {
      name: nameTok.value,
      line: lineOf(i),
      shape,
      keyCount: entries.length,
      leafTotal: leaves.length,
      leafStatic: leaves.filter((l) => l.kind === 'static').length,
      leafRuntime: leaves.filter((l) => l.kind === 'runtime').length,
      keys: entries.map((e) => e.key),
      leaves,
      usedAt: [],
    })
    i = obj.end
  }

  const fileEntry = { file: rel, sites, objects: [...objects.keys()] }
  for (const s of sites) {
    report.totals.styleAttr++
    if (s.kind === 'cssVars') { report.totals.cssVars++; s.resolved = 'cssVars(运行时值)' }
    else if (s.kind === 'stylesDot') {
      report.totals.stylesDot++
      const owner = objects.get('styles')
      if (owner) {
        s.resolved = 'styles 映射表'
        s.ownerDecl = owner.leaves.find((l) => l.owner === s.key) || null
        owner.usedAt.push({ key: s.key, line: s.line })
      } else { s.resolved = 'styles(定义未找到)' }
    } else if (s.kind === 'ident') {
      if (objects.has(s.key)) {
        report.totals.constStyle++
        s.resolved = '模块级样式对象'
        objects.get(s.key).usedAt.push({ key: '(整个对象)', line: s.line })
      } else if (s.key === 'merged') {
        report.totals.merged++
        s.resolved = '函数内合并对象(局部变量)'
      } else { report.totals.other++; s.resolved = '未解析标识符' }
    } else if (s.kind === 'inlineObj') { report.totals.inlineObj++; s.resolved = '对象字面量' }
    else { report.totals.other++; s.resolved = '其它表达式' }
  }
  for (const o of objects.values()) {
    if (o.shape === 'other') continue
    o.file = rel
    o.referencedByStyleAttr = o.usedAt.length > 0
    o.staticKeys = [...new Set(o.leaves.filter((l) => l.kind === 'static').map((l) => l.owner ?? l.key))]
    o.runtimeKeys = [...new Set(o.leaves.filter((l) => l.kind === 'runtime').map((l) => l.owner ?? l.key))]
    o.needsTokenKeys = [...new Set(o.leaves.filter((l) => l.kind === 'static' && l.needsToken.length).map((l) => l.owner ?? l.key))]
    if (o.referencedByStyleAttr) report.styleObjects.push(o)
    else report.offChannelObjects.push(o)
  }
  report.files.push(fileEntry)
}

report.summary = {
  siteTotal: report.totals.styleAttr,
  filesWithSites: report.files.length,
  objectsTotal: report.styleObjects.length,
  leafTotal: report.styleObjects.reduce((a, o) => a + o.leafTotal, 0),
  leafStatic: report.styleObjects.reduce((a, o) => a + o.leafStatic, 0),
  leafRuntime: report.styleObjects.reduce((a, o) => a + o.leafRuntime, 0),
  keysTotal: report.styleObjects.reduce((a, o) => a + o.keyCount, 0),
  offChannelTotal: report.offChannelObjects.length,
}

const out = process.argv[3]
if (out) writeFileSync(out, JSON.stringify(report, null, 2), 'utf8')
else console.log(JSON.stringify(report, null, 2))
