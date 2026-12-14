#!/usr/bin/env node
/**
 * probe_moduleswitch_layout_red.mjs
 *   —— 证明「模块切换水平排布」这条**浏览器级**守卫真的会红
 *
 * ⭐ 为什么需要它:
 *   AGENTS.md §7.5 / SPEC §八 要求「新写 / 改写的守卫必须证明自己能红」。
 *   2026-10-29 用户要求把模块切换从竖排改成横排, 为此在
 *   `e2e/shell.spec.ts` 新增了两条守卫:
 *     ① 两个模块入口**同一行**（几何关系, 不是 class 名）
 *     ② 折叠态头部**不溢出**左栏
 *   「守卫全绿」只说明"现在的排布符合这条期望", 不说明"它能守住这个性质" ——
 *   把 CSS 改回竖排, 这条守卫必须红, 否则它可能只是在断言别的东西。
 *
 * 判据 (与 verify_ia_guards_catch_regressions.mjs 同款):
 *   1. 变异锚点必须**恰好命中一次**（命中 0 次 = 变异没生效 = 空跑）
 *   2. 必须变红 **且红的是预期的那条用例**（别的用例红不算数）
 *   3. 无论成败都要还原被改的文件（finally 兜底）
 *
 * ⚠️ 用 playwright 的 **JSON reporter** 判读, 不用人读输出做正则 ——
 *   ANSI 颜色码 + 格式漂移会让"其实红了"被解析成"没红"。
 *
 * 用法: cd frontend && node scripts/dev/probe_moduleswitch_layout_red.mjs
 */
import { readFileSync, writeFileSync, existsSync, mkdirSync, rmSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')
const CSS = join(ROOT, 'src', 'styles', 'shell.css')
const TMP_DIR = join(ROOT, 'node_modules', '.cache', 'vrstaff-layout-verify')
/**
 * ⚠️ playwright 的 `-g` 吃的是**正则**, 不是子串!
 *   守卫标题是 `⭐ 模块切换是**水平**排布（...）` ——
 *     · 直接把标题当 `-g` 参数 ⇒ `**` 在正则里是"重复前面" ⇒ 非法表达式;
 *     · 用子串 `水平排布` 也匹配不上 (标题里是 `水平**排布`)。
 *   ⇒ 用**正则安全且唯一**的片段 `模块切换是` 去筛。
 */
const EXPECTED_RE = '模块切换是'
const EXPECTED_TITLE = '模块切换是**水平**排布'

/** 变异: 把模块切换器改回竖排（= 用户要求改掉之前的形态） */
const MUTATION = {
  from: '.module-switch {\n  display: flex;\n  flex-direction: row;',
  to: '.module-switch {\n  display: flex;\n  flex-direction: column;',
}

function runSpec() {
  mkdirSync(TMP_DIR, { recursive: true })
  const outFile = join(TMP_DIR, `pw-${Date.now()}.json`)
  let exitCode = 0
  let raw = ''
  try {
    raw = execFileSync(
      process.execPath,
      [
        join(ROOT, 'node_modules', '@playwright', 'test', 'cli.js'),
        'test',
        'e2e/shell.spec.ts',
        '-g',
        EXPECTED_RE,
        '--reporter=json',
        '--workers=1',
      ],
      {
        cwd: ROOT,
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'pipe'],
        timeout: 600_000,
        env: { ...process.env, PLAYWRIGHT_JSON_OUTPUT_NAME: outFile },
      },
    )
  } catch (e) {
    exitCode = typeof e.status === 'number' ? e.status : 1
    raw = `${e.stdout ?? ''}\n${e.stderr ?? ''}`
  }
  if (!existsSync(outFile)) {
    return { ok: false, reason: 'playwright json 输出没生成 —— 工具坏了, 不是守卫没红', raw }
  }
  const json = JSON.parse(readFileSync(outFile, 'utf8'))
  rmSync(outFile, { force: true })

  // playwright 的 json reporter: 递归找 spec, 看标题与 ok
  const specs = []
  const walk = (node) => {
    if (!node || typeof node !== 'object') return
    if (Array.isArray(node)) {
      node.forEach(walk)
      return
    }
    if (node.title && typeof node.ok === 'boolean') specs.push(node)
    for (const v of Object.values(node)) walk(v)
  }
  walk(json)

  const target = specs.find((s) => (s.title ?? '').includes(EXPECTED_TITLE))
  const failed = specs.filter((s) => s.ok === false).map((s) => s.title)
  // ⭐ 一条用例都没跑到 ⇒ "没红"是**假象**（过滤没匹配上 / 用例名变了），
  //   必须把原始输出打出来 —— 否则"我的工具瞎了"与"守卫没红"长得一模一样。
  if (!specs.length) {
    return {
      ok: false,
      reason: `没有匹配到任何用例 (exit=${exitCode}) —— 多半是 -g 过滤没匹配上`,
      raw,
    }
  }
  return { ok: true, targetOk: target ? target.ok : null, failed, specs: specs.length, raw }
}

const original = readFileSync(CSS, 'utf8')
const hits = original.split(MUTATION.from).length - 1
if (hits !== 1) {
  console.log(`❌ 变异锚点命中 ${hits} 次(应为 1 次) —— CSS 已经变了, 先修锚点`)
  process.exit(1)
}

let allGood = true
try {
  writeFileSync(CSS, original.replace(MUTATION.from, MUTATION.to), 'utf8')
  console.log('▶ 已把 .module-switch 改回竖排, 期望「水平排布」那条守卫变红...')
  const r = runSpec()
  if (!r.ok) {
    console.log(`❌ ${r.reason}`)
    // ⭐ 失败时必须把原始输出尾部打出来 ——
    //   否则"我的工具瞎了"(过滤没匹配上) 与 "守卫没红" 长得一模一样, 只能靠猜。
    if (r.raw) console.log('--- 原始输出尾部 ---\n' + String(r.raw).slice(-1500))
    allGood = false
  } else if (r.targetOk === false) {
    console.log(`✅ 守卫真的红了 —— 变红的用例: ${r.failed.join(' / ')}`)
  } else {
    console.log(
      `❌ 守卫没有红 (targetOk=${r.targetOk}, 变红集合=${JSON.stringify(r.failed)}) —— 它没守住"水平排布"`,
    )
    allGood = false
  }
} finally {
  writeFileSync(CSS, original, 'utf8')
}

console.log('▶ 已还原, 期望守卫重新全绿...')
const g = runSpec()
if (!g.ok) {
  console.log(`❌ ${g.reason}`)
  if (g.raw) console.log('--- 原始输出尾部 ---\n' + String(g.raw).slice(-1500))
  allGood = false
} else if (g.targetOk === true) {
  console.log('✅ 还原后全绿 —— 变异/还原闭环成立')
} else {
  console.log(`❌ 还原后仍然红 —— 还原没成功`)
  allGood = false
}

console.log(allGood ? '\n全部自证通过。' : '\n自证不成立 —— 这条守卫是无效的。')
process.exit(allGood ? 0 : 1)
