/**
 * ============================================================
 * assets/office/people.tsx — 办公室里的人(坐姿半身像)
 * ============================================================
 *
 * ⚠️ 为什么不用 assets/employees/index.tsx 那套 48×48 头肩像:
 *   那一套是**头像** —— 只有头和肩, 给侧栏 22px 用的。
 *   办公室里的人是**坐在工位上**的: 有前臂搭在桌面上、有身体挡在桌后。
 *   把头像放大到工位尺寸, 得到的是"一个漂浮的脑袋", 不是"一个在上班的人"。
 *   所以这里另画一套**坐姿像**, 但**沿用同一套设计语言**:
 *   同样的头骨比例、同样的发色/肤色 token、同样的岗位色 ——
 *   于是同一个人在名册与办公室里是同一个人, 而不是两个角色。
 *
 * ⭐ 骨架是**共用**的(同一个 buildFigure), 差异只由 spec 驱动:
 *   · it_support   短碎发 + 头戴式耳麦(品牌蓝) + 拉链工装
 *   · hr_assistant 侧垂波波头 + 圆领衫 + 玫瑰领线
 *   · finance      侧分背头 + 方框眼镜 + 衬衫领带(金铜)
 *   · sales        上扬刘海 + 挑眉 + V 领开衫(赭石)
 *   · ops          毛线帽(绒球) + 连帽衫抽绳(青灰)
 *   · researcher   低马尾 + 圆框眼镜 + 围巾(靛紫) —— ⭐ 它没有 48×48
 *     头肩像(assets/employees 里没有这一位), 场景里**必须**补上,
 *     否则第六个人会退化成 identicon 马赛克方块 —— 那读起来像图片加载坏了。
 *   · 未登记的 employee_id → **通用同事**(中性冷灰): 同骨架 + 中性色,
 *     刻意不借用任何岗位色 —— 免得凭空造出一个不存在的身份。
 *
 * ⚠️ 绘制顺序(遮挡关系)是本文件的一半内容:
 *   body  → 画在桌子**后面**(桌面盖住下半身)
 *   arms  → 画在桌子**上面**(手要搭在桌面上)
 *   两个人在一个 <g> 里画, 桌子就永远画不到人身上。
 *
 * ⚠️ 色值一律 var() 引用 tokens.css —— themeTokens.test.ts 禁止组件裸 hex。
 * ============================================================
 */

import type { ReactElement } from 'react'

/** 一名员工的坐姿像零件 */
export interface OfficePersonArt {
  /** 身体(头/发/躯干) —— 画在桌子**后面** */
  body: ReactElement
  /** 前臂搭在桌面上 —— 画在桌子**上面** */
  arms: ReactElement
}

/** 画一个人需要的全部参数 */
interface FigureSpec {
  skin: string
  cloth: string
  deep: string
  /** 头发(或帽子) —— 盖在头皮上 */
  hair: ReactElement
  /** 头部配饰(眼镜/耳麦) —— 盖在头发上 */
  headExtra?: ReactElement
  /** 躯干细节(领口/领带/围巾) */
  bodyExtra?: ReactElement
}

/** 肤色 */
const SKIN_FAIR = 'var(--avatar-skin-fair)'
const SKIN_WARM = 'var(--avatar-skin-warm)'
const SKIN_DEEP = 'var(--avatar-skin-deep)'

/**
 * ⭐ 共用骨架。
 *
 * 坐标系 = 桌面坐标系(240×230): 头心 (120, 74), 桌面顶边 y=120。
 * 躯干画到 y=142 —— 比桌面顶边低 22, 于是桌面会盖住下半身,
 * 人看起来就是"坐在桌子后面", 而不是"站在桌子前面"。
 */
function buildFigure(spec: FigureSpec): OfficePersonArt {
  const body = (
    <g>
      {/* 颈(上端被头遮住, 下端被肩遮住) */}
      <path d="M113 86 H127 V101 A7 7 0 0 1 113 101 Z" fill={spec.skin} />
      {/* 肩身 */}
      <path d="M86 142 C86 112 101 97 120 97 C139 97 154 112 154 142 Z" fill={spec.cloth} />
      {/* 耳 */}
      <circle cx="99" cy="76" r="3.4" fill={spec.skin} />
      <circle cx="141" cy="76" r="3.4" fill={spec.skin} />
      {/* 头 */}
      <circle cx="120" cy="74" r="19" fill={spec.skin} />
      {spec.hair}
      {/* 五官: 眼 + 嘴(弧线, 表情来源) */}
      <circle cx="112" cy="73" r="1.9" fill="var(--avatar-ink)" />
      <circle cx="128" cy="73" r="1.9" fill="var(--avatar-ink)" />
      <path
        d="M113 83 Q120 87 127 83"
        fill="none"
        stroke="var(--avatar-ink)"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      {spec.headExtra}
      {spec.bodyExtra}
    </g>
  )

  const arms = (
    <g>
      {/* 左臂 → 伸向键盘 */}
      <path
        d="M100 112 C93 124 87 133 83 140"
        fill="none"
        stroke={spec.cloth}
        strokeWidth="12"
        strokeLinecap="round"
      />
      <circle cx="82" cy="141" r="5.2" fill={spec.skin} />
      {/* 右臂 → 落在键盘另一端 */}
      <path
        d="M140 112 C146 124 149 133 150 140"
        fill="none"
        stroke={spec.cloth}
        strokeWidth="12"
        strokeLinecap="round"
      />
      <circle cx="151" cy="141" r="5.2" fill={spec.skin} />
    </g>
  )

  return { body, arms }
}

// ------------------------------------------------------------
// 六名在册员工
// ------------------------------------------------------------

/** IT 服务台 —— 短碎发 + 头戴式耳麦 + 拉链工装: 系统排障 */
const IT_SUPPORT = buildFigure({
  skin: SKIN_WARM,
  cloth: 'var(--emp-it-support-cloth)',
  deep: 'var(--emp-it-support-deep)',
  hair: (
    <path
      d="M101 71 C101 55 109 49 120 49 C131 49 139 55 139 71 L136 61 L131 65 L125 60 L119 66 L112 60 L106 65 Z"
      fill="var(--avatar-hair-black)"
    />
  ),
  headExtra: (
    <g>
      <path
        d="M98 67 C98 52 108 45 120 45 C132 45 142 52 142 67"
        fill="none"
        stroke="var(--brand)"
        strokeWidth="3.2"
        strokeLinecap="round"
      />
      <rect x="93" y="63" width="9" height="14" rx="4.5" fill="var(--brand)" />
      <rect x="138" y="63" width="9" height="14" rx="4.5" fill="var(--brand)" />
      <path
        d="M147 71 C146 78 142 81 138 80"
        fill="none"
        stroke="var(--brand)"
        strokeWidth="2"
        strokeLinecap="round"
      />
      <circle cx="137" cy="80" r="2.4" fill="var(--brand)" />
    </g>
  ),
  bodyExtra: (
    <g>
      <path
        d="M112 99 L120 106 L128 99"
        fill="none"
        stroke="var(--emp-it-support-deep)"
        strokeWidth="2"
        strokeLinecap="round"
      />
      <path d="M120 106 V142" stroke="var(--emp-it-support-deep)" strokeWidth="2.4" strokeLinecap="round" />
    </g>
  ),
})

/** HR 助理 —— 侧垂波波头 + 圆领衫 + 玫瑰领线: 人事流程 */
const HR_ASSISTANT = buildFigure({
  skin: SKIN_FAIR,
  cloth: 'var(--emp-hr-assistant-cloth)',
  deep: 'var(--emp-hr_assistant-deep)',
  hair: (
    <g>
      <path
        d="M98 80 C98 58 107 48 120 48 C133 48 142 58 142 80 C142 71 138 66 132 66 C126 66 123 70 120 70 C117 70 114 66 108 66 C102 66 98 71 98 80 Z"
        fill="var(--avatar-hair-brown)"
      />
      <path d="M97 66 C95 76 96 86 99 92 C103 96 106 93 105 88 L103 68 Z" fill="var(--avatar-hair-brown)" />
      <path d="M143 66 C145 76 144 86 141 92 C137 96 134 93 135 88 L137 68 Z" fill="var(--avatar-hair-brown)" />
    </g>
  ),
  bodyExtra: (
    <path
      d="M110 100 C113 108 127 108 130 100"
      fill="none"
      stroke="var(--emp-hr_assistant-accent)"
      strokeWidth="3"
      strokeLinecap="round"
    />
  ),
})

/** 财务专员 —— 侧分背头 + 方框眼镜 + 衬衫领带(金铜): 报销结算 */
const FINANCE = buildFigure({
  skin: SKIN_WARM,
  cloth: 'var(--emp-finance-cloth)',
  deep: 'var(--emp-finance-deep)',
  hair: (
    <path
      d="M101 72 C101 56 109 49 120 49 C131 49 139 56 139 72 C139 63 133 59 128 58 C123 57 118 57 114 58 C110 59 104 63 101 72 Z"
      fill="var(--avatar-hair-black)"
    />
  ),
  headExtra: (
    <g fill="none" stroke="var(--avatar-ink)" strokeWidth="1.8">
      <rect x="104" y="68" width="12" height="10" rx="3" />
      <rect x="124" y="68" width="12" height="10" rx="3" />
      <path d="M116 72 H124" />
      <path d="M104 71 H100 M136 71 H140" />
    </g>
  ),
  bodyExtra: (
    <g>
      <path
        d="M110 99 L120 109 L130 99"
        fill="none"
        stroke="var(--avatar-light)"
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      <path d="M120 109 L125 118 L120 136 L115 118 Z" fill="var(--emp-finance-accent)" />
    </g>
  ),
})

/** 销售顾问 —— 上扬刘海 + 挑眉 + V 领开衫(赭石): 客户拓展 */
const SALES = buildFigure({
  skin: SKIN_WARM,
  cloth: 'var(--emp-sales-cloth)',
  deep: 'var(--emp-sales-deep)',
  hair: (
    <g>
      <path
        d="M101 70 C101 55 109 48 120 48 C131 48 139 55 139 70 C139 63 134 59 127 59 C122 59 118 60 114 59 C107 58 101 63 101 70 Z"
        fill="var(--avatar-hair-chestnut)"
      />
      <path
        d="M112 54 C106 47 116 42 122 46 C119 48 117 51 118 55 Z"
        fill="var(--avatar-hair-chestnut)"
      />
    </g>
  ),
  headExtra: (
    <path
      d="M107 67 L112 65 M128 65 L133 67"
      fill="none"
      stroke="var(--avatar-ink)"
      strokeWidth="1.6"
      strokeLinecap="round"
    />
  ),
  bodyExtra: (
    <path
      d="M110 99 L120 111 L130 99"
      fill="none"
      stroke="var(--emp-sales-accent)"
      strokeWidth="2.6"
      strokeLinecap="round"
    />
  ),
})

/** 运营专员 —— 毛线帽 + 连帽衫抽绳(青灰): 值守轮班 */
const OPS = buildFigure({
  skin: SKIN_DEEP,
  cloth: 'var(--emp-ops-cloth)',
  deep: 'var(--emp-ops-deep)',
  hair: (
    <g>
      <path d="M100 64 C100 50 108 43 120 43 C132 43 140 50 140 64 Z" fill="var(--emp-ops-deep)" />
      <rect x="96" y="60" width="48" height="11" rx="5.5" fill="var(--emp-ops-accent)" />
      <circle cx="120" cy="41" r="5.5" fill="var(--emp-ops-accent)" />
    </g>
  ),
  bodyExtra: (
    <g>
      <path
        d="M109 99 C112 106 128 106 131 99"
        fill="none"
        stroke="var(--emp-ops-deep)"
        strokeWidth="2.4"
        strokeLinecap="round"
      />
      <path d="M113 105 V120 M127 105 V120" stroke="var(--avatar-light)" strokeWidth="2" strokeLinecap="round" />
    </g>
  ),
})

/** 调研专员 —— 低马尾 + 圆框眼镜 + 围巾(靛紫): 检索与调研 */
const RESEARCHER = buildFigure({
  skin: SKIN_FAIR,
  cloth: 'var(--emp-researcher-cloth)',
  deep: 'var(--emp-researcher-deep)',
  hair: (
    <g>
      <path
        d="M100 72 C100 55 108 48 120 48 C132 48 140 55 140 72 C140 64 134 60 128 59 C123 58 117 58 112 59 C106 60 100 64 100 72 Z"
        fill="var(--avatar-hair-chestnut)"
      />
      <path
        d="M140 62 C149 66 152 78 147 89 C144 95 138 92 139 85 C140 76 139 68 137 63 Z"
        fill="var(--avatar-hair-chestnut)"
      />
    </g>
  ),
  headExtra: (
    <g fill="none" stroke="var(--avatar-ink)" strokeWidth="1.8">
      <circle cx="111" cy="73" r="6.5" />
      <circle cx="129" cy="73" r="6.5" />
      <path d="M117.5 73 H122.5" />
    </g>
  ),
  bodyExtra: (
    <path
      d="M104 96 C110 108 130 108 136 96 L136 104 C130 116 110 116 104 104 Z"
      fill="var(--emp-researcher-accent)"
    />
  ),
})

/**
 * ⭐ 通用同事 —— employee_id 未登记时的兜底人物。
 * 刻意用**中性冷灰**: 借用岗位色会凭空造出一个不存在的身份。
 */
const FALLBACK = buildFigure({
  skin: SKIN_FAIR,
  cloth: 'var(--office-person-fallback-cloth)',
  deep: 'var(--office-person-fallback-deep)',
  hair: (
    <path
      d="M101 70 C101 55 109 48 120 48 C131 48 139 55 139 70 C134 64 129 61 120 61 C111 61 106 64 101 70 Z"
      fill="var(--avatar-hair-brown)"
    />
  ),
})

/** employee_id → 坐姿像 */
export const OFFICE_PEOPLE: Record<string, OfficePersonArt> = {
  it_support: IT_SUPPORT,
  hr_assistant: HR_ASSISTANT,
  finance: FINANCE,
  sales: SALES,
  ops: OPS,
  researcher: RESEARCHER,
}

/** 兜底人物(同骨架 + 中性色) */
export const OFFICE_PERSON_FALLBACK: OfficePersonArt = FALLBACK

/** 取一名员工的坐姿像(未登记 → 通用同事) */
export function officePersonArt(employeeId: string): OfficePersonArt {
  return OFFICE_PEOPLE[employeeId] ?? OFFICE_PERSON_FALLBACK
}

/** 该 employee_id 是否有专属坐姿像(无 → 走通用同事) */
export function hasOfficePerson(employeeId: string): boolean {
  return Object.prototype.hasOwnProperty.call(OFFICE_PEOPLE, employeeId)
}
