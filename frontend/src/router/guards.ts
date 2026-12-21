/**
 * router/guards.ts — 路由重定向的纯规则
 *
 * 登录回跳只接受站内绝对路径；权限不足统一回落地页。
 */

import { viewPath, LANDING_VIEW } from '../views'

/** 落地路径；S2 工作台交付后只需改 views.ts 的 LANDING_VIEW。 */
export function landingPath(): string {
  return viewPath(LANDING_VIEW)
}

/**
 * 接收 `?redirect=` 的原始值，只放行单斜杠开头的站内路径。
 * `//evil.example`、带协议的绝对 URL 与 `/login` 自身都拒绝，避免开放重定向或循环。
 *
 * ⭐ 2026-12-21 评审修复: 反斜杠与控制字符会被 URL 解析器归一成协议相对地址
 *   (`/\evil.example` → `http://evil.example/`)，必须一并拒绝。
 */
export function safeRedirect(raw: string | null | undefined): string | null {
  if (!raw || !raw.startsWith('/') || raw.startsWith('//')) return null
  if (/[\\\u0000-\u001f\u007f]/.test(raw)) return null
  if (raw === '/login' || raw.startsWith('/login?') || raw === '/login/') return null
  return raw
}

/** 未登录时构造 `/login?redirect=…`。 */
export function loginPath(from: string): string {
  return `/login?redirect=${encodeURIComponent(from || '/')}`
}

/** 登录成功后：优先回到安全的站内目标，否则去落地页。 */
export function postLoginTarget(search: string): string {
  return safeRedirect(new URLSearchParams(search).get('redirect')) ?? landingPath()
}

/** 引用来源跳转：页面落到文档资料库，全局抽屉打开指定文档。 */
export function documentTarget(docId: string) {
  return { path: viewPath('docs'), drawer: 'document' as const, payload: { docId } }
}
