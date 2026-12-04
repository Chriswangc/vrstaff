/**
 * ============================================================
 * verify_docchain_guards_catch_regressions.mjs
 *   —— 本批(文档链 / 会话落库)守卫的「自证会红」执行器 (2026-10-29)
 * ============================================================
 *
 * ⭐⭐ 为什么需要它:
 *   AGENTS.md §7.5 要求「新写 / 改写的守卫必须证明自己能红」。
 *   前端已有 `verify_ia_guards_catch_regressions.mjs` 覆盖双模块 IA 那批守卫,
 *   本脚本是**同一套判据**下针对本批新增守卫的执行器:
 *
 *     1. 必须真的变红 —— 退出码非 0 只是必要条件;
 *     2. ⭐⭐ 必须是**预期的那条用例**变红 —— 别的用例红不算数
 *        (一个变体可能因为**别的原因**红, 那它根本没守住目标性质);
 *     3. 变异必须**恰好命中一次** —— 命中 0 次 = 变异没生效 = 那条验证是空跑;
 *     4. 无论成败, **必须还原**被改的文件 (finally 兜底)。
 *
 * 用法:
 *   cd frontend && node scripts/dev/verify_docchain_guards_catch_regressions.mjs
 *   node scripts/dev/verify_docchain_guards_catch_regressions.mjs --only=doc-detail-error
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
 * ⭐ 变异清单 —— 每条把产品**改坏**成那个缺陷真实发生时的样子。
 *
 *   guard  = 要跑的守卫文件(相对 frontend/)
 *   target = 被临时改坏的产品文件(相对 frontend/)
 *   edits  = [{from, to}] 逐个精确替换(锚点必须**恰好命中一次**)
 *   expect = 预期变红的**那条用例**的名字片段(判红因, 不只判退出码)
 */
const CASES = [
  {
    id: 'doc-detail-error',
    guard: 'tests/documentDetailStatus.test.tsx',
    target: 'src/components/DocumentDetailPanel.tsx',
    edits: [
      {
        from: "      {doc.status === 'error' && (",
        to: '      {false && (',
      },
    ],
    expect: '导入失败的文档',
    why: '详情面板不再显示失败区块 ⇒ 一次导入失败被演成"文档是空的"',
  },
  {
    id: 'doc-detail-error-reason',
    guard: 'tests/documentDetailStatus.test.tsx',
    target: 'src/components/DocumentDetailPanel.tsx',
    edits: [
      {
        from: "            {doc.error_msg || '未知错误'}",
        to: "            {'未知错误'}",
      },
    ],
    expect: '失败原因',
    why: '失败原因被吞掉 ⇒ 用户只知道"失败了", 不知道为什么',
  },
  {
    id: 'conv-pending-title-mark',
    guard: 'tests/conversationAutoTitle.test.ts',
    target: 'src/stores/conversation.ts',
    edits: [
      {
        from: [
          '    if (nextConv.title !== conv.title) {',
          '      nextConv.pendingTitle = nextConv.title',
          '    }',
        ].join('\n'),
        to: '    // 变异: 不再记下待落库的标题',
      },
    ],
    expect: '记下待落库的标题',
    why: '改名只留在内存 ⇒ 刷新后打回占位名"新对话"',
  },
  {
    id: 'conv-flush-wiring',
    guard: 'tests/conversationAutoTitle.test.ts',
    target: 'src/stores/chat.ts',
    edits: [
      {
        from: 'await useConversationStore.getState().flushPendingTitle(convId)',
        to: 'void 0 // 变异: 不落库',
      },
    ],
    expect: '拿到响应头之后落库',
    why: '没人调用 flushPendingTitle ⇒ 自动命名永远落不了库',
  },
  {
    id: 'conv-rename-optimistic',
    guard: 'tests/conversationAutoTitle.test.ts',
    target: 'src/stores/conversation.ts',
    edits: [
      {
        from: [
          '    set((state) => ({',
          '      conversations: state.conversations.map((c) =>',
          '        c.id === id ? { ...c, title, pendingTitle: undefined } : c,',
          '      ),',
          '    }))',
        ].join('\n'),
        to: '    void id\n    void title // 变异: 本地不即时更新',
      },
    ],
    expect: '用户手动改过的标题不会被自动命名覆盖',
    why: '改名要等一个往返 ⇒ 那个窗口里用户的消息把刚改的名字盖回自动命名',
  },
  {
    id: 'conv-rename-create-fallback',
    guard: 'tests/conversationRenamePersist.test.ts',
    target: 'src/stores/conversation.ts',
    edits: [
      {
        from: 'await apiCreateConversation(title, id)',
        to: 'void 0 // 变异: 改名失败不再把草稿建出来',
      },
    ],
    expect: '会话还没落库时改名',
    why: '草稿改名 404 后不建出来 ⇒ 名字与会话一起消失(刷新即丢)',
  },
  {
    id: 'obs-run-empty-state',
    guard: 'tests/observabilityRunEmpty.test.tsx',
    target: 'src/components/pages/ObservabilityPage.tsx',
    edits: [
      {
        from: '{spans && spans.length === 0 && (',
        to: '{false && (',
      },
    ],
    expect: '没有 span 的 run',
    why: '查不到 run 时不再说明 ⇒ "算不出来"被演成"没有", 界面一片空白',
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
 * ⭐⭐ 行尾归一 (2026-10-29 修正)。
 *
 *   本仓库**混着** CRLF 与 LF:
 *     · `src/stores/conversation.ts` 是 CRLF
 *     · `src/stores/chat.ts` / `src/components/DocumentDetailPanel.tsx` 等是 LF
 *   ⇒ 锚点里写死 '\n' 的**多行**锚点, 打在 CRLF 文件上**必然命中 0 次**。
 *
 *   ⭐ 危险的不是"命中 0 次"本身 —— 脚本本来就会把它判成"变异没生效"并作废,
 *     **不会假绿**。真正的问题是: 它会让一整批本该自证会红的验证**白跑**,
 *     而失败信息("锚点命中 0 次")完全指不到"行尾"这个真因。
 *   ⇒ 匹配前统一归一成 LF, 写回时按原文件的主导行尾转回去。
 */
function detectEol(text) {
  return text.includes('\r\n') ? '\r\n' : '\n'
}
function toLf(text) {
  return text.replace(/\r\n/g, '\n')
}
function fromLf(text, eol) {
  return eol === '\n' ? text : text.replace(/\n/g, eol)
}

/**
 * 跑一个守卫文件, 返回结构化结果。
 *
 * ⭐⭐ 用 vitest 的 **json reporter**, 不用人读输出做正则:
 *   人读输出里夹着 ANSI 颜色码, `Tests  N failed` 这类正则会静默失配 ——
 *   于是"守卫其实红了, 但脚本判成没红"。判据只建立在结构化输出上。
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

log(`\n=== 本批守卫「自证会红」验证 (${selected.length} 条) ===\n`)

let failedCases = 0
for (const c of selected) {
  const original = readText(c.target)
  // ⭐ 行尾归一后再匹配(见 toLf 的注释) —— 写回时再转回原文件的主导行尾。
  const eol = detectEol(original)
  const originalLf = toLf(original)

  // ⭐ 变异锚点必须**恰好命中一次** —— 命中 0 次说明这份代码已经变了,
  //   变异会静默不生效 ⇒ 那条验证就是空跑(会给人"通过了"的错觉)。
  let mutated = originalLf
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
    log(`   (提示: 多行锚点曾经因为 CRLF/LF 不匹配而恒命中 0 次 —— 本脚本已做行尾归一;`)
    log(`    若仍命中 0 次, 说明**代码真的变了**, 锚点该更新了)`)
    failedCases++
    continue
  }

  let result
  try {
    writeText(c.target, fromLf(mutated, eol))
    result = runGuard(c.guard)
  } finally {
    // ⭐ 无论成败都还原 —— 否则工作区会带着变异残留。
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
