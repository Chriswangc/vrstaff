#!/usr/bin/env node
/** fe-ux-v6-renumber-report.mjs — 把交付报告里 §3.x 的小节编号理顺（插入后出现的顺序问题） */
import { readFileSync, writeFileSync } from 'node:fs'

const p = process.argv[2]
let s = readFileSync(p, 'utf8')

// 先改交叉引用 (从大到小, 避免撞号)
s = s.replace(/§3\.10/g, '§3.@9@')
s = s.replace(/§3\.9/g, '§3.@8@')
s = s.replace(/§3\.8/g, '§3.@7@')
s = s.replace(/§3\.7/g, '§3.@10@')
s = s.replace(/§3\.@10@/g, '§3.10').replace(/§3\.@9@/g, '§3.9')
s = s.replace(/§3\.@8@/g, '§3.8').replace(/§3\.@7@/g, '§3.7')

// 再改小节标题
s = s.replace('### 3.8 评审驳回项 · 间距归位（2026-11-21）', '### 3.7 评审驳回项 · 间距归位（2026-11-21）')
s = s.replace('### 3.9 评审改判 · #14 死约束（已按证据删除）', '### 3.8 评审改判 · #14 死约束（已按证据删除）')
s = s.replace("### 3.10 评审\"盯一处\"· inlineStyleBudget 的 +2 行（不是放宽预算）", '### 3.9 评审"盯一处"· inlineStyleBudget 的 +2 行（不是放宽预算）')
s = s.replace('### 3.7 红线自查（TEAM.md §3 前端美观）', '### 3.10 红线自查（TEAM.md §3 前端美观）')

writeFileSync(p, s, 'utf8')
console.log('renumbered')
