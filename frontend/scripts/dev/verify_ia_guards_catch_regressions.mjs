/**
 * ============================================================
 * verify_ia_guards_catch_regressions.mjs
 *   —— 双模块 IA 重塑守卫的「自证会红」执行器 (2026-10-29)
 * ============================================================
 *
 * ⭐⭐ 为什么需要它:
 *   AGENTS.md §7.5 / SPEC §八 要求「新写 / 改写的守卫必须证明自己能红」。
 *   后端有 `backend/scripts/dev/verify_e2e_catches_regressions.py` 做这件事,
 *   但**前端这一层一直没有对应工具** ——
 *   于是"守卫全绿"在这条链路上只是"代码符合守卫的期望",
 *   而不是"守卫能守住这个性质"。
 *
 *   本轮就撞上了: 员工详情抽屉的**嵌套抽屉缺陷**(内容被 portal 甩到 body,
 *   外层抽屉看起来是空的)溜过了全部前端单测 ——
 *   因为改写前的守卫断言的是"抽屉 store 的 kind 变了"(机制),
 *   而不是"内容真的在抽屉里"(效果)。是浏览器级回归抓到的。
 *
 * ⭐ 判据 (与后端脚本同款, 但更严):
 *   1. **必须真的变红** —— 退出码非 0 只是必要条件;
 *   2. ⭐⭐ **必须是「预期的那条用例」变红** —— 别的用例红不算数。
 *      (一个变体可能因为**别的原因**红, 那它根本没守住目标性质。)
 *   3. 变异必须**恰好命中一次** —— 命中 0 次 = 变异没生效 = 那条验证是空跑。
 *   4. 无论成败, **必须还原**被改的文件 (finally 兜底)。
 *
 * 用法:
 *   cd frontend && node scripts/dev/verify_ia_guards_catch_regressions.mjs
 *   node scripts/dev/verify_ia_guards_catch_regressions.mjs --only=nested-drawer
 *
 * 退出码: 0 = 全部自证会红; 1 = 有用例没红 (守卫无效) 或工具自身坏了。
 * ============================================================
 */

import { readFileSync, writeFileSync, existsSync, mkdirSync, rmSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')
const TMP_DIR = join(ROOT, 'node_modules', '.cache', 'vrstaff-guard-verify')

/**
 * ⭐ 变异清单。
 *
 * 每条 = { id, guard, target, edits, expect, why }
 *   guard  = 要跑的守卫文件(相对 frontend/)
 *   target = 被临时改坏的产品文件(相对 frontend/)
 *   edits  = [{from, to}] 逐个精确替换 (锚点必须**恰好命中一次**)
 *   expect = 预期变红的**那条用例**的名字片段(判红因, 不只判退出码)
 *
 * ⚠️ 变异的目的是"把产品**改坏**成那个缺陷的形态", 所以它要尽量贴近
 *   缺陷**真实发生时的样子** (包括当初漏掉它的那个 import 也要还原),
 *   否则红的原因会变成"模块加载失败"而不是"性质被破坏"。
 */
const CASES = [
  {
    // ⭐⭐ 8-W: 这两条用例**共用同一组 edits**, 只是"判红的是哪条用例"不同 ——
    //   同一条变异(把正文重新套一层抽屉)必须能同时打红两个守卫:
    //   ① "全页面只有一个抽屉" (嵌套 ⇒ 两个 .ant-drawer)
    //   ② "抽屉里能看到这位员工的名字" (内容被 portal 甩到外层外面)
    //   ⚠️ 变异**不再**靠"恢复那个已删的 OfficeEmployeeDrawer 默认导出"来实现 ——
    //   8-W 把那个外壳删掉了 (生产零引用, 且它不带 mask={false});
    //   照旧改回去会变成"模块加载失败"式红 ⇒ **无效变异** (红因指错方向)。
    //   ⇒ 改成直接用 antd 的 Drawer 套一层, 复刻缺陷**真实发生时的样子**。
    id: 'nested-drawer',
    guard: 'tests/appDrawer.test.tsx',
    target: 'src/components/AppDrawer.tsx',
    edits: [
      {
        from: "import { Drawer } from 'antd'",
        to: "import { Drawer, Drawer as NestedDrawer } from 'antd'",
      },
      {
        from: "        {kind === 'employee' && (",
        to: '        {kind === \'employee\' && (\n          <NestedDrawer open width={480} title="员工详情">',
      },
      {
        from: '          />\n        )}\n      </Drawer>',
        to: '          /></NestedDrawer>\n        )}\n      </Drawer>',
      },
    ],
    expect: '全页面只有**一个**抽屉',
    why: '把正文重新套一层抽屉 ⇒ 嵌套抽屉 ⇒ 外层看起来是空的',
  },
  {
    id: 'drawer-content-outside',
    guard: 'tests/appDrawer.test.tsx',
    target: 'src/components/AppDrawer.tsx',
    edits: [
      {
        from: "import { Drawer } from 'antd'",
        to: "import { Drawer, Drawer as NestedDrawer } from 'antd'",
      },
      {
        from: "        {kind === 'employee' && (",
        to: '        {kind === \'employee\' && (\n          <NestedDrawer open width={480} title="员工详情">',
      },
      {
        from: '          />\n        )}\n      </Drawer>',
        to: '          /></NestedDrawer>\n        )}\n      </Drawer>',
      },
    ],
    expect: '抽屉里能看到这位员工的名字与岗位',
    why: '同上: 内容跑到 portal 里, 不在抽屉内',
  },
  {
    id: 'drawer-mask',
    guard: 'tests/appDrawer.test.tsx',
    target: 'src/components/AppDrawer.tsx',
    edits: [
      {
        from: '        mask={false}',
        to: '        mask',
      },
    ],
    expect: '没有全屏遮罩',
    why: '遮罩挡住左栏 ⇒ 开着抽屉就切不了模块',
  },
  {
    id: 'drawer-yields-to-workspace',
    guard: 'tests/appDrawer.test.tsx',
    target: 'src/components/AppDrawer.tsx',
    edits: [
      {
        from: "    if (pendingView === 'workspace') close()",
        to: '    void pendingView',
      },
    ],
    expect: '进入工作台',
    why: '跳工作台时抽屉不让位 ⇒ 工作台被抽屉盖住',
  },
  {
    id: 'nav-drawer-branch',
    guard: 'tests/moduleDeepLink.test.ts',
    target: 'src/shell/navigation.ts',
    edits: [
      {
        from: "  if (VIEWS[view].nav === 'drawer') {",
        to: '  if (false) {',
      },
    ],
    expect: 'docs / graph 是抽屉型',
    why: '抽屉分支失效 ⇒ docs/graph 变成画布, 详情不再是抽屉',
  },
  {
    id: 'nav-single-owner',
    guard: 'tests/moduleDeepLink.test.ts',
    target: 'src/views.ts',
    edits: [
      {
        from: 'export const SETTINGS_VIEWS: View[] = [',
        to: [
          '/** ⭐ 变异: 第二处"是不是抽屉型"的判断 —— 用来验证单一主人守卫会红。 */',
          'export function isDrawerView(v: View): boolean {',
          "  return VIEWS[v].nav === 'drawer'",
          '}',
          '',
          'export const SETTINGS_VIEWS: View[] = [',
        ].join('\n'),
      },
    ],
    expect: '不许再有 nav==="drawer" 的分支',
    why: '规则出现第二个主人 ⇒ 纯函数成了没人用的摆设',
  },
  {
    id: 'views-reachability',
    guard: 'tests/viewsRegistry.test.ts',
    target: 'src/views.ts',
    edits: [
      {
        from: "  documents: ['docs', 'graph'],",
        to: "  documents: ['docs'],",
      },
    ],
    expect: '14 个 view id 一个都可达',
    why: '少一个入口 ⇒ view 变成死条目',
  },
  {
    id: 'module-rail-groups',
    guard: 'tests/moduleRail.test.tsx',
    target: 'src/shell/ModuleRail.tsx',
    edits: [
      {
        from: '  const groups = railGroupsOf(module)',
        to: "  const groups = railGroupsOf('workforce')",
      },
    ],
    expect: '分组随模块**整体替换**',
    why: '分组不随模块换 ⇒ 两个模块的入口混在一起',
  },
  {
    id: 'msgdock-no-jump',
    guard: 'tests/messageDock.test.tsx',
    target: 'src/components/MessageDock.tsx',
    edits: [
      {
        from: "import { useDrawerStore } from '../stores/drawer'",
        to: "import { useDrawerStore } from '../stores/drawer'\nimport { useNavigationStore } from '../stores/navigation'",
      },
      {
        from: "    openDrawer('notification')",
        to: "    openDrawer('notification')\n    useNavigationStore.getState().jumpToView('approvals')",
      },
    ],
    expect: '不发生任何画布跳转',
    why: '通知替用户做跳转决定 ⇒ 本轮核心语义被破坏',
  },
  {
    id: 'dead-shell-class',
    guard: 'tests/shellClassGuard.test.ts',
    target: 'src/styles/shell.css',
    edits: [
      {
        from: '.rail-item {',
        to: '.station-rail {\n  display: flex;\n}\n\n.rail-item {',
      },
    ],
    expect: '不含已退场组件',
    why: '已退场组件的死规则回到样式层 ⇒ 读起来"像"在工作',
  },
]

/** 只跑某一条 (--only=<id>)。 */
const onlyArg = process.argv.find((a) => a.startsWith('--only='))
const only = onlyArg ? onlyArg.slice('--only='.length) : null

function log(...args) {
  console.log(...args)
}

function readText(rel) {
  return readFileSync(join(ROOT, rel), 'utf8')
}

function writeText(rel, text) {
  writeFileSync(join(ROOT, rel), text, 'utf8')
}

/**
 * 跑一个守卫文件, 返回结构化结果。
 *
 * ⭐⭐ 用 vitest 的 **json reporter**, 不用人读输出做正则:
 *   人读输出里夹着 ANSI 颜色码, `Tests  N failed` 这类正则会静默失配 ——
 *   于是"守卫其实红了, 但脚本判成没红"。这在本项目已经踩过。
 *   判据只建立在结构化输出上。
 */
function runGuard(guardRel) {
  mkdirSync(TMP_DIR, { recursive: true })
  const outFile = join(TMP_DIR, `result-${Date.now()}-${Math.random().toString(36).slice(2)}.json`)
  let raw = ''
  let exitCode = 0
  try {
    raw = execFileSync(
      process.execPath,
      [
        join(ROOT, 'node_modules', 'vitest', 'vitest.mjs'),
        'run',
        guardRel,
        '--reporter=json',
        `--outputFile=${outFile}`,
      ],
      { cwd: ROOT, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], timeout: 900_000 },
    )
  } catch (e) {
    // ⭐ 退出码非 0 是**预期内**的(守卫要红) —— 但输出仍要收上来。
    raw = `${e.stdout ?? ''}\n${e.stderr ?? ''}`
    exitCode = typeof e.status === 'number' ? e.status : 1
  }

  if (!existsSync(outFile)) {
    return { ok: false, reason: 'json 输出文件没生成 —— 工具坏了, 不是守卫没红', raw, exitCode }
  }
  let json
  try {
    json = JSON.parse(readFileSync(outFile, 'utf8'))
  } catch (e) {
    return { ok: false, reason: `json 解析失败: ${e.message}`, raw, exitCode }
  }
  rmSync(outFile, { force: true })

  const failed = []
  const passed = []
  for (const suite of json.testResults ?? []) {
    for (const t of suite.assertionResults ?? []) {
      const name = `${t.fullName ?? t.title ?? ''}`
      if (t.status === 'failed') failed.push(name)
      else if (t.status === 'passed') passed.push(name)
    }
  }
  return { ok: true, failed, passed, raw, exitCode }
}

const selected = only ? CASES.filter((c) => c.id === only) : CASES
if (selected.length === 0) {
  log(`❌ 没有 id 为 "${only}" 的变异用例`)
  process.exit(1)
}

log(`\n=== 双模块 IA 守卫「自证会红」验证 (${selected.length} 条) ===\n`)

let failedCases = 0
for (const c of selected) {
  const original = readText(c.target)

  // ⭐ 变异锚点必须**恰好命中一次** —— 命中 0 次说明这份代码已经变了,
  //   变异会静默不生效 ⇒ 那条验证就是空跑(会给人"通过了"的错觉)。
  let mutated = original
  let anchorBroken = null
  for (const edit of c.edits) {
    const hits = mutated.split(edit.from).length - 1
    if (hits !== 1) {
      anchorBroken = `锚点命中 ${hits} 次(应为 1 次): ${JSON.stringify(edit.from.slice(0, 60))}`
      break
    }
    mutated = mutated.replace(edit.from, edit.to)
  }
  if (anchorBroken) {
    log(`❌ ${c.id}: ${anchorBroken} —— 变异没生效, 本条作废`)
    failedCases++
    continue
  }

  let result
  try {
    writeText(c.target, mutated)
    result = runGuard(c.guard)
  } finally {
    // ⭐ 无论成败都还原 —— 否则工作区会带着变异残留(本项目踩过:
    //   还原只认"自己的残留"会把别人的在途改动一起抹掉)。
    writeText(c.target, original)
  }

  if (!result.ok) {
    log(`❌ ${c.id}: ${result.reason}`)
    log('   --- 原始输出尾部 ---')
    log(result.raw.slice(-2000))
    failedCases++
    continue
  }

  const target = result.failed.find((n) => n.includes(c.expect))
  if (target) {
    log(`✅ ${c.id}: 预期用例真的红了 → 「${target}」`)
    log(`   (${c.why}; 本次变红用例共 ${result.failed.length} 条)`)
  } else {
    failedCases++
    log(`❌ ${c.id}: 守卫没红, 或者红的是**别的**用例`)
    log(`   预期红: 包含「${c.expect}」的用例`)
    log(`   实际红: ${result.failed.length ? result.failed.join(' | ') : '(一条都没红)'}`)
    log(`   (${c.why})`)
    if (result.failed.length === 0) {
      log('   --- 原始输出尾部 ---')
      log(result.raw.slice(-2000))
    }
  }
  log('')
}

if (failedCases > 0) {
  log(`=== ❌ ${failedCases}/${selected.length} 条没能自证会红 ===\n`)
  process.exit(1)
}
log(`=== ✅ 全部 ${selected.length} 条都自证会红 ===\n`)
process.exit(0)
