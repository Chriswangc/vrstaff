#!/usr/bin/env node
/**
 * fe-ux-v6-ctx.mjs — 按行号打印文件上下文（Windows 下 PowerShell 的
 * Get-Content / Select-String 行号会漂移，这里统一以 Node 读文件的切分口径为准）。
 *
 * 用法: node fe-ux-v6-ctx.mjs <file> <line> [before] [after] [file2 line2 ...]
 */
import { readFileSync } from 'node:fs';

const argv = process.argv.slice(2);
if (argv.length < 2) {
  console.error('usage: fe-ux-v6-ctx.mjs <file> <line> [before] [after] ...');
  process.exit(2);
}
const out = [];
for (let i = 0; i < argv.length; i += 1) {
  const file = argv[i];
  const line = Number(argv[i + 1]);
  const before = Number(argv[i + 2] ?? 8);
  const after = Number(argv[i + 3] ?? 8);
  const lines = readFileSync(file, 'utf8').split(/\r?\n/);
  out.push(`=== ${file} : ${line} (total ${lines.length} lines) ===`);
  const from = Math.max(1, line - before);
  const to = Math.min(lines.length, line + after);
  for (let n = from; n <= to; n += 1) out.push(`${n}: ${lines[n - 1]}`);
  i += 3;
}
console.log(out.join('\n'));
