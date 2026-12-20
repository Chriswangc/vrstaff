/** M10 守卫：知识与系统管理页面必须使用页面模板原语。 */

import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const ROOT = join(__dirname, '..', 'src', 'components')

const REQUIRED: Record<string, string[]> = {
  'pages/OntologyContractPage.tsx': ['PageContainer', 'AppPageHeader', 'Panel', 'DataTable', 'StatusTag'],
  'pages/AlignmentsPage.tsx': ['PageContainer', 'AppPageHeader', 'Panel', 'DataTable', 'StatusTag'],
  'pages/MechanismPage.tsx': ['PageContainer', 'AppPageHeader', 'Panel', 'DataTable', 'StatusTag'],
  'pages/DraftImportPage.tsx': ['PageContainer', 'AppPageHeader', 'Panel', 'DataTable', 'StatusTag'],
  'pages/KnowledgeGraphPage.tsx': ['PageContainer', 'AppPageHeader', 'Panel'],
  'pages/AdminPage.tsx': ['PageContainer', 'AppPageHeader'],
  'pages/RoleDetailPage.tsx': ['PageContainer', 'AppPageHeader', 'Panel', 'DataTable'],
  'pages/OrchestrationPage.tsx': ['PageContainer', 'AppPageHeader', 'PageToolbar', 'Panel', 'DataTable'],
  'pages/ObservabilityPage.tsx': ['PageContainer', 'AppPageHeader', 'PageToolbar', 'Panel', 'DataTable', 'SearchInput'],
  'UserManager.tsx': ['Panel', 'PageToolbar', 'SearchInput', 'DataTable', 'Pagination', 'FormDialog', 'FormGrid'],
  'TeamManager.tsx': ['Panel', 'PageToolbar', 'SearchInput', 'DataTable', 'Pagination', 'FormDialog', 'FormGrid'],
  'RoleManager.tsx': ['Panel', 'PageToolbar', 'SearchInput', 'DataTable', 'Pagination', 'FormDialog', 'FormGrid'],
  'SettingsPage.tsx': ['PageContainer', 'AppPageHeader', 'Panel'],
  'ExtensionManager.tsx': ['PageContainer', 'AppPageHeader', 'Panel', 'DataTable', 'StatusTag'],
  'WorkforceView.tsx': ['DataTable', 'FormDialog'],
  'AuditLedgerPanel.tsx': ['DataTable', 'PageToolbar', 'Pagination', 'StatusTag'],
  'RecentRunsPanel.tsx': ['DataTable'],
  'LlmCostPanel.tsx': ['DataTable'],
}

function stripComments(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
}

describe('M10 · 知识与系统管理模板落地', () => {
  it.each(Object.entries(REQUIRED))('%s 使用声明的模板原语且不手写 Table/Modal', (file, names) => {
    const source = stripComments(readFileSync(join(ROOT, file), 'utf-8'))
    const importMatch = source.match(/import\s*\{([^{}]*)\}\s*from\s*['"][^'"]*ui['"]/)
    expect(importMatch, `${file} 没有从 components/ui 导入模板原语`).toBeTruthy()
    const imported = importMatch![1].replace(/type\s+\w+/g, '').split(',').map((name) => name.trim())
    for (const name of names) {
      expect(imported, `${file} 缺少模板原语 ${name}`).toContain(name)
      expect(source, `${file} 导入了 ${name} 却没有渲染它`).toContain(`<${name}`)
    }
    expect(source, `${file} 仍然手写 antd Table`).not.toMatch(/<Table\b/)
    expect(source, `${file} 仍然手写 antd Modal`).not.toMatch(/<Modal\b/)
  })
})
