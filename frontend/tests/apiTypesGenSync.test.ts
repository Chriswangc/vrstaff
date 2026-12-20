/** M02：openapi-typescript 生成物必须与 frontend/openapi.json 同步。 */

import { describe, it, expect } from 'vitest'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const FRONTEND = join(__dirname, '..')
const OPENAPI = join(FRONTEND, 'openapi.json')
const GENERATED = join(FRONTEND, 'src', 'api', 'types.gen.ts')
const BIN = join(FRONTEND, 'node_modules', '.bin', 'openapi-typescript')

describe('OpenAPI 类型生成守卫', () => {
  it('生成物与 openapi.json 重新生成的结果逐字一致', () => {
    const dir = mkdtempSync(join(tmpdir(), 'vrstaff-openapi-'))
    const out = join(dir, 'types.gen.ts')
    try {
      execFileSync(BIN, [OPENAPI, '-o', out], { cwd: FRONTEND, stdio: 'pipe' })
      expect(readFileSync(GENERATED, 'utf8')).toBe(readFileSync(out, 'utf8'))
    } finally {
      rmSync(dir, { recursive: true, force: true })
    }
  })

  it('生成物覆盖 DocCRM 新接口', () => {
    const text = readFileSync(GENERATED, 'utf8')
    expect(text).toContain('"/api/workspace"')
    expect(text).toContain('"/api/crm/customers"')
    expect(text).toContain('"/api/finance/quotes"')
  })
})
