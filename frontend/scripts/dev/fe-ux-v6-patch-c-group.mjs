#!/usr/bin/env node
/**
 * fe-ux-v6-patch-c-group.mjs — UX-v6 C 组 (行高 + 动效时长) 一次性改写
 *
 * ⭐ 为什么用脚本而不是手工改 37 处:
 *   每处都必须**恰好命中一次** —— 少改一处 = 样式层还留字面量 (守卫会红),
 *   多改一处 = 改到了不该改的地方 (比如注释里的同名字符串)。
 *   ⇒ 脚本对每条替换报出 "命中次数", 命中数 ≠ 1 直接退出非 0。
 *
 * 口径:
 *   · 行高: 17 处字面量 (1.6×5 / 1.4×3 / 1×3 / 1.65 / 1.7 / 1.9 / 16px / 14px / 20px)
 *   · 时长: 18 处 (tokens.css) + 2 处 (shell.css) = 20 处
 *
 * 用法: node fe-ux-v6-patch-c-group.mjs <frontend-root>
 */
import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const FRONTEND = process.argv[2] || 'C:/codePlace/VRstaff/.wtfe8/frontend'

/** [文件, 原样字符串, 新字符串, 说明] */
const PATCHES = [
  // ───────────────── 行高: 17 处 ─────────────────
  ['src/styles/office.css',
    `.office-state-caption {
  font-weight: 500;
  line-height: 1.6;
}`,
    `.office-state-caption {
  font-weight: 500;
  line-height: var(--leading-body);
}`,
    'office.css · 状态说明文字 1.6 → --leading-body'],
  ['src/styles/office.css',
    `.office-chief-caption {
  font-size: var(--text-xs);
  color: var(--text-tertiary);
  line-height: 1.4;
}`,
    `.office-chief-caption {
  font-size: var(--text-xs);
  color: var(--text-tertiary);
  line-height: var(--leading-body);
}`,
    'office.css · 主管说明文字 1.4 → --leading-body'],
  ['src/styles/shell.css',
    `.msgdock-fab-label {
  line-height: 1;
}`,
    `.msgdock-fab-label {
  line-height: var(--leading-body);
}`,
    'shell.css · FAB 标签 1 → --leading-body'],
  ['src/styles/tokens.css',
    `.markdown-body {
  font-size: var(--text-md);
  line-height: 1.65;`,
    `.markdown-body {
  font-size: var(--text-md);
  line-height: var(--leading-body);`,
    'tokens.css · Markdown 正文 1.65 → --leading-body'],
  ['src/styles/tokens.css',
    `  font-size: var(--text-xs);
  line-height: 1;
  cursor: pointer;`,
    `  font-size: var(--text-xs);
  line-height: var(--leading-body);
  cursor: pointer;`,
    'tokens.css · 代码块复制按钮 1 → --leading-body'],
  ['src/styles/views/admin.css',
    `  font-family: var(--font-mono);
  font-size: var(--text-xs);
  line-height: 1.7;`,
    `  font-family: var(--font-mono);
  font-size: var(--text-xs);
  line-height: var(--leading-body);`,
    'admin.css · 代码正文 1.7 → --leading-body'],
  ['src/styles/views/admin.css',
    `  font-size: var(--text-xs);
  line-height: 1;
  color: var(--text-tertiary);`,
    `  font-size: var(--text-xs);
  line-height: var(--leading-body);
  color: var(--text-tertiary);`,
    'admin.css · 演示徽标 1 → --leading-body'],
  ['src/styles/views/app.css',
    `  font-size: var(--text-xs);
  line-height: 16px;
  padding: 0 6px;`,
    `  font-size: var(--text-xs);
  line-height: var(--leading-body);
  padding: 0 6px;`,
    'app.css · 相关度 chip 16px → --leading-body'],
  ['src/styles/views/app.css',
    `  font-size: var(--text-xs);
  line-height: 14px;
  padding: 0 4px;`,
    `  font-size: var(--text-xs);
  line-height: var(--leading-body);
  padding: 0 4px;`,
    'app.css · 用户角色 chip 14px → --leading-body'],
  ['src/styles/views/chat.css',
    `.conv-pending-tag
{
  margin-right: 6px;
  font-size: var(--text-xs);
  line-height: 1.4;
}`,
    `.conv-pending-tag
{
  margin-right: 6px;
  font-size: var(--text-xs);
  line-height: var(--leading-body);
}`,
    'chat.css · 挂起追问徽标 1.4 → --leading-body'],
  ['src/styles/views/chat.css',
    `.handoff-text--fs-base-lh-1d9-c-secondary
{
  font-size: var(--text-base);
  line-height: 1.9;`,
    `.handoff-text--fs-base-lh-1d9-c-secondary
{
  font-size: var(--text-base);
  line-height: var(--leading-body);`,
    'chat.css · 交接说明 1.9 → --leading-body'],
  ['src/styles/views/employees.css',
    `.chief-subtitle
{
  margin: var(--space-2) 0 0;
  font-size: var(--text-sm);
  color: var(--text-secondary);
  line-height: 1.6;
}`,
    `.chief-subtitle
{
  margin: var(--space-2) 0 0;
  font-size: var(--text-sm);
  color: var(--text-secondary);
  line-height: var(--leading-body);
}`,
    'employees.css · 主管区副标题 1.6 → --leading-body'],
  ['src/styles/views/employees.css',
    `.chief-meta
{
  margin-top: var(--space-1);
  font-size: var(--text-sm);
  color: var(--text-secondary);
  line-height: 1.6;
}`,
    `.chief-meta
{
  margin-top: var(--space-1);
  font-size: var(--text-sm);
  color: var(--text-secondary);
  line-height: var(--leading-body);
}`,
    'employees.css · 主管区元信息 1.6 → --leading-body'],
  ['src/styles/views/employees.css',
    `.roster-summary
{
  font-size: var(--text-sm);
  color: var(--text-secondary);
  line-height: 1.6;`,
    `.roster-summary
{
  font-size: var(--text-sm);
  color: var(--text-secondary);
  line-height: var(--leading-body);`,
    'employees.css · 花名册摘要 1.6 → --leading-body'],
  ['src/styles/views/employees.css',
    `  font-size: var(--text-xs);
  line-height: 20px;
  white-space: nowrap;`,
    `  font-size: var(--text-xs);
  line-height: var(--leading-body);
  white-space: nowrap;`,
    'employees.css · 忙闲状态 chip 20px → --leading-body'],
  ['src/styles/views/knowledge.css',
    `.docdetail-name--fs-md-c-primary
{
  font-size: var(--text-md);
  color: var(--text-primary);
  font-weight: 500;
  line-height: 1.4;`,
    `.docdetail-name--fs-md-c-primary
{
  font-size: var(--text-md);
  color: var(--text-primary);
  font-weight: 500;
  line-height: var(--leading-display);`,
    'knowledge.css · 文档名 (标题) 1.4 → --leading-display'],
  ['src/styles/views/knowledge.css',
    `.rcfg-text-lh--fs-xs-c-muted-lh-1d6
{
  font-size: var(--text-xs);
  color: var(--text-tertiary);
  line-height: 1.6;
}`,
    `.rcfg-text-lh--fs-xs-c-muted-lh-1d6
{
  font-size: var(--text-xs);
  color: var(--text-tertiary);
  line-height: var(--leading-body);
}`,
    'knowledge.css · 检索配置提示 1.6 → --leading-body'],

  // ───────────────── 时长: tokens.css 18 处 ─────────────────
  ['src/styles/tokens.css',
    'animation: skeleton-shimmer 1.4s ease-in-out infinite;',
    'animation: skeleton-shimmer var(--loop-shimmer) ease-in-out infinite;',
    'tokens.css · 骨架微光 1.4s → --loop-shimmer'],
  ['src/styles/tokens.css',
    'animation-delay: calc(var(--stagger, 0) * 40ms);',
    'animation-delay: calc(var(--stagger, 0) * var(--stagger-step));',
    'tokens.css · 交错入场步长 40ms → --stagger-step'],
  ['src/styles/tokens.css',
    'animation: breathe 2.4s var(--ease-out-expo) infinite;',
    'animation: breathe var(--loop-breathe) var(--ease-out-expo) infinite;',
    'tokens.css · 在线呼吸 2.4s → --loop-breathe'],
  ['src/styles/tokens.css',
    'animation: avatar-pulse 2.2s var(--ease-out-expo) infinite;',
    'animation: avatar-pulse var(--loop-pulse) var(--ease-out-expo) infinite;',
    'tokens.css · 头像脉冲 2.2s → --loop-pulse'],
  ['src/styles/tokens.css',
    'animation: office-code-scroll 1.8s var(--ease-out-expo) infinite;',
    'animation: office-code-scroll var(--loop-scroll) var(--ease-out-expo) infinite;',
    'tokens.css · 办公室代码滚动 1.8s → --loop-scroll'],
  ['src/styles/tokens.css',
    'animation: office-caret-blink 1.1s steps(1, end) infinite;',
    'animation: office-caret-blink var(--loop-caret) steps(1, end) infinite;',
    'tokens.css · 光标闪烁 1.1s → --loop-caret'],
  ['src/styles/tokens.css',
    'animation: office-steam-rise 2.6s var(--ease-out-expo) infinite;',
    'animation: office-steam-rise var(--loop-steam) var(--ease-out-expo) infinite;',
    'tokens.css · 蒸汽升腾 2.6s → --loop-steam'],
  ['src/styles/tokens.css',
    'animation: office-badge-breathe 2.4s var(--ease-out-expo) infinite;',
    'animation: office-badge-breathe var(--loop-breathe) var(--ease-out-expo) infinite;',
    'tokens.css · 办公徽标呼吸 2.4s → --loop-breathe'],
  ['src/styles/tokens.css',
    `.dispatch-card-to {
  animation-delay: 140ms;
}`,
    `.dispatch-card-to {
  animation-delay: var(--flow-step);
}`,
    'tokens.css · 交接卡片延迟 140ms → --flow-step'],
  ['src/styles/tokens.css',
    'animation: dispatch-march 1.3s var(--ease-out-expo) infinite;',
    'animation: dispatch-march var(--loop-march) var(--ease-out-expo) infinite;',
    'tokens.css · 交接流动 1.3s → --loop-march'],
  ['src/styles/tokens.css',
    '.dispatch-flow span:nth-child(2) { animation-delay: 280ms; }',
    '.dispatch-flow span:nth-child(2) { animation-delay: calc(var(--flow-step) * 2); }',
    'tokens.css · 流动条第 2 段 280ms → calc(--flow-step * 2)'],
  ['src/styles/tokens.css',
    '.dispatch-flow span:nth-child(3) { animation-delay: 560ms; }',
    '.dispatch-flow span:nth-child(3) { animation-delay: calc(var(--flow-step) * 4); }',
    'tokens.css · 流动条第 3 段 560ms → calc(--flow-step * 4)'],
  ['src/styles/tokens.css',
    'animation: rail-pulse 1.3s var(--ease-out-expo) infinite;',
    'animation: rail-pulse var(--loop-march) var(--ease-out-expo) infinite;',
    'tokens.css · 链路脉动 1.3s → --loop-march'],
  ['src/styles/tokens.css',
    'animation: dag-dash-march 1.6s linear infinite;',
    'animation: dag-dash-march var(--loop-flow) linear infinite;',
    'tokens.css · DAG 流光 1.6s → --loop-flow'],
  ['src/styles/tokens.css',
    `.kpi-row > .ant-col:nth-child(1) .kpi-card { animation-delay: 0ms; }
.kpi-row > .ant-col:nth-child(2) .kpi-card { animation-delay: 40ms; }
.kpi-row > .ant-col:nth-child(3) .kpi-card { animation-delay: 80ms; }
.kpi-row > .ant-col:nth-child(4) .kpi-card { animation-delay: 120ms; }`,
    `.kpi-row > .ant-col:nth-child(1) .kpi-card { animation-delay: var(--motion-instant); }
.kpi-row > .ant-col:nth-child(2) .kpi-card { animation-delay: var(--stagger-step); }
.kpi-row > .ant-col:nth-child(3) .kpi-card { animation-delay: calc(var(--stagger-step) * 2); }
.kpi-row > .ant-col:nth-child(4) .kpi-card { animation-delay: calc(var(--stagger-step) * 3); }`,
    'tokens.css · KPI 交错延迟 0/40/80/120ms → --stagger-step 步长'],

  // ───────────────── 时长: shell.css 2 处 ─────────────────
  ['src/styles/shell.css',
    `  transition: transform var(--motion-base) var(--ease-out-expo),
              visibility 0s linear var(--motion-base);`,
    `  transition: transform var(--motion-base) var(--ease-out-expo),
              visibility var(--motion-instant) linear var(--motion-base);`,
    'shell.css · 抽屉关闭态 visibility 0s → --motion-instant'],
  ['src/styles/shell.css',
    `  transition: transform var(--motion-base) var(--ease-out-expo),
              visibility 0s linear 0s;`,
    `  transition: transform var(--motion-base) var(--ease-out-expo),
              visibility var(--motion-instant) linear var(--motion-instant);`,
    'shell.css · 抽屉打开态 visibility 0s → --motion-instant'],
]

const cache = new Map()
function read(rel) {
  if (!cache.has(rel)) cache.set(rel, readFileSync(join(FRONTEND, rel), 'utf8'))
  return cache.get(rel)
}

let applied = 0
const failures = []
for (const [rel, from, to, note] of PATCHES) {
  const text = read(rel)
  const hits = text.split(from).length - 1
  if (hits !== 1) {
    failures.push(`${rel} · 命中 ${hits} 次 (期望 1) · ${note}`)
    continue
  }
  cache.set(rel, text.replace(from, to))
  applied += 1
  console.log(`OK  ${rel} · ${note}`)
}

for (const [rel, text] of cache) writeFileSync(join(FRONTEND, rel), text, 'utf8')

console.log(`\n应用 ${applied}/${PATCHES.length} 处`)
if (failures.length) {
  console.error('\n失败:')
  for (const f of failures) console.error(`  ✗ ${f}`)
  process.exit(1)
}
