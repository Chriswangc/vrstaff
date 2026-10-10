/**
 * api/profile.ts — 领域展示文案（空态欢迎语 + 快捷推荐词）
 *
 * ⭐ 为什么这些文案来自后端而不是本地常量:
 *   它们是**领域文案**。写死在前端的话, 换域之后界面上还在用旧领域的措辞
 *   说旧领域的话 —— 而且没有任何报错（接口 200, 页面正常, 只是内容不对）。
 *   这与"意图中文名"当初被判为前端第二真相源是同一类问题。
 *
 * 数据来自 DomainProfile（backend/app/domain/），经 GET /api/profile 下发。
 * 本文件**不得**加任何兜底常量：取不到就是不显示（D6）。
 */
import { request } from './client'

export interface ProfileWelcome {
  title: string
  description: string
}

export interface ProfileSuggestion {
  /** 稳定 key（= intent id），同时用作 React 列表 key */
  key: string
  /** 该推荐会命中哪个意图 —— 便于排查"为什么这条没答好" */
  intent: string
  /** 点击后原样作为用户消息发出 */
  label: string
}

export interface DomainView {
  welcome: ProfileWelcome
  suggestions: ProfileSuggestion[]
}

// ⚠️ 这里**不能**写 '/api/profile': request() 已经在前面拼了 BASE_URL('/api'),
//   写成带前缀的形式会得到 '/api/api/profile' → 404。
//   症状极隐蔽: 空态欢迎语与快捷推荐词取不到, store 静默保持 null,
//   界面只是"欢迎语没了", 控制台一条错误都没有 —— 而本文件顶部的注释
//   恰好写着"取不到就是不显示(D6)", 于是这个 404 看起来像是**设计如此**。
//   D6 说的是"不写本地兜底常量", 不是"接受接口 404"。
export const fetchProfile = () => request<DomainView>('/profile')
