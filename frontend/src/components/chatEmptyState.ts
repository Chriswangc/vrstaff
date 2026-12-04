/**
 * ============================================================
 * 对话空态: 通用领域文案 vs 员工岗位职责 (纯函数)
 * ============================================================
 *
 * ⭐ 为什么单独抽出来:
 *   这段判定如果写在 ChatWindow 里, 就只能靠"渲染整个 antd 组件树 +
 *   mock XStream"来测, 成本高且脆; 更糟的是它曾经**根本没有测试** ——
 *   打开「财务专员」的对话框, 欢迎语写着"知识查询 · 业务流程 ·
 *   故障排查", 推荐词是"支付网关有哪些核心功能?"。与用户报的
 *   "问财务专员能干什么, 她答我是企业内部知识库助手" 是同一个形态:
 *   通用人设盖住了岗位身份。纯函数化之后, 这类漏网可以直接被穷举。
 */

import type { EmployeeItem } from '../api/tasks'

export interface EmptyWelcome {
  title: string
  description: string
}

export interface EmptySuggestion {
  key: string
  /** 员工推荐词来自 duties(静态职责), 没有 intent 语义; 领域推荐词有 */
  intent: string
  label: string
}

export interface EmptyState {
  welcome: EmptyWelcome | null
  suggestions: EmptySuggestion[]
  /** 界面据此决定"我是谁"文案: 员工模式不做"企业内部助手"那套自称 */
  fromEmployee: boolean
}

/**
 * @param employee 当前对话绑定的员工; undefined = 通用问答
 * @param domainWelcome / domainSuggestions 后端 DomainProfile 下发的领域文案
 */
export function resolveEmptyState(
  employee: EmployeeItem | undefined,
  domainWelcome: EmptyWelcome | null,
  domainSuggestions: EmptySuggestion[],
): EmptyState {
  if (!employee) {
    return { welcome: domainWelcome, suggestions: domainSuggestions, fromEmployee: false }
  }
  return {
    welcome: {
      title: employee.display_name,
      // ⚠️ description 为空时回落 title, 再空才回落一句岗位提示 ——
      //   宁可给个弱的占位, 也不要退回 IT 域文案(那才是真正的错)。
      description: employee.description || employee.title || '这位同事还没有填写岗位职责。',
    },
    // duties 缺失/为空时**留空数组**而不是回落领域推荐词: 在员工对话框里
    // 摆 IT 域的推荐词, 比什么都不摆更糟 —— 用户会以为这位员工管这些。
    suggestions: (employee.duties ?? []).map((label, i) => ({
      key: `duty-${i}`,
      intent: 'duty',
      label,
    })),
    fromEmployee: true,
  }
}
