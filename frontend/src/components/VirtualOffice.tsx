/**
 * ============================================================
 * VirtualOffice.tsx — 虚拟办公室 (全局态势页)
 * ============================================================
 *
 * 为什么要有这一页:
 *   员工名册是一份**清单** —— 你看得到"有谁", 看不出"他们在干什么"。
 *   办公室是同一批人的**态势** —— 一屏扫过去就知道谁在跑、谁卡着等人批、
 *   谁排着队。名册回答"有谁", 办公室回答"此刻"。
 *
 * ⭐ 三条纪律:
 *   1. **失败 ≠ 全员空闲**: 概览拉不到就显式报错, 绝不渲染成六个"空闲"
 *      工位 —— 那会把一次数据库故障说成"大家都没干活"。
 *   2. **状态未知 ≠ 空闲**: 后端判据不可信时下发 unknown, 这里显示
 *      "状态未知"。这两条是同一个原则的两个方向。
 *   3. **轮询只在挂载期间**: startPolling/stopPolling 挂在 useEffect 的
 *      清理函数上 —— 离开这个视图就不再轮询, 回来再重新开始。
 *
 * ⚠️ 这里**不请求 /api/employees**: 办公室需要的一切都由 /api/office
 *   一次返回。侧栏的 30s 名册轮询拉的是另一个端点, 两者不重叠。
 *
 * ⭐ 为什么上方是"公告板"而不是一排标签:
 *   公告板是**真实 HTML 文本** —— 可以选中、可以读屏、可以复制。
 *   它回答的是"此刻全局是什么情况", 与每个工位头顶的状态是两件事。
 * ============================================================
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Button, Tooltip } from 'antd'
import {
  CompressOutlined,
  ExpandOutlined,
  FullscreenExitOutlined,
  FullscreenOutlined,
} from '@ant-design/icons'
import OfficeScene, { OFFICE_ROW_MODIFIERS } from './OfficeScene'
import PageEmpty from './PageEmpty'
import { useOfficeStore } from '../stores/office'
import { useNavigationStore } from '../stores/navigation'
import { useDrawerStore } from '../stores/drawer'
import { useOfficeFullscreen } from '../hooks/useOfficeFullscreen'
import type { OfficeEmployee } from '../api/office'
import { cssVars } from '../theme/cssVars'

/**
 * ⭐ ISO 时间串 → 本地时钟的 HH:MM:SS。
 *
 * 为什么用**绝对时刻**而不是"3 秒前":
 *   "x 秒前"要每秒重算 ⇒ 得再挂一个计时器 ⇒ 为一行字多一次全树重渲染。
 *   而绝对时刻是**一次算完就成立**的事实(它不会随时间变),
 *   下一次轮询带来新的 lastUpdatedAt 时自然更新。
 */
function formatClock(iso: string | null): string | null {
  if (!iso) return null
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

export default function VirtualOffice() {
  const employees = useOfficeStore((s) => s.employees)
  const loading = useOfficeStore((s) => s.loading)
  const error = useOfficeStore((s) => s.error)
  const degraded = useOfficeStore((s) => s.degraded)
  const lastUpdatedAt = useOfficeStore((s) => s.lastUpdatedAt)
  const loadOverview = useOfficeStore((s) => s.loadOverview)
  const startPolling = useOfficeStore((s) => s.startPolling)
  const stopPolling = useOfficeStore((s) => s.stopPolling)
  const jumpToView = useNavigationStore((s) => s.jumpToView)
  // ⭐ 抽屉的"开着没有"归全局 drawer store 管 (2026-10-29 双模块 IA 重塑),
  //   本页只负责**发起**: 点工位 → openDrawer('employee')。
  const openDrawer = useDrawerStore((s) => s.open)

  // ============================================================
  // ⭐⭐ 2026-11-20 批次 UX-v5 (设计 P1-2): 9 个工位**一屏可见**
  // ------------------------------------------------------------
  // ⭐ 问题: 场景自然高度 ≈ 1019px, 而页面可用高度 ≈ 752px
  //   (实测 scrollHeight 1219 vs clientHeight 952) ⇒ 第三排永远被切掉,
  //   而"第三排"就是离观众最近的一排 —— 画面看着总是缺一块。
  //
  // ⭐ 做法 (R-15: CSS transform + CSS 变量, **不动 OfficeScene 的 DOM**):
  //   量出"房间的自然尺寸"与"页面上还剩多少高度",
  //   算出缩放系数 ⇒ 房间整体 transform: scale();
  //   再把**占位高度**压到缩放后的高度 ⇒ 页面不再需要滚动。
  //   ⚠️ transform **不改变布局高度** ⇒ 只缩不放的话 scrollHeight 不降,
  //      一屏验收过不了 ⇒ 占位高度必须显式收 (--office-fit-h)。
  //
  // ⭐ 为什么保留"原始大小"这个出口:
  //   缩放会让名牌上的 12px 字跟着变小 ⇒ 可读性下降。
  //   与 DAG 的「适应画布」同一款做法: 默认适应, 但**随时能一键还原**。
  const pageRef = useRef<HTMLDivElement>(null)
  const [fitScale, setFitScale] = useState(1)
  const [fitHeight, setFitHeight] = useState(0)
  const [fitOn, setFitOn] = useState(true)

  const computeFit = useCallback(() => {
    const page = pageRef.current
    if (!page) return
    // ⚠️ R-15: **不碰 OfficeScene 的 DOM** ⇒ 直接在页面里找那两个盒子。
    const scene = page.querySelector('.office-scene') as HTMLElement | null
    const room = page.querySelector('.office-room') as HTMLElement | null
    if (!scene || !room) return
    const roomH = room.offsetHeight
    const roomW = room.offsetWidth
    // ⚠️ 量不到 (还没布局 / 宽度为 0) ⇒ 保持现状, 不写 0 进去
    if (roomH < 120 || roomW < 120) return
    const cs = getComputedStyle(page)
    const padY = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom)
    const padX = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight)
    // 页面里除场景外还占了多少 (标题块 + 公告板 + 降级横幅)
    let others = 0
    for (const child of Array.from(page.children)) {
      if (child === scene) continue
      others += (child as HTMLElement).offsetHeight
    }
    const availH = page.clientHeight - padY - others
    const availW = page.clientWidth - padX
    if (availH < 120 || availW < 120) return
    // 只缩不放: 放大到 1 以上会让场景失真
    const scale = Math.min(1, availH / roomH, availW / roomW)
    setFitScale(scale)
    setFitHeight(Math.round(roomH * scale))
  }, [])

  // ⭐ 首次渲染就 fit (useLayoutEffect: 量得到尺寸, 不闪一帧旧布局)
  useLayoutEffect(() => {
    computeFit()
  }, [computeFit])

  // ⭐ 容器尺寸变了 (窗口缩放 / 侧栏折叠 / 沉浸态切换) ⇒ 自动重算
  useEffect(() => {
    const page = pageRef.current
    if (!page || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(() => computeFit())
    ro.observe(page)
    return () => ro.disconnect()
  }, [computeFit])

  // ⭐ 切换"适应一屏 / 原始大小" ⇒ 重算 (原始大小时缩放系数回到 1)
  const toggleFit = useCallback(() => {
    setFitOn((v) => {
      const next = !v
      if (!next) {
        setFitScale(1)
        setFitHeight(0)
      }
      return next
    })
  }, [])
  const drawerKind = useDrawerStore((s) => s.kind)

  // ⭐⭐ 两层全屏(沉浸层 / 系统全屏层)。见 hooks/useOfficeFullscreen.ts 的文件头。
  //   escapeBlocked: 抽屉开着时**让给抽屉** ESC ——
  //   否则按一次 ESC 既关抽屉又退出沉浸, 而用户只想关抽屉。
  const {
    immersive,
    nativeFullscreen,
    nativeSupported,
    nativeError,
    containerRef,
    toggleImmersive,
    toggleNativeFullscreen,
  } = useOfficeFullscreen({ escapeBlocked: drawerKind !== null })

  // ⭐ 轮询生命周期: 挂载开始, 卸载停止。
  //   startPolling 内部幂等, 所以 StrictMode 的双挂载不会堆出两个定时器。
  useEffect(() => {
    // ⚠️ 看不见就别轮询 —— 10s 一次的请求在后台标签页里没人看, 却照发不误。
    if (document.hidden) return
    startPolling()
    return () => stopPolling()
  }, [startPolling, stopPolling])

  // ⭐ 页面可见性变化: 隐藏时停轮询, 回来时重新开始(并立刻拉一次 ——
  //   用户切回来的那一刻看到的必须是**现在**的状态, 不是 9 秒前的)。
  useEffect(() => {
    const onVisibility = () => {
      if (document.hidden) stopPolling()
      else startPolling()
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => document.removeEventListener('visibilitychange', onVisibility)
  }, [startPolling, stopPolling])

  // ⭐ 公告板上的四个计数。⭐ 统计口径与后端一致:
  //   "等审批"数的是**主状态为 awaiting_approval 的人**, 与每个工位
  //   头顶的徽标同源 —— 公告板与工位不许给出两个不同的答案。
  const counts = useMemo(
    () => ({
      running: employees.filter((e) => e.work_state === 'running').length,
      pending: employees.filter((e) => e.work_state === 'awaiting_approval').length,
      queued: employees.filter((e) => e.work_state === 'queued').length,
    }),
    [employees],
  )

  // ⭐ 公告板上的"最近更新"时刻。拿不到就是 null ⇒ **不显示这一项**
  //   (显示成"最近更新 --:--:--"等于凭空造了一个时刻)。
  const updatedAt = useMemo(() => formatClock(lastUpdatedAt), [lastUpdatedAt])

  // ⭐ 概览失败 → 显式错误态。**不渲染"全员空闲"**。
  if (error && employees.length === 0) {
    return (
      <div className="office-page">
        <PageEmpty
          description={
            <span className="office-text office-text--c-secondary">
              取不到办公室的实时状态
              <br />
              <span className="office-text-c office-text-c--c-muted-fs-sm">
                {error}
              </span>
              <br />
              <span className="office-text-c office-text-c--c-muted-fs-sm">
                这不是"大家都没在干活" —— 是没取到数据。
              </span>
            </span>
          }
        />
      </div>
    )
  }

  if (loading && employees.length === 0) {
    // 骨架的形状对齐真实场景: 一面墙 + 三排工位。
    // ⭐ 骨架工位**不带** data-testid / .office-desk ——
    //   否则"有几个工位"的断言会被骨架占位。
    return (
      <div className="office-page">
        <div className="office-scene">
          <div className="office-room">
            <div className="office-room-wall office-room-wall-skeleton" />
            <div className="office-room-floor">
              <div className="office-desks">
                {OFFICE_ROW_MODIFIERS.map((modifier) => (
                  <div key={modifier} className={`office-desk-row office-desk-row-${modifier}`}>
                    {[0, 1, 2].map((col) => (
                      <div key={col} className="office-desk-cell office-desk-skeleton">
                        <div className="office-desk-stage">
                          <div className="skeleton skeleton--w-full-h-full" />
                        </div>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    )
  }

  if (employees.length === 0) {
    return (
      <div className="office-page">
        <PageEmpty
          description={
            <span className="office-text office-text--c-secondary">
              名册里还没有员工。
              <br />
              员工由后端 <code className="office-text-c-2 office-text-c-2--c-brand-text">app/domain/employees_profiles/</code>{' '}
              的 profile 声明注册。
            </span>
          }
        />
      </div>
    )
  }

  return (
    <div
      className={immersive ? 'office-page office-page-immersive' : 'office-page'}
      ref={containerRef}
      data-testid="office-page"
      /* ⭐ 缩放与占位高度都是**运行时量出来的** ⇒ 走 CSS 变量
         (声明在 styles/office.css 的 .office-room / .office-scene)。 */
      style={cssVars({
        '--office-fit-scale': fitOn ? fitScale : 1,
        '--office-fit-h': fitOn && fitHeight > 0 ? `${fitHeight}px` : 'auto',
      })}
    >
      <div className="office-header">
        {/* ⭐ 标题块**单独一层**: 沉浸态下只隐它 ——
            降级横幅与全屏按钮必须留着:
            横幅是"未知≠空闲"这个语义的载体(隐掉它 = 把一次判据不可信
            说成"一切正常"), 按钮是"怎么出去"的唯一入口。 */}
        <div className="office-header-titles">
          <h1 className="office-title">虚拟办公室</h1>
          <div className="office-subtitle">实时态势 · 每 10 秒自动刷新</div>
        </div>
        <div className="office-header-right">
          {/* ⭐ degraded 显式摆出来 —— 判据不可信时不能装作一切正常 */}
          {degraded && (
            <span className="office-degraded-banner" data-testid="office-degraded">
              状态数据不完整 —— 当前显示的是"状态未知"，不是"空闲"
            </span>
          )}
          <div className="office-view-controls">
            {/* ⭐⭐ 设计 P1-2 的「适应一屏」: 与沉浸/全屏**同组**的控件,
                **不是**页头条 (F-08-b 红线: 不得新增横贯页头条) ——
                它是场景自己的工具, 住在已有的控件组里。
                ⭐ 默认适应 (9 个工位一屏可见), 一键可还原原始大小。 */}
            <Tooltip
              title={
                fitOn
                  ? '恢复原始大小（场景不再缩放，页面可滚动）'
                  : '缩放到一屏：9 个工位全部可见'
              }
            >
              <Button
                size="small"
                data-testid="office-fit-view"
                onClick={toggleFit}
              >
                {fitOn ? '原始大小' : '适应一屏'}
              </Button>
            </Tooltip>
            <Tooltip
              title={immersive ? '退出沉浸（Esc）' : '沉浸模式：藏起侧栏与顶栏（F）'}
            >
              <Button
                size="small"
                data-testid="office-immersive-toggle"
                icon={immersive ? <CompressOutlined /> : <ExpandOutlined />}
                onClick={toggleImmersive}
              >
                {immersive ? '退出沉浸' : '沉浸'}
              </Button>
            </Tooltip>
            {/* ⭐ 环境不支持原生全屏就**不显示**这个按钮 ——
                显示一个点了必然失败的按钮, 比没有这个按钮更差。 */}
            {nativeSupported && (
              <Tooltip
                title={
                  nativeFullscreen
                    ? '退出系统全屏（Esc）'
                    : '系统全屏：连浏览器边框一起铺满'
                }
              >
                <Button
                  size="small"
                  data-testid="office-native-fullscreen"
                  icon={
                    nativeFullscreen ? <FullscreenExitOutlined /> : <FullscreenOutlined />
                  }
                  onClick={() => {
                    void toggleNativeFullscreen()
                  }}
                >
                  {nativeFullscreen ? '退出全屏' : '系统全屏'}
                </Button>
              </Tooltip>
            )}
          </div>
        </div>
      </div>

      {/* ⭐ 原生全屏被拒(常见于 iframe)时**说清楚**, 不静默失败 */}
      {nativeError && (
        <div className="office-fullscreen-error" role="status">
          {nativeError}
        </div>
      )}

      {/* ⭐ 公告板: 全局汇总。真实 HTML 文本(可选中/可读屏), 不用 antd Tag。 */}
      <div className="office-hud" data-testid="office-hud">
        <span className="office-hud-item">
          <span className="office-hud-value">{employees.length}</span> 位员工在册
        </span>
        <span className="office-hud-sep" aria-hidden="true">
          ·
        </span>
        {/* ⭐⭐ 2026-11-19 批次 UX-v2 (PRD F-09): **零值不带语义色** ——
            「0 人等审批」在琥珀色下读起来像在报警 ⇒ 语义色只在**有值**时
            挂上 (office-hud-item-active), 零值走中性色。 */}
        <span
          className={`office-hud-item office-hud-item-running${
            counts.running > 0 ? ' office-hud-item-active' : ''
          }`}
        >
          <span className="office-hud-value">{counts.running}</span> 人在执行
        </span>
        <span className="office-hud-sep" aria-hidden="true">
          ·
        </span>
        <span
          className={`office-hud-item office-hud-item-pending${
            counts.pending > 0 ? ' office-hud-item-active' : ''
          }`}
        >
          <span className="office-hud-value">{counts.pending}</span> 人等审批
        </span>
        <span className="office-hud-sep" aria-hidden="true">
          ·
        </span>
        <span className="office-hud-item office-hud-item-queued">
          <span className="office-hud-value">{counts.queued}</span> 人排队
        </span>
        {/* ⭐ "最近更新"是**真实时刻**: 它让"实时"这个词有据可查 ——
            之前副标题只说"每 10 秒刷新一次", 那是**节奏**不是**事实**;
            用户看不到的 10 秒里数据陈旧了, 界面却一声不响。 */}
        {updatedAt && (
          <>
            <span className="office-hud-sep" aria-hidden="true">
              ·
            </span>
            <span className="office-hud-item office-hud-item-updated">
              最近更新 {updatedAt}
            </span>
          </>
        )}
        {/* ⭐ 沉浸态的操作提示。**必须显眼**: 沉浸态把侧栏与顶栏都藏了,
            用户的第一反应是"我怎么出去"。 */}
        {immersive && (
          <>
            <span className="office-hud-sep" aria-hidden="true">
              ·
            </span>
            <span className="office-hud-item office-hud-hint">Esc 退出沉浸 · F 切换</span>
          </>
        )}
      </div>

      {/* ⭐ 卡序 = employee_id 字典序(与名册一致)。工位是固定座位,
          人不该因为忙就换位置 —— 位置跳变会让"盯着某个人看"失效。 */}
      <OfficeScene
        employees={employees as OfficeEmployee[]}
        // ⭐ 点工位 → 右侧抽屉 (全局详情载体), 不换画布:
        //   "一个人被细看"与"其他人还在动"必须能同时成立。
        onOpen={(id) => openDrawer('employee', { employeeId: id })}
        // ⭐ 主管位: 点击 = 进主管首页(chief 视图) —— 门面页上有常见问题与
        //   团队速览, 再一键进对话。
        onOpenChief={() => jumpToView('chief')}
      />
    </div>
  )
}
