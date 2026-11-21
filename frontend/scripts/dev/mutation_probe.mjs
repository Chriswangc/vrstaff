/**
 * _mutation-probe.mjs — 变异探针: 改坏关键声明 ⇒ 哪条守卫红了
 *
 * 做法: 对每个守卫做一次**真实的**改动(改代码, 不是改断言),
 *       跑对应的测试文件, 记下红了哪几条, 然后**还原**。
 *
 * 用法: node _mutation-probe.mjs
 */
import { execSync } from 'node:child_process'
import { readFileSync, writeFileSync, existsSync, unlinkSync } from 'node:fs'
import { join } from 'node:path'

const ROOT = process.cwd()
const FRONTEND = ROOT

function abs(p) {
  return join(FRONTEND, p)
}

/** 读 → 改 → 写 */
function patch(file, fn) {
  const p = abs(file)
  const before = readFileSync(p, 'utf8')
  const after = fn(before)
  if (after === before) throw new Error(`变异没有生效: ${file}`)
  writeFileSync(p, after, 'utf8')
  return () => writeFileSync(p, before, 'utf8')
}

const PROBES = [
  {
    name: 'F-13-b 死 token 守卫 · 造一个死 token',
    file: 'src/styles/tokens.css',
    mutate: (t) => t.replace('  color-scheme: light;', '  --probe-dead-token: 1px;\n  color-scheme: light;'),
    tests: ['tests/deadTokenGuard.test.ts'],
  },
  {
    name: 'F-13-b 死 token 守卫 · 复活一个已删的 token',
    file: 'src/styles/tokens.css',
    mutate: (t) => t.replace('  color-scheme: light;', '  --card-padding: 20px;\n  color-scheme: light;'),
    tests: ['tests/deadTokenGuard.test.ts', 'tests/themeTokens.test.ts'],
  },
  {
    name: 'F-13-d CSS 文件语义守卫 · 把 .cost-* 放回 admin.css',
    file: 'src/styles/views/admin.css',
    mutate: (t) => t + '\n.cost-probe-x\n{\n  color: var(--text-primary);\n}\n',
    tests: ['tests/cssFileSemantics.test.ts'],
  },
  {
    name: 'F-13-c 孤儿类名守卫 · 组件里加一个没有规则的类名',
    file: 'src/components/ChatWindow.tsx',
    mutate: (t) => t.replace('className="chat-actions-bar"', 'className="chat-actions-bar probe-orphan-class"'),
    tests: ['tests/orphanClassGuard.test.ts'],
  },
  {
    name: 'F-13-a 内联样式预算 · 塞 70 处内联样式',
    file: 'src/components/_probe.tsx',
    create: () =>
      Array.from({ length: 70 }, (_, i) => `export const P${i} = () => <div style={{ marginTop: ${i} }} />`)
        .join('\n') + '\n',
    tests: ['tests/inlineStyleBudget.test.ts'],
  },
  {
    name: 'F-13-a 内联样式预算 · 撤掉"归属类名"例外登记',
    file: 'tests/inlineStyleBudget.test.ts',
    mutate: (t) => t.replace(/const EXCEPTIONS: Record<string, string> = \{[\s\S]*?\n\}/, 'const EXCEPTIONS: Record<string, string> = {}'),
    tests: ['tests/inlineStyleBudget.test.ts'],
  },
  {
    name: '设计 P1-2 守卫 · 把场景的 transform 拆掉',
    file: 'src/styles/office.css',
    mutate: (t) => t.replace('transform: scale(var(--office-fit-scale, 1));', 'transform: none;'),
    tests: ['tests/uxv5DesignItems.test.ts'],
  },
  {
    name: '设计 P1-2 守卫 · 把场景的占位高度拆掉',
    file: 'src/styles/office.css',
    mutate: (t) => t.replace('height: var(--office-fit-h, auto);', 'height: auto;'),
    tests: ['tests/uxv5DesignItems.test.ts'],
  },
  {
    name: '设计 P1-15 守卫 · 把容器查询拆掉',
    file: 'src/styles/views/chat.css',
    mutate: (t) => t.replace('container-type: inline-size;', 'container-type: normal;'),
    tests: ['tests/uxv5DesignItems.test.ts'],
  },
  {
    name: '设计 P1-15 守卫 · 让三块的内边距不同值',
    file: 'src/styles/views/chat.css',
    mutate: (t) =>
      t.replace(
        '@container chat (max-width: 560px) {\n  .chat-empty-welcome {\n    padding-left: var(--space-4);',
        '@container chat (max-width: 560px) {\n  .chat-empty-welcome {\n    padding-left: var(--space-3);',
      ),
    tests: ['tests/uxv5DesignItems.test.ts'],
  },
  {
    name: 'P2-1 改名守卫 · 把旧类名放回组件',
    file: 'src/components/ChatWindow.tsx',
    mutate: (t) =>
      t.replace(
        'className="chat-actions-bar"',
        'className="chat-actions-bar chat-block--d-flex-ai-center-g-4-mt-12-pt-10-bdt-1px-solid-v-1wqz9p"',
      ),
    tests: ['tests/snapshotClassRename.test.ts'],
  },
  {
    name: 'P2-1 改名守卫 · 新增一个快照类名(存量不许涨)',
    file: 'src/styles/views/chat.css',
    mutate: (t) => t + '\n.probe-snap--d-flex-ai-center\n{\n  display: flex;\n}\n',
    tests: ['tests/snapshotClassRename.test.ts'],
  },
  {
    name: 'P3 改名守卫 · 把旧类名放回组件 (chief-row-gtc)',
    file: 'src/components/ChiefHome.tsx',
    mutate: (t) =>
      t.replace(
        'className="employees-chief-grid-row"',
        'className="chief-row-gtc--d-flex-fw-wrap-g-space-3"',
      ),
    tests: ['tests/snapshotClassRename.test.ts'],
  },
  {
    name: 'P3 改名守卫 · e2e 用**前缀选择器**指向已改名的类 (真实事故那一条)',
    file: 'e2e/uxv4Layout.spec.ts',
    mutate: (t) => t.replace(".employees-chief-grid-row", ".chief-row-gtc"),
    tests: ['tests/snapshotClassRename.test.ts'],
  },
  {
    name: 'P3 改名守卫 · 新类名在样式层没有规则 (改名只改了一半)',
    file: 'src/styles/views/employees.css',
    mutate: (t) => t.replace('.employees-chief-grid-row', '.employees-chief-grid-row-x'),
    tests: ['tests/snapshotClassRename.test.ts'],
  },
  {
    name: '行高刻度守卫 · 加一处 line-height: 1.3 字面量',
    file: 'src/styles/views/chat.css',
    mutate: (t) => t.replace('.chat-actions-bar\n{', '.chat-actions-bar\n{\n  line-height: 1.3;'),
    tests: ['tests/fontLadder.test.ts'],
  },
  {
    name: '死规则守卫 · 撤掉 antd 图标类名的豁免',
    file: 'tests/deadCssClassGuard.test.ts',
    mutate: (t) =>
      t.replace(
        "return name.startsWith('ant-') || name === 'anticon'",
        "return name.startsWith('ant-')",
      ),
    tests: ['tests/deadCssClassGuard.test.ts'],
  },
  {
    name: '输入框固定守卫 · 把 flex-shrink:0 拆掉',
    file: 'src/styles/views/chat.css',
    mutate: (t) => t.replace('.chat-composer\n{\n  flex-shrink: 0;', '.chat-composer\n{'),
    tests: ['tests/chatInputFixed.test.ts'],
  },
  {
    name: 'cssRule helper · 把 flex-direction 挪进 @container 块',
    file: 'src/styles/views/chat.css',
    mutate: (t) =>
      t
        .replace('  display: flex;\n  flex-direction: column;\n  min-height: 0;\n  /* ⭐⭐', '  display: flex;\n  min-height: 0;\n  /* ⭐⭐')
        .replace('@container chat (max-width: 560px) {', '@container chat (max-width: 560px) {\n  .chat-block-h--h-full-d-flex-fd-col-mh-0 {\n    flex-direction: column;\n  }'),
    tests: ['tests/chatInputFixed.test.ts'],
  },
  // ─────────── UX-v7 · c 类类名改名 (设计 §5 P2-1 收尾批) ───────────
  {
    name: 'UX-v7 改名守卫 · 把一个**新名**改回旧名 (改名只改了一半)',
    file: 'src/components/CodePane.tsx',
    mutate: (t) =>
      t.replace(
        'className="admin-code-line-number"',
        'className="code-box code-box--op-0d4-us-none-mw-28-ta-right"',
      ),
    tests: ['tests/uxv7ClassNameGuard.test.ts'],
  },
  {
    name: 'UX-v7 改名守卫 · 样式层又长出一条机器串 (存量白名单)',
    file: 'src/styles/views/admin.css',
    mutate: (t) => t + '\n.probe-v7--d-flex-ai-center-g-8\n{\n  display: flex;\n}\n',
    tests: ['tests/uxv7ClassNameGuard.test.ts'],
  },
  {
    name: 'UX-v7 改名守卫 · 新名在样式层没有规则 (CSS 没跟着改)',
    file: 'src/styles/views/admin.css',
    mutate: (t) => t.replace('.admin-code-line-number', '.admin-code-line-number-x'),
    tests: ['tests/uxv7ClassNameGuard.test.ts'],
  },
  {
    name: 'UX-v7 改名守卫 · e2e 用**前缀选择器**指向已改名的类 (2026-11-20 真实事故那一条)',
    file: 'e2e/uxv4Layout.spec.ts',
    mutate: (t) => t.replace(".employees-chief-grid-row", ".chat-block-fx"),
    tests: ['tests/uxv7ClassNameGuard.test.ts'],
  },
  {
    name: 'UX-v7 改名守卫 · 组件里把摘掉的**基类**放回去 (有类名无规则)',
    file: 'src/components/CodePane.tsx',
    mutate: (t) =>
      t.replace(
        'className="admin-code-line-number"',
        'className="code-box admin-code-line-number"',
      ),
    tests: ['tests/uxv7ClassNameGuard.test.ts'],
  },
  {
    name: 'UX-v7 改名守卫 · 断言里用已摘掉的基类做选择器 (永远匹配不到)',
    file: 'tests/uxv4DesignItems.test.ts',
    mutate: (t) =>
      t.replace(
        "code.indexOf('className=\"workforce-orch-toolbar\"')",
        "code.indexOf('className=\"orch-block-ai ')",
      ),
    tests: ['tests/uxv7ClassNameGuard.test.ts'],
  },
]

const results = []
for (const probe of PROBES) {
  let restore = null
  let created = null
  try {
    if (probe.create) {
      const p = abs(probe.file)
      if (existsSync(p)) throw new Error('探针文件已存在')
      writeFileSync(p, probe.create(), 'utf8')
      created = p
    } else {
      restore = patch(probe.file, probe.mutate)
    }
  } catch (e) {
    results.push({ name: probe.name, ok: false, detail: '变异失败: ' + e.message })
    continue
  }

  let out = ''
  let failed = 0
  try {
    out = execSync(`npx vitest run ${probe.tests.join(' ')}`, {
      cwd: FRONTEND,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    })
  } catch (e) {
    out = (e.stdout || '') + (e.stderr || '')
    failed = 1
  }

  const red = []
  for (const line of out.split(/\r?\n/)) {
    const m = /\u00d7\s+(.+?)\s*$/.exec(line.replace(/\u001b\[[0-9;]*m/g, ''))
    if (m) red.push(m[1].trim())
  }
  const summary = /Tests\s+(.+?)\s*$/.exec(out.replace(/\u001b\[[0-9;]*m/g, '').split(/\r?\n/).filter((l) => /Tests\s/.test(l)).pop() || '')

  results.push({
    name: probe.name,
    ok: failed === 1 && red.length > 0,
    detail: red.length ? red.join(' | ') : (failed === 1 ? '(红了但没抓到用例名)' : '(没红!)'),
  })

  if (restore) restore()
  if (created) unlinkSync(created)
  console.log(`${failed === 1 && red.length ? '🔴' : '⚪'} ${probe.name} ⇒ ${red.length ? red.join(' | ') : '没红'}`)
}

console.log('\n=== 汇总 ===')
let okCount = 0
for (const r of results) {
  console.log(`${r.ok ? '✅' : '❌'} ${r.name}`)
  console.log(`    ${r.detail}`)
  if (r.ok) okCount += 1
}
console.log(`\n探针 ${results.length} 条, 能红 ${okCount} 条`)
