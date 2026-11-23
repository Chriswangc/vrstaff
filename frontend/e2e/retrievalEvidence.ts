/**
 * ============================================================
 * retrievalEvidence.ts — 检索证据态注入点契约 + 弱证据文案锚点
 * ============================================================
 *
 * 为什么要有这个文件（2026-11-23 · 追加批次「HITL 健康态反证」）:
 *   「检索**健康** ⇒ 回答里**不**出现『语义检索不可用』」这条浏览器级反证，
 *   前提是**能控制这一轮的检索证据态**。隔离 E2E 后端**不挂嵌入模型**
 *   （那是 E2E 环境的设计，见 globalSetup.ts::MODELS_RAM_BUDGET_MB 的注释）
 *   ⇒ 语义向量路恒故障 ⇒ 「健康态」在本机**根本造不出来**
 *   ⇒ 只能靠后端的**注入点**（技术总监已批准后端实现，契约 2026-11-23 定稿）。
 *
 * ⭐⭐ 为什么契约只落在**这一个文件**:
 *   注入点的变量名 / 取值 / 请求头名是**后端定义的契约** ⇒ 只能有一个落点，
 *   否则「改了后端忘了改 e2e」会静默变成假绿（注入不生效 ⇒ 检索仍是半残 ⇒
 *   反证用例照样绿，但它验的根本不是健康态）。
 *   ⇒ 用例本体（hitl.spec.ts）与 globalSetup 的环境变量透传都从这里取。
 *
 * ────────────────────────────────────────────────────────────
 * 注入点契约（2026-11-23 定稿 · 逐字照抄，不许改）
 * ────────────────────────────────────────────────────────────
 *
 * | 项 | 值 | 语义 |
 * |---|---|---|
 * | 环境变量（进程级开关） | `E2E_RETRIEVAL_EVIDENCE` | 设成 `healthy`/`none`/`unreliable` ⇒ **整个后端进程**强制该档位；设成 `request` ⇒ 打开**请求级**通道（此时才读请求头）；不设 / 非法值 ⇒ 注入关闭 |
 * | 请求头（请求级通道下） | `X-E2E-Retrieval-Evidence` | 取值 `healthy`/`none`/`unreliable` ⇒ 只改写**这一条请求**的检索证据态 |
 *
 * ⚠️⚠️ **跑批前置条件**（不做这件事 ⇒ 健康态反证用例会**红**，且红得有名有姓）:
 *   跑批前在 shell 里设 `E2E_RETRIEVAL_EVIDENCE=request`
 *   ⇒ 请求级通道打开 ⇒ 别的用例**不带**这个头 ⇒ 仍走真实判定（反向守卫，见
 *   hitl.spec.ts 的「健康态反证」用例注释）；只有健康态反证那条请求带这个头。
 *   ⇒ 原因: 通道没开时后端**完全不看**这个头 ⇒ 那一轮仍是「半残」⇒
 *   回答里必然带「语义检索不可用」⇒ 用例红 —— 这正是它在抓的缺陷，不是误报。
 */

import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'

/**
 * ⭐⭐⭐ 弱证据说明文案的稳定锚点（**两个用例共用一份** ⇒ 不许各抄一份）。
 *
 * 后端 `app/agents/retrieval_truth.py::retrieval_unreliable_notice` 在
 * 「语义向量路故障 + 只剩关键词路命中」（检索**半残**）时给用户加一句:
 *   「（提示：本次语义检索不可用，以上内容仅来自关键词匹配，未经过相关性校验……）」
 *
 * ⚠️ 只钉「语义检索不可用」这一小段，**不钉整段**:
 *   契约是「半残时必须说真话」，不是「必须一字不差地这样说」——
 *   整段钉死 ⇒ 后端改个措辞就假红，而产品行为其实没坏。
 *
 * ⚠️ 这句话**只能**来自后端: 前端自己加 = 在所有答案上撒怀疑
 *   （后端 retrieval_truth.py 的原话:「在所有答案上撒怀疑，等于把真降级也淹没了」）。
 */
export const WEAK_EVIDENCE_NOTICE = /语义检索不可用/

// ============================================================
// 注入点契约（定稿）
// ============================================================

/** 进程级开关的环境变量名。 */
export const EVIDENCE_OVERRIDE_ENV = 'E2E_RETRIEVAL_EVIDENCE'

/** 三个证据档位（进程级与请求级取值相同）。 */
export const EVIDENCE_TIERS = ['healthy', 'none', 'unreliable'] as const

export type EvidenceTier = (typeof EVIDENCE_TIERS)[number]

/** 打开**请求级**通道的取值（= 不强制档位，只在收到请求头时改写这一轮）。 */
export const EVIDENCE_REQUEST_MODE = 'request'

/** 请求级通道下读取档位的请求头名。 */
export const EVIDENCE_HEADER = 'X-E2E-Retrieval-Evidence'

/** 健康态反证这条用例请求的档位。 */
export const EVIDENCE_HEALTHY_TIER: EvidenceTier = 'healthy'

/** 本轮跑批的档位（空 = 注入关闭 ⇒ 后端完全不看请求头）。 */
export const EVIDENCE_RUN_MODE = process.env[EVIDENCE_OVERRIDE_ENV] ?? ''

/**
 * ⭐ 请求级通道是否已打开 —— **跑批前置条件的唯一判据**。
 *
 * ⚠️ 为什么单独给一个函数, 不让用例各自判:
 *   「通道没开」这件事只有一个含义(跑批前置没做), 失败信息也该只有一份 ⇒
 *   否则三个地方各写一遍判据, 迟早有一处措辞不同, 读报告的人更懵。
 */
export function evidenceRequestChannelOpen(): boolean {
  return EVIDENCE_RUN_MODE === EVIDENCE_REQUEST_MODE
}

/**
 * ⭐ 守卫: 后端源码里那个 `[KB_UNRELIABLE]` 标记字面量必须还在。
 *
 * ⚠️ 为什么需要它: 假 LLM 里抄了一份那份标记（它不能 import 产品模块）⇒
 *   两份真相源 ⇒ 后端改了标记而假 LLM 没改, 症状是"计数恒为 0"
 *   ⇒ 看起来像"那条分支没被走到", 真因是"抄的那份过期了"。
 *   ⇒ 这里直接把后端源码读出来对一遍。
 */
export function assertBackendMarkerUnchanged(): void {
  const backendSrc = resolve(
    fileURLToPath(new URL('.', import.meta.url)),
    '..',
    '..',
    'backend',
    'app',
    'agents',
    'diagnostic_tools.py',
  )
  let src = ''
  try {
    src = readFileSync(backendSrc, 'utf-8')
  } catch {
    throw new Error(
      `读不到后端源码 ${backendSrc} —— 这条守卫的前提不成立（不是"标记过期", 是"环境不对"）`,
    )
  }
  if (!src.includes('[KB_UNRELIABLE]')) {
    throw new Error(
      '后端 diagnostic_tools.py 里已经没有 [KB_UNRELIABLE] 标记了 ⇒ 假 LLM 抄的那份已过期 ' +
        '(症状: 计数恒为 0, 看起来像"那条分支没被走到", 真因是抄的那份过期了)',
    )
  }
}
