#!/usr/bin/env node
/**
 * fe-ux-v6-inventory-css.mjs —— UX-v6 阶段一 · 清单 ②
 *
 * 目标: 把样式层里的 codemod 风格类名抽出来, 分三类:
 *   a) 机器快照名   —— 名字末尾带 6 位哈希 (codemod 的 styleSlug 截断产物)
 *   b) 名实不符     —— 名字编码的声明与规则体真正声明的对不上
 *   c) 其它 codemod 风格名 (无哈希, 但仍是 "缩写-值" 的机械串)
 *
 * 判据全部复用 codemod_inline_styles.mjs 自己的 slug 规则 (从该文件里抽取常量与函数,
 * 不另写一套), 保证与生成端一致。
 *
 * 只读。用法: node fe-ux-v6-inventory-css.mjs <frontend-root> <out.json>
 */
import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs'
import { join, relative } from 'node:path'

const FRONTEND = process.argv[2] || 'C:/codePlace/VRstaff/frontend'
const SRC = join(FRONTEND, 'src')

/* ── 从 codemod 脚本里抽 slug 规则 (不另写一套) ────────────────────── */
const codemodPath = join(FRONTEND, 'scripts/dev/codemod_inline_styles.mjs')
const codemodSrc = readFileSync(codemodPath, 'utf8')

function pick(src, re) {
  const m = re.exec(src)
  if (!m) throw new Error('codemod 里没找到: ' + re)
  return m[0]
}
const PROP_ABBR_SRC = pick(codemodSrc, /const PROP_ABBR = \{[\s\S]*?\n\}/)
const VALUE_WORDS_SRC = pick(codemodSrc, /const VALUE_WORDS = \{[\s\S]*?\n\}/)
const VALUE_WORDS = new Function(`${VALUE_WORDS_SRC}; return VALUE_WORDS`)()
const PROP_ABBR = new Function(`${PROP_ABBR_SRC}; return PROP_ABBR`)()

function kebab(name) {
  return name.replace(/[A-Z]/g, (c) => '-' + c.toLowerCase())
}
function valueSlug(raw) {
  if (VALUE_WORDS[raw]) return VALUE_WORDS[raw]
  let s = raw
  const vm = /^var\(\s*--([\w-]+)\s*\)$/.exec(s)
  if (vm) s = vm[1]
  s = s.toLowerCase()
  s = s.replace(/%/g, 'pct').replace(/\./g, 'd').replace(/#/g, 'hex')
  s = s.replace(/[^a-z0-9-]+/g, '-').replace(/-+/g, '-').replace(/^-|-$/g, '')
  return s || 'v'
}
function hash(s) {
  let h = 0
  for (let i = 0; i < s.length; i += 1) h = (h * 31 + s.charCodeAt(i)) >>> 0
  return h.toString(36).slice(0, 6)
}
function styleSlug(decls) {
  const parts = decls.map((d) => `${PROP_ABBR[d.name] || kebab(d.name)}-${valueSlug(d.value)}`)
  const slug = parts.join('-')
  return slug.length > 56 ? `${slug.slice(0, 48)}-${hash(slug)}` : slug
}

/* ── CSS 解析: 顶层规则 + @块 ─────────────────────────────────────── */

/** 把注释替换成等长空白 (保留换行, 行号不变) —— 否则注释里提到的类名会被当成选择器 */
function stripComments(text) {
  let out = ''
  let i = 0
  const n = text.length
  while (i < n) {
    if (text.startsWith('/*', i)) {
      const e = text.indexOf('*/', i)
      const end = e < 0 ? n : e + 2
      const seg = text.slice(i, end)
      out += seg.replace(/[^\n]/g, ' ')
      i = end
      continue
    }
    out += text[i]
    i++
  }
  return out
}

function parseCss(rawText) {
  const text = stripComments(rawText)
  const rules = []
  const atBlocks = []
  let i = 0
  const n = text.length
  while (i < n) {
    // 跳过注释
    if (text.startsWith('/*', i)) {
      const e = text.indexOf('*/', i)
      i = e < 0 ? n : e + 2
      continue
    }
    if (text[i] === '@') {
      const braceIdx = text.indexOf('{', i)
      if (braceIdx < 0) break
      const head = text.slice(i, braceIdx).trim()
      let depth = 0
      let j = braceIdx
      for (; j < n; j++) {
        if (text[j] === '{') depth++
        else if (text[j] === '}') { depth--; if (!depth) break }
      }
      atBlocks.push({ head, body: text.slice(braceIdx + 1, j), start: text.slice(0, i).split('\n').length })
      i = j + 1
      continue
    }
    const braceIdx = text.indexOf('{', i)
    if (braceIdx < 0) break
    const selector = text.slice(i, braceIdx).trim()
    let depth = 0
    let j = braceIdx
    for (; j < n; j++) {
      if (text[j] === '{') depth++
      else if (text[j] === '}') { depth--; if (!depth) break }
    }
    if (selector) {
      rules.push({
        selector,
        body: text.slice(braceIdx + 1, j),
        line: text.slice(0, i).split('\n').length,
        inAt: null,
      })
    }
    i = j + 1
  }
  return { rules, atBlocks }
}

/** 规则体 → 声明列表 (去注释) */
function decls(body) {
  const clean = body.replace(/\/\*[\s\S]*?\*\//g, '')
  return clean
    .split(';')
    .map((s) => s.trim())
    .filter(Boolean)
    .map((s) => {
      const c = s.indexOf(':')
      if (c < 0) return null
      return { prop: s.slice(0, c).trim(), value: s.slice(c + 1).trim() }
    })
    .filter(Boolean)
}

/** 选择器里的类名 */
function classesOf(selector) {
  const out = []
  for (const m of selector.matchAll(/\.([A-Za-z_][\w-]*)/g)) out.push(m[1])
  return out
}

/* ── 判定一个类名是不是 codemod 风格 ──────────────────────────────── */
const ABBR_VALUES = new Set(Object.values(PROP_ABBR))
const VALUE_SLUGS = new Set(Object.keys(VALUE_WORDS).map(valueSlug))
// 常见的 "值" 形态: 数字+单位 / 百分比 / 关键字 / var(--token)
const GENERIC_VALUE = /^(?:\d+(?:\.\d+)?(?:px|rem|em|%|vh|vw|s|ms|fr|deg)?|full|none|auto|hidden|center|start|end|between|col|row|flex|grid|block|inline|absolute|relative|fixed|sticky|nowrap|wrap|normal|bold|pointer|default|transparent|currentcolor|baseline|pointer-events|primary|secondary|tertiary|muted|brand|danger|success|warning|info|xs|sm|base|lg|xl|2xl|3xl|4xl|5xl|6xl|7xl|8xl|9xl|10px|0)$/i

/** 规则体属性名 → camelCase (与 PROP_ABBR 的键对齐) */
function camelProp(p) {
  const v = p.replace(/^-(webkit|moz|ms|o)-/, (_, v) => v)
  return v.replace(/-([a-z])/g, (_, c) => c.toUpperCase())
}

/** 值是否"像值" (用于判定缩写边界) */
function valueLike(v) {
  if (!v) return false
  if (VALUE_SLUGS.has(v)) return true
  if (/^\d+(?:\.\d+)?(?:px|rem|em|%|vh|vw|s|ms|fr|deg)?$/.test(v)) return true
  if (GENERIC_VALUE.test(v)) return true
  if (/^[a-z]+-?\d*$/.test(v)) return true
  return false
}

/**
 * 把 slug 段按"缩写边界"切成 (abbr, value) 对。
 * 值的终点判定: 先取**最长的"像值"前缀**; 取不到就退到下一个缩写边界。
 */
function splitSlug(slug) {
  const abbrs = [...ABBR_VALUES].sort((a, b) => b.length - a.length)
  const parts = []
  let pos = 0
  const isAbbrAt = (k) => {
    for (const a of abbrs) {
      if (!slug.startsWith(a, k)) continue
      const after = k + a.length
      if (after === slug.length || slug[after] === '-') return a
    }
    return null
  }
  while (pos < slug.length) {
    const abbr = isAbbrAt(pos)
    if (!abbr) {
      // 开头就不像 codemod 名 (如 "side-panel--embedded") => 人写的语义名
      if (!parts.length) return null
      // 中途断了: 剩下的并进上一个值 (值里含缩写字母时的兜底)
      const last = parts[parts.length - 1]
      last.value = `${last.value}-${slug.slice(pos)}`
      break
    }
    const vStart = pos + abbr.length + 1
    // 1) 最长"像值"前缀
    let best = null
    for (let k = slug.length; k > vStart; k--) {
      const cand = slug.slice(vStart, k)
      if (valueLike(cand)) { best = cand; break }
    }
    let value
    let next
    if (best) { value = best; next = vStart + best.length }
    else {
      // 2) 退到下一个缩写边界
      let end = slug.length
      for (let k = vStart; k < slug.length; k++) {
        if (isAbbrAt(k)) { end = k - 1; break }
      }
      value = slug.slice(vStart, end)
      next = end + 1
    }
    if (!value) return null
    parts.push({ abbr, value })
    pos = next
    if (pos < slug.length && slug[pos] === '-') pos++
  }
  return parts
}

/** 未经 VALUE_WORDS 映射的原始值 slug (旧版 codemod 的词表) */
function rawValueSlug(raw) {
  let s = raw
  const vm = /^var\(\s*--([\w-]+)\s*\)$/.exec(s)
  if (vm) s = vm[1]
  s = s.toLowerCase()
  s = s.replace(/%/g, 'pct').replace(/\./g, 'd').replace(/#/g, 'hex')
  s = s.replace(/[^a-z0-9-]+/g, '-').replace(/-+/g, '-').replace(/^-|-$/g, '')
  return s || 'v'
}

/** 类名 → { base, slug } */
function splitClass(name) {
  const i = name.indexOf('--')
  if (i <= 0) return { base: name, slug: null }
  return { base: name.slice(0, i), slug: name.slice(i + 2) }
}

/* codemod 的 styleSlug: slug.length > 56 ⇒ 截成前 48 位 + '-' + 6 位哈希 = 恰好 55 位
   ⇒ "机器快照名" 的机械判据 = slug 段恰好 55 位, 且末 6 位是哈希 */
const HASH_RE = /^([a-z0-9-]{48})-([a-z0-9]{6})$/

function analyzeClass(name, rule, cssFile) {
  const { base, slug } = splitClass(name)
  const allDecls = decls(rule.body)
  const result = {
    name, base, slug, cssFile,
    selector: rule.selector,
    line: rule.line,
    at: rule.at || null,
    decls: allDecls,
  }
  if (!slug) { result.kind = 'not-codemod'; return result }
  const hashMatch = HASH_RE.exec(slug)
  if (hashMatch) {
    result.kind = 'a-machine-snapshot'
    result.hash = hashMatch[2]
    result.truncatedPrefix = hashMatch[1]
    return result
  }
  const parts = splitSlug(slug)
  if (!parts) {
    // slug 段解不出 (abbr, value) 对 => 这不是 codemod 生成的机械名, 是人写的语义名 (可能带 '--')
    result.kind = 'not-codemod'
    result.semanticDash = true
    return result
  }
  const abbrToProp = new Map()
  for (const [prop, abbr] of Object.entries(PROP_ABBR)) abbrToProp.set(abbr, prop)

  /* ── 方向一: 规则体 → 名字 (body-driven) ──────────────────────────
     每条声明按 codemod 的规则算出它**应该**在名字里长什么样:
       token = `${abbr}-${valueSlug(value)}`
     名字里没有这个 token ⇒ 名实不符 (名字没描述这条声明)。          */
  const bodyDriven = []
  for (const d of allDecls) {
    const prop = camelProp(d.prop)
    const abbr = PROP_ABBR[prop]
    if (!abbr) { bodyDriven.push({ prop, value: d.value, token: null, status: 'no-abbr' }); continue }
    // codemod 的 slug 用的是**字面量原文**: 数字 12 -> "12"; 但写进 CSS 时变成 "12px"
    // => 一条声明要试两个候选 token
    const raw = d.value.trim()
    const vs = valueSlug(raw)
    const rvs = rawValueSlug(raw)
    const candidates = [`${abbr}-${vs}`]
    if (rvs !== vs) candidates.push(`${abbr}-${rvs}`)
    const numOnly = raw.match(/^(-?\d+(?:\.\d+)?)(px|rem|em|%)?$/)
    if (numOnly && numOnly[2] === 'px') candidates.push(`${abbr}-${numOnly[1]}`)
    const hit = candidates.find((tk) => slug.includes(tk))
    if (hit) {
      bodyDriven.push({
        prop, value: d.value, token: hit,
        status: hit === `${abbr}-${rvs}` && rvs !== vs ? 'value-word-drift' : 'ok',
      })
      continue
    }
    const sameValue = slug.includes(`-${vs}`) || slug.endsWith(`-${vs}`)
    const aliasHit = sameValue
      ? [...ABBR_VALUES].find((a) => a !== abbr && slug.includes(`${a}-${vs}`))
      : null
    bodyDriven.push({
      prop, value: d.value, token: candidates[0],
      status: aliasHit ? 'abbrev-drift' : 'body-only',
      alias: aliasHit || null,
    })
  }

  /* ── 方向二: 名字 → 规则体 (name-driven, 保守) ─────────────────── */
  const bodyProps = new Set(allDecls.map((d) => camelProp(d.prop)))
  const nameOnly = []
  for (const p of parts) {
    const prop = abbrToProp.get(p.abbr)
    if (!prop) { nameOnly.push(`${p.abbr}(未知缩写)`); continue }
    if (!bodyProps.has(prop)) nameOnly.push(`${p.abbr}→${prop}`)
  }

  const bodyOnly = bodyDriven.filter((b) => b.status === 'body-only')
  const drift = bodyDriven.filter((b) => b.status === 'abbrev-drift' || b.status === 'value-word-drift')
  const unknown = bodyDriven.filter((b) => b.status === 'no-abbr')
  result.bodyDriven = bodyDriven
  result.nameOnly = nameOnly
  result.bodyOnly = bodyOnly.map((b) => `${b.prop}: ${b.value}`)
  result.drift = drift.map((b) => `${b.prop}: ${b.value} (名字里用了 ${b.alias}-…)`)
  result.unknown = unknown.map((b) => `${b.prop}: ${b.value}`)
  result.missing = nameOnly
  result.extra = result.bodyOnly
  const inconsistent = nameOnly.length > 0 || bodyOnly.length > 0 || drift.length > 0
  result.consistent = !inconsistent
  result.subKind = nameOnly.length && bodyOnly.length ? 'both'
    : nameOnly.length ? 'name-only'
    : bodyOnly.length ? 'body-only'
    : drift.length ? 'abbrev-drift' : 'ok'
  result.kind = inconsistent ? 'b-name-mismatch' : 'c-other-codemod'
  return result
}

/* ── 扫描全部 CSS ─────────────────────────────────────────────────── */
function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (p.endsWith('.css')) out.push(p)
  }
  return out
}

const cssFiles = walk(join(SRC, 'styles'))
const report = { frontend: FRONTEND, cssFiles: [], classes: [], totals: {} }
const byFile = new Map()

for (const abs of cssFiles) {
  const rel = relative(FRONTEND, abs).replace(/\\/g, '/')
  const text = readFileSync(abs, 'utf8')
  const { rules, atBlocks } = parseCss(text)
  const fileEntry = { file: rel, rules: rules.length, atBlocks: atBlocks.map((a) => a.head), classes: [] }
  const ruleIndex = new Map()   // 类名 → 规则数组
  const addRule = (cls, rule) => {
    if (!ruleIndex.has(cls)) ruleIndex.set(cls, [])
    ruleIndex.get(cls).push(rule)
  }
  for (const rule of rules) for (const cls of classesOf(rule.selector)) addRule(cls, rule)
  for (const at of atBlocks) {
    const inner = parseCss(at.body)
    for (const rule of inner.rules) {
      for (const cls of classesOf(rule.selector)) addRule(cls, { ...rule, line: at.line, at: at.head })
    }
  }
  for (const [cls, ruleList] of ruleIndex) {
    const perRule = ruleList.map((rule) => analyzeClass(cls, rule, rel))
    const worst = perRule.find((a) => a.kind === 'b-name-mismatch')
      || perRule.find((a) => a.kind === 'a-machine-snapshot')
      || perRule[0]
    const a = { ...worst, ruleCount: ruleList.length, rules: perRule }
    if (a.kind === 'b-name-mismatch') {
      a.kind = 'b-name-mismatch'
      a.subKind = worst.subKind
      a.nameOnly = perRule.flatMap((r) => r.nameOnly || [])
      a.bodyOnly = perRule.flatMap((r) => r.bodyOnly || [])
      a.drift = perRule.flatMap((r) => r.drift || [])
      a.evidence = perRule.filter((r) => r.kind === 'b-name-mismatch').map((r) => ({ selector: r.selector, line: r.line, nameOnly: r.nameOnly, bodyOnly: r.bodyOnly, drift: r.drift }))
    }
    report.classes.push(a)
    fileEntry.classes.push({ name: cls, kind: a.kind, line: ruleList[0].line })
  }
  byFile.set(rel, fileEntry)
  report.cssFiles.push(fileEntry)
}

const uniq = new Map()
for (const c of report.classes) {
  if (!uniq.has(c.name)) uniq.set(c.name, c)
}
report.totals = {
  classOccurrences: report.classes.length,
  uniqueClasses: uniq.size,
  a_machineSnapshot: [...uniq.values()].filter((c) => c.kind === 'a-machine-snapshot').length,
  b_nameMismatch: [...uniq.values()].filter((c) => c.kind === 'b-name-mismatch').length,
  c_otherCodemod: [...uniq.values()].filter((c) => c.kind === 'c-other-codemod').length,
  notCodemod: [...uniq.values()].filter((c) => c.kind === 'not-codemod').length,
}
report.unique = [...uniq.values()]

const out = process.argv[3]
if (out) writeFileSync(out, JSON.stringify(report, null, 2), 'utf8')
else console.log(JSON.stringify(report.totals, null, 2))
