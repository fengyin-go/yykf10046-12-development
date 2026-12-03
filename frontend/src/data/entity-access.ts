/** 实体原文的可见性回执、读取回执与复核登记结果。 */

export type PositionLine = {
  序号: number
  实体位置: [number, number]
  位置说明: string
  可见状态: '原文' | '遮蔽'
  归因解释: string
}

export type PermissionLine = {
  许可编号: string
  实体位置: [number, number]
  状态: '有效' | '已撤销'
  批准人: string
  批准时间: string
  用途材料: string
  撤销: { 撤销人: string; 撤销时间: string; 原因: string } | null
}

export type VisibilityReceipt = {
  回执类型: string
  实体记录: number
  案例编号: string
  实体名称: string
  实体类型: string
  原文来源: string
  正文长度: number
  '正文（遮蔽）': string
  位置清单: PositionLine[]
  可见位置数: number
  遮蔽位置数: number
  许可: PermissionLine[]
  经办人: string
  办理用途: string
  '可继续使用的遮蔽材料': string[]
  '可办理但需注明的结论': string
  生成时间: string
  遮蔽原因?: string
}

export type ReadReceipt = {
  状态: '原文' | '遮蔽'
  实体位置: [number, number]
  内容: string
  该处原文?: string
  归因解释?: string
  '读取回执': {
    读取回执: string
    读取时间: string
    读取人: string
    实体位置: [number, number]
    结果: string
    返回原文: boolean
  }
  '可继续使用的遮蔽材料'?: VisibilityReceipt
  迟到读取?: boolean
}

export type LateReadCheck = {
  ok: boolean
  检验: string
  读取状态: string
  返回原文: boolean
  迟到读取: boolean
  检出原文: boolean
  返回内容: string
  遮蔽说明仍可用: boolean
  说明: string
}
