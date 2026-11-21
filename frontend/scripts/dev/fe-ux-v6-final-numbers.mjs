#!/usr/bin/env node
/** fe-ux-v6-final-numbers.mjs — 交付报告用的最终数字 (每条标明口径) */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import ts from 'typescript'

const FRONTEND = process.argv[2] || process.cwd()
const SRC = join(FRONTEND, 'src')

function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

const tsx = walk(SRC).filter((f) => f.endsWith('.tsx'))

/** 口径①: `.tsx` 真实站点的 `style={` 属性出现次数 (跨行算一次)。 */
let styleAttr = 0
let cssVars = 0
let stylesDot = 0
let constStyle = 0
let merged = 0
let inlineObj = 0
let other = 0
for (const abs of tsx) {
  const text = readFileSync(abs, 'utf8')
  const sf = ts.createSourceFile(abs, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const visit = (node) => {
    if (ts.isJsxAttribute(node) && node.name.getText(sf) === 'style' && node.initializer) {
      const init = node.initializer
      if (!ts.isJsxExpression(init) || !init.expression) return
      const expr = init.expression
      styleAttr += 1
      if (ts.isCallExpression(expr) && expr.expression.getText(sf) === 'cssVars') cssVars += 1
      else if (ts.isPropertyAccessExpression(expr) && expr.expression.getText(sf) === 'styles') stylesDot += 1
      else if (ts.isObjectLiteralExpression(expr)) inlineObj += 1
      else if (ts.isIdentifier(expr)) {
        const name = expr.getText(sf)
        if (name === 'merged') merged += 1
        else if (/Style$/.test(name)) constStyle += 1
        else other += 1
      } else other += 1
    }
    ts.forEachChild(node, visit)
  }
  visit(sf)
}

console.log('【口径① `.tsx` 真实站点的 style= 属性】')
console.log(`  style={} 合计          ${styleAttr}`)
console.log(`    style={cssVars(      ${cssVars}   (运行时值通道)`)
console.log(`    style={styles.xxx}   ${stylesDot}   (map 形态模块级对象)`)
console.log(`    style={xxxStyle}     ${constStyle}   (flat 形态模块级对象)`)
console.log(`    style={merged}       ${merged}   (局部合并对象 · 登记豁免)`)
console.log(`    style={{…}}          ${inlineObj}   (对象字面量: 图表图形属性 + antd Dragger)`)
console.log(`    其它                 ${other}`)
console.log(`  ⇒ 模块级样式对象引用    ${stylesDot + constStyle}`)

/** 口径②: PRD F-13-a 的 `style={{` 对象字面量条数 (inlineStyleBudget 守卫同口径)。 */
const literalSites = []
for (const abs of tsx) {
  const text = readFileSync(abs, 'utf8')
  const sf = ts.createSourceFile(abs, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const visit = (node) => {
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const attr = node.attributes.properties.find(
        (p) => ts.isJsxAttribute(p) && p.name.getText(sf) === 'style',
      )
      if (attr && ts.isJsxAttribute(attr) && attr.initializer) {
        const init = attr.initializer
        if (ts.isJsxExpression(init) && init.expression && ts.isObjectLiteralExpression(init.expression)) {
          literalSites.push(
            `${relative(SRC, abs).replace(/\\/g, '/')}:${sf.getLineAndCharacterOfPosition(attr.getStart(sf)).line + 1}`,
          )
        }
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(sf)
}
console.log('\n【口径② PRD F-13-a: style={{ 对象字面量条数 (上限 60)】')
console.log(`  ${literalSites.length}  ${literalSites.join('  ')}`)

/** 口径③: 样式层的行高 / 时长 / 字号字面量。 */
const cssFiles = walk(join(SRC, 'styles')).filter((f) => f.endsWith('.css'))
let lh = 0
let dur = 0
let fs = 0
for (const abs of cssFiles) {
  const text = readFileSync(abs, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
  const body = abs.endsWith('tokens.css')
    ? text.replace(/:root\s*\{[^{}]*\}/g, ':root{}')
    : text
  for (const line of body.split(/\r?\n/)) {
    if (/line-height\s*:\s*[^;v]/.test(line) && !/var\(--leading-/.test(line)) lh += 1
    if (/^\s*(animation|animation-delay|transition|transition-duration)\s*:\s*[^;]*[0-9](ms|s)\b/.test(line)) dur += 1
    if (/font-size\s*:\s*\d+px/.test(line)) fs += 1
  }
}
console.log('\n【口径③ 样式层字面量 (tokens.css 的 :root token 定义除外)】')
console.log(`  行高字面量 ${lh} · 时长字面量 ${dur} · 字号 px 字面量 ${fs}`)

/** 口径④: 带 -- 的快照类名存量。 */
const blob = cssFiles.map((f) => readFileSync(f, 'utf8')).join('\n')
const snap = new Set()
for (const m of blob.matchAll(/\.([A-Za-z0-9_-]+--[A-Za-z0-9_-]+)/g)) snap.add(m[1])
console.log(`\n【口径④ 样式层带 -- 的快照类名存量】${snap.size}`)
