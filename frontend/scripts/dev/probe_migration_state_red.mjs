/**
 * ⭐ 自证红探针：前端「迁移态」守卫（frontend/tests/migrationState.test.tsx）。
 *
 * 纪律：**每条新守卫必须证明自己能红** —— 对产品行为做一处变异，
 * 守卫必须变红，并记录红因。变异只在探针运行期间存在，结束即还原。
 *
 * 用法：
 *   node scripts/dev/probe_migration_state_red.mjs
 *
 * ⚠️ 必须与前端全量测试**串行**跑（并发会改写产品文件，让全量出现假红）。
 */

import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const FRONTEND = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')
const GUARD = 'tests/migrationState.test.tsx'

/**
 * 变异清单：每条 = (名字, 相对路径, 正则锚点, 替换)
 * ⚠️ 正则里用 `\r?\n` 兼容 CRLF/LF 两种换行（本仓 core.autocrlf=true，
 *   工作区可能是 CRLF）—— 用字面量字符串匹配会在 CRLF 文件上**匹配不到**，
 *   探针会「静默什么都没测」。
 */
const MUTATIONS = [
  {
    name: 'M1 客户端认不出迁移载荷（去掉 MigrationError 分支）',
    file: 'src/api/client.ts',
    pattern: /\n\s*const info = parseMigrationInfo\(err\)\n\s*if \(info\) throw new MigrationError\(info\)/,
    replace: '\n    const info = null as unknown as ReturnType<typeof parseMigrationInfo>',
    minRed: 1,
  },
  {
    name: 'M2 办公室 store 不认迁移态（去掉 isMigrationError 分支）',
    file: 'src/stores/office.ts',
    pattern: /\n\s*if \(isMigrationError\(e\)\) \{\n\s*set\(\{ migration: e\.info, error: null, loading: false \}\)\n\s*return\n\s*\}/,
    replace: '',
    minRed: 1,
  },
  {
    name: 'M3 名册 store 不认迁移态（去掉 isMigrationError 分支）',
    file: 'src/stores/workforce.ts',
    pattern: /\n\s*if \(isMigrationError\(e\)\) \{\n\s*set\(\{ loadingRoster: false, migration: e\.info \}\)\n\s*return\n\s*\}/,
    replace: '',
    minRed: 1,
  },
  {
    name: 'M4 界面不说真话（MigrationNotice 的标题被抹掉）',
    file: 'src/components/MigrationNotice.tsx',
    pattern: /<span className="migration-notice-title" data-testid="migration-notice-title">\s*功能升级中\s*<\/span>/,
    replace: '<span className="migration-notice-title" data-testid="migration-notice-title"></span>',
    minRed: 1,
  },
]

/** 跑守卫，返回 (退出码, 输出) */
function runGuard() {
  try {
    const out = execFileSync(
      'npx',
      ['vitest', 'run', GUARD, '--reporter=basic'],
      { cwd: FRONTEND, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] },
    )
    return { code: 0, out }
  } catch (e) {
    return { code: e.status ?? 1, out: `${e.stdout ?? ''}\n${e.stderr ?? ''}` }
  }
}

/** 从 vitest 输出里取失败条数 */
function failedCount(out) {
  const m = out.match(/(\d+)\s+failed/i)
  return m ? Number(m[1]) : 0
}

let failures = []
for (const mut of MUTATIONS) {
  const path = resolve(FRONTEND, mut.file)
  const original = readFileSync(path, 'utf8')
  if (!mut.pattern.test(original)) {
    failures.push(`[${mut.name}] ❌ 变异锚点没命中（产品文件已变？）: ${mut.file}`)
    console.log(failures[failures.length - 1])
    continue
  }
  writeFileSync(path, original.replace(mut.pattern, mut.replace), 'utf8')
  let res
  try {
    res = runGuard()
  } finally {
    writeFileSync(path, original, 'utf8') // ⚠️ 必须还原
  }
  const nRed = failedCount(res.out)
  const ok = res.code !== 0 && nRed >= mut.minRed
  console.log(`${ok ? '✅' : '❌'} [${mut.name}] → 退出码 ${res.code} | 红了 ${nRed} 条（期望 ≥ ${mut.minRed}）`)
  if (!ok) {
    failures.push(
      res.code === 0
        ? `[${mut.name}] ❌ 守卫**没有变红** —— 这条守卫守不住东西`
        : `[${mut.name}] ❌ 只红了 ${nRed} 条（期望 ≥ ${mut.minRed} 条）—— 覆盖面不足`,
    )
  }
}

console.log('')
if (failures.length) {
  failures.forEach((f) => console.log(f))
  process.exit(1)
}
console.log(`全部 ${MUTATIONS.length} 个变异都被守卫打红 ✅`)
