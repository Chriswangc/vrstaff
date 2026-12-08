/**
 * ⭐ 自证红探针：前端「停用闸门不许复活」守卫（frontend/tests/migrationGateRetired.test.ts）。
 *
 * 纪律：**每条新守卫必须证明自己能红** —— 对产品行为做一处变异，
 * 守卫必须变红，并记录红因。变异只在探针运行期间存在，结束即还原。
 *
 * 用法：
 *   node scripts/dev/probe_migration_gate_retired_red.mjs
 *
 * ⚠️ 必须与前端全量测试**串行**跑（并发会改写产品文件，让全量出现假红）。
 *
 * ⚠️ 变异方式：按仓库**既有前端惯例**（见 `scripts/dev/verify_ia_guards_catch_regressions.mjs`）
 *   就地改产品文件 + `finally` 写回**原始字节** + **还原自检**
 *   （后端探针用的是隔离副本；前端这边 vitest 需要 `node_modules` 解析，
 *   仓库惯例是就地改 + 还原 ⇒ 还原自检就是这里的护栏）。
 *
 * ⭐ 与后端探针的分工：后端探针（`scripts/dev/probe_migration_gate_retired_red.py`）
 *   守后端那侧（闸门模块 / route_class / 迁移载荷字面量）⇒ **6 条**；
 *   本文件守前端那侧（契约模块 / 提示组件 / store 状态位 / 样式类名）⇒ **4 条**。
 *   ⇒ 两边合起来才是「整套机制不许复活」。
 */

import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync, writeFileSync, rmSync, mkdirSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const FRONTEND = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')
const GUARD = 'tests/migrationGateRetired.test.ts'

/**
 * 变异清单：每条 = (名字, 动作)
 * 动作：
 *   'create'  ⇒ 造回一个文件（结束删掉）
 *   'insert'  ⇒ 在活着的文件里插一段（结束还原）
 */
const MUTATIONS = [
  {
    name: 'M1 前端迁移态契约模块复活（src/api/migration.ts）',
    action: 'create',
    file: 'src/api/migration.ts',
    content: `export const MIGRATION_ERROR = 'migrating'\n`,
  },
  {
    name: 'M2 前端迁移态提示组件复活（src/components/MigrationNotice.tsx）',
    action: 'create',
    file: 'src/components/MigrationNotice.tsx',
    content: `export default function MigrationNotice() {\n  return null\n}\n`,
  },
  {
    name: 'M3 前端 store 里又有 migration 状态位',
    action: 'insert',
    file: 'src/stores/office.ts',
    anchor: '  loading: false,\n',
    insert: '  loading: false,\n  migration: null,\n',
  },
  {
    name: 'M4 前端样式里又有迁移态类名',
    action: 'insert',
    file: 'src/styles/tokens.css',
    anchor: '/* ---------- KPI 行交错入场 ---------- */',
    insert: '.migration-notice {\n  color: red;\n}\n\n/* ---------- KPI 行交错入场 ---------- */',
  },
]

/** 跑守卫，返回 (退出码, 输出) */
function runGuard() {
  try {
    const out = execFileSync('npx', ['vitest', 'run', GUARD, '--reporter=basic'], {
      cwd: FRONTEND,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    })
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

const failures = []

for (const mut of MUTATIONS) {
  const path = resolve(FRONTEND, mut.file)
  let original = null
  let created = false

  try {
    if (mut.action === 'create') {
      original = existsSync(path) ? readFileSync(path, 'utf8') : null
      if (original !== null) {
        failures.push(`[${mut.name}] ❌ 文件已存在（变异前就不该存在）: ${mut.file}`)
        console.log(failures[failures.length - 1])
        continue
      }
      mkdirSync(dirname(path), { recursive: true })
      writeFileSync(path, mut.content, 'utf8')
      created = true
    } else {
      original = readFileSync(path, 'utf8')
      if (!original.includes(mut.anchor)) {
        failures.push(`[${mut.name}] ❌ 变异锚点没命中（产品文件已变？）: ${mut.file}`)
        console.log(failures[failures.length - 1])
        continue
      }
      writeFileSync(path, original.replace(mut.anchor, mut.insert), 'utf8')
    }

    const res = runGuard()
    if (res.code === 0) {
      failures.push(`[${mut.name}] ❌ 变异后守卫**没红**（退出码 0）`)
      console.log(failures[failures.length - 1])
    } else {
      const n = failedCount(res.out)
      if (n < 1) {
        failures.push(`[${mut.name}] ❌ 退出码 ${res.code} 但没数到失败用例（可能是 no tests ran）`)
        console.log(failures[failures.length - 1])
      } else {
        console.log(`✅ [${mut.name}] → 守卫变红（${n} 条失败）`)
      }
    }
  } finally {
    // ⭐ 还原：写回**原始字节**（不许用 git checkout —— 工作区有大量合法未提交改动）
    if (mut.action === 'create') {
      if (created) rmSync(path, { force: true })
    } else if (original !== null) {
      writeFileSync(path, original, 'utf8')
      // ⭐⭐ 还原**自检**：探针把工作树还回去才算跑完 ——
      // 「变异留在工作树里」= 下一个人看到的代码是**变异态**（本项目真踩过：
      // 一次探针失败把 `state.get("tool_calls_count", 0)` 留在产品文件里）。
      const now = readFileSync(path, 'utf8')
      if (now !== original) {
        failures.push(`[${mut.name}] ❌ 还原自检失败：${mut.file} 的内容与变异前不一致`)
        console.log(failures[failures.length - 1])
      }
    }
  }
}

console.log('')
if (failures.length) {
  console.log('❌ 以下变异没能证明守卫会红：')
  for (const f of failures) console.log('   -', f)
  process.exit(1)
}
console.log(`✅ ${MUTATIONS.length} 条「停用闸门不许复活（前端侧）」守卫全部成功变红过一次`)
