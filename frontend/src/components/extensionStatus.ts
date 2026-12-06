/**
 * ============================================================
 * 拓展页「状态」与「风险档」列的渲染映射 (纯函数)
 * ============================================================
 *
 * ⭐ 为什么单独抽出来:
 *   这段映射如果写在 ExtensionManager.tsx 里, 就只能靠"渲染整个 antd 表格
 *   + mock 后端"来测, 成本高且脆 —— 而它恰恰是本项目里**最容易说谎**的一处:
 *   过去只有两档('active' → 「运行中」, 其他 → 「错误」), 而后端把 status
 *   在启动期写死成 'active', 于是:
 *     - WeKnora 服务根本连不上(实测 health_check()=False)→ 显示「运行中」
 *     - 内置 MCP server 的脚本路径错了/子进程起不来 → 同样「运行中」
 *   界面对着用户说"它在跑", 而真相是"没人知道它在不在跑"。
 *
 *   纯函数化之后, "没测过活就不许说它好"这条不变量可以被**穷举**:
 *   四档状态各一条断言, 少一档或把 unknown 映成"运行中"都会红。
 *
 * ⭐ 切片 2 · 2d: 写接口下线 ⇒ 不再有「已禁用」那一档（没有启停开关
 *   能产生它）⇒ 词汇表只剩四档。
 */

import { EXTENSION_STATUS, type ExtensionItem } from '../api/extensions'

export interface StatusPresentation {
  /** 状态列上显示的字 */
  label: string
  /** 语义色 token(交给 SemanticTag, 不许往 antd Tag 的 color prop 塞 var()) */
  tone: string
  /** 是否属于"坏"的状态(坏 = danger, 其余都不是) */
  isError: boolean
  /** tooltip: 解释这个状态是怎么来的 */
  hint: string
}

/**
 * 状态 → 呈现。
 *
 * ⚠️ 'unknown' 的文案是「未检测」, **不是**「运行中」:
 *   没探过活就说它好, 那是假绿 —— 界面上"看起来正常"比"明确说不知道"
 *   危险得多(用户会以为它一直在正常工作)。
 */
export function presentExtensionStatus(ext: ExtensionItem): StatusPresentation {
  const detail = (ext.status_detail || '').trim()
  const probedAt = (ext.probed_at || '').trim()

  switch (ext.status) {
    case EXTENSION_STATUS.active:
      return {
        label: '运行中',
        tone: 'var(--success)',
        isError: false,
        hint: detail || (probedAt ? `上次检测于 ${probedAt}` : '检测通过'),
      }
    case EXTENSION_STATUS.error:
      return {
        label: '错误',
        tone: 'var(--danger)',
        isError: true,
        hint: detail || '检测失败, 详见检测结果',
      }
    case EXTENSION_STATUS.unavailable:
      return {
        label: '不可用',
        tone: 'var(--warning)',
        isError: false,
        hint: detail || '包里的声明不成立, 这个 server 用不了',
      }
    case EXTENSION_STATUS.unknown:
    default:
      // ⭐ 未知状态一律落到"未检测", 绝不落到"运行中" ——
      //   后端将来加一档状态时, 前端最坏是显示"未检测"(诚实),
      //   而不是显示"运行中"(说谎)。这是**故意的保守默认**。
      return {
        label: '未检测',
        tone: 'var(--text-tertiary)',
        isError: false,
        hint: detail || '尚未检测过, 点「检测」可检测连通性与可用工具',
      }
  }
}

/** 风险档 → 人话（一句话说明这个档意味着什么）。 */
export const EXTENSION_RISK_HINTS: Record<string, string> = {
  READ: '只读, 不改任何数据',
  WRITE: '可逆写, 自动执行并留审计',
  EXTERNAL: '对外副作用, 需审批',
  DESTRUCTIVE: '破坏性操作, 每条都要人工审批',
}

export function presentExtensionRisk(risk: string): { label: string; hint: string } {
  const key = (risk || '').trim().toUpperCase()
  return {
    label: key || '未知',
    hint: EXTENSION_RISK_HINTS[key] || '未知的风险档',
  }
}
