/**
 * ============================================================
 * typecheckScope.test.ts — 8-J 守卫：用例目录**必须**在类型检查范围内
 * ============================================================
 *
 * 背景（2026-10-30 批次 8-J）：
 *   根 `tsconfig.json` 的 include 只有 `["src"]`
 *   ⇒ `e2e/`（30 个 .ts）+ `tests/`（67 个 .ts/.tsx）**从无类型检查**
 *   ⇒ 用例里把 API 用错、把字段名拼错、把 mock 的形状搞错 —— **没有任何东西会报错**
 *   ⇒ 实测当场揪出 **23 条**类型错误，其中 7 处是
 *     `expect.poll(fn, {…}, '失败消息')` 的**第三个参数被静默丢弃**
 *     （Playwright 的 poll 只收 2 个参数 ⇒ 那条失败消息从来没见过人）。
 *
 * ⭐⭐ 这条守卫守的是**「覆盖真的在」**，不是「配置文件长这样」：
 *   它用 **TypeScript 自己的配置解析器**（`parseJsonConfigFileContent`）
 *   把 `tsconfig.tests.json` 解成**真实文件列表**，再断言 e2e / tests 的文件在里面。
 *   ⇒ 手写一份"include 应该有 e2e"的字符串断言，只能证明**文本**没变，
 *     证明不了**编译器真的会把这些文件拉进程序**。
 *   ⇒ 这里用的是 TS 官方的解析路径 ⇒ 不是"断言自己"。
 *
 * ⭐ 为什么还要钉 CI 与 package.json：
 *   配置对了但 CI 没跑 ⇒ 覆盖等于零（而这正是本批修的那个洞）。
 *   ⇒ 三处一起钉：**配置**（覆盖）+ **脚本**（入口）+ **CI**（强制）。
 */

import { describe, it, expect } from 'vitest'
import { readFileSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import ts from 'typescript'

const ROOT = join(__dirname, '..')
const REPO = join(ROOT, '..')
const TESTS_TSCONFIG = join(ROOT, 'tsconfig.tests.json')
const SRC_TSCONFIG = join(ROOT, 'tsconfig.json')
const PKG_PATH = join(ROOT, 'package.json')
const CI_YML = join(REPO, '.github', 'workflows', 'ci.yml')

/** 用 TS 自己的解析器把配置解成**真实的文件列表**。 */
function resolveConfig(configPath: string): {
  fileNames: string[]
  errors: string[]
} {
  const read = ts.readConfigFile(configPath, ts.sys.readFile)
  if (read.error) {
    const msg = ts.flattenDiagnosticMessageText(read.error.messageText, '\n')
    return { fileNames: [], errors: [msg] }
  }
  const parsed = ts.parseJsonConfigFileContent(read.config, ts.sys, join(configPath, '..'))
  return {
    fileNames: parsed.fileNames.map((f) => f.replace(/\\/g, '/')),
    errors: parsed.errors.map((e) => ts.flattenDiagnosticMessageText(e.messageText, '\n')),
  }
}

describe('⭐⭐ 用例目录的类型检查覆盖 (8-J)', () => {
  it('⭐⭐⭐ tsconfig.tests.json 真的把 e2e/ 与 tests/ 拉进了编译程序', () => {
    expect(existsSync(TESTS_TSCONFIG), 'tsconfig.tests.json 不存在 ⇒ 用例目录仍然没有类型检查').toBe(true)
    const { fileNames, errors } = resolveConfig(TESTS_TSCONFIG)
    expect(errors, `配置本身有解析错误:\n${errors.join('\n')}`).toEqual([])

    // ⭐ 判据落在**真实文件列表**上 —— 不是"include 字段里写着 e2e"。
    const e2eFiles = fileNames.filter((f) => f.includes('/frontend/e2e/'))
    const testFiles = fileNames.filter((f) => f.includes('/frontend/tests/'))
    expect(
      e2eFiles.length,
      'e2e/ 一个文件都没进编译程序 ⇒ 浏览器级用例从无类型检查',
    ).toBeGreaterThan(0)
    expect(
      testFiles.length,
      'tests/ 一个文件都没进编译程序 ⇒ 前端单测从无类型检查',
    ).toBeGreaterThan(0)
  })

  it('⭐⭐ 构建/测试配置文件也在检查范围内(它们是测试基建的一部分)', () => {
    const { fileNames } = resolveConfig(TESTS_TSCONFIG)
    for (const cfg of ['playwright.config.ts', 'vitest.config.ts', 'vite.config.ts']) {
      expect(
        fileNames.some((f) => f.endsWith(`/frontend/${cfg}`)),
        `${cfg} 没进编译程序`,
      ).toBe(true)
    }
  })

  it('⭐⭐ 根 tsconfig **不许**把 e2e/tests 塞进去', () => {
    // 理由: `npm run build` 走的是根 tsconfig ⇒ 把用例塞进去等于
    // 让**构建**依赖用例代码的类型正确 ⇒ 构建不该被测试拖住。
    const { fileNames } = resolveConfig(SRC_TSCONFIG)
    expect(
      fileNames.some((f) => f.includes('/frontend/e2e/') || f.includes('/frontend/tests/')),
      '根 tsconfig 把用例目录纳进来了 ⇒ 构建会被测试代码拖住(应拆成两个 tsconfig)',
    ).toBe(false)
  })

  it('⭐⭐⭐ package.json 有 typecheck:tests 入口(否则没人跑得起来)', () => {
    const pkg = JSON.parse(readFileSync(PKG_PATH, 'utf8'))
    const scripts = pkg.scripts ?? {}
    expect(
      scripts['typecheck:tests'],
      'package.json 缺 typecheck:tests 脚本 ⇒ 用例的类型检查没有入口',
    ).toContain('tsconfig.tests.json')
    expect(
      scripts['typecheck'],
      'package.json 缺 typecheck 聚合脚本 ⇒ CI/本地都只能手敲两条命令',
    ).toContain('typecheck:tests')
  })

  it('⭐⭐⭐ CI 真的跑它(配置对了但 CI 不跑 ⇒ 覆盖等于零)', () => {
    const ci = readFileSync(CI_YML, 'utf8')
    // ⭐⭐ 必须看**实际执行的命令行**, 不能 grep 整个文件 ——
    //   ci.yml 里我写了说明注释(里面也含 "tsconfig.tests.json") ⇒
    //   纯 grep 会在**命令已经被改坏**时照样绿(探针实测: 换掉真命令后守卫没红)。
    //   ⇒ 只认**非注释行**里那条真正被 `run:` 执行的命令。
    const executed = ci
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line.length > 0 && !line.startsWith('#'))
    const runsIt = executed.some((line) => line.includes('tsconfig.tests.json'))
    expect(
      runsIt,
      'ci.yml 的**可执行行**里没有 tsconfig.tests.json ⇒ 这条类型检查**不在 CI 上执行** ⇒ 覆盖等于零',
    ).toBe(true)
  })
})
