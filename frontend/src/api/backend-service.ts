import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'
import type { LateReadCheck, ReadReceipt, VisibilityReceipt } from '@/data/entity-access'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

/** 实体可见性回执：只描述哪里可见、为什么遮蔽，不含原文。 */
export async function loadEntityReceipt(
  id: number,
  viewer = '经办人',
): Promise<VisibilityReceipt> {
  const query = new URLSearchParams({ viewer })
  const response = await request(`/api/entity/${id}/receipt?${query}`)
  if (!response.ok) throw new Error('实体可见性回执读取失败')
  return await response.json()
}

/** 读取一处原文；被拦截时返回 403，但仍带可继续使用的遮蔽材料。 */
export async function readEntityOriginal(
  id: number,
  span: [number, number],
  viewer = '专员',
  delayMs = 0,
): Promise<ReadReceipt> {
  const query = new URLSearchParams({
    start: String(span[0]),
    end: String(span[1]),
    viewer,
    delay_ms: String(delayMs),
  })
  const response = await request(`/api/entity/${id}/original?${query}`)
  if (!response.ok && response.status !== 403) {
    throw new Error('原文查看请求被拒绝')
  }
  return await response.json()
}

export async function revokeEntityPermission(
  id: number,
  permissionId: string,
): Promise<ActionResult> {
  const response = await request(
    `/api/entity/${id}/permissions/${encodeURIComponent(permissionId)}/revoke`,
    { method: 'POST', body: JSON.stringify({ permission_id: permissionId }) },
  )
  return await response.json()
}

/** 延迟第二笔读取并在等待窗口内撤许可，核查迟到返回没有带出原文。 */
export async function runLateReadCheck(
  id: number,
  span: [number, number],
  permissionId: string,
): Promise<LateReadCheck> {
  const response = await request(`/api/entity/${id}/late-read-check`, {
    method: 'POST',
    body: JSON.stringify({ span, permission_id: permissionId }),
  })
  if (!response.ok) throw new Error('迟到读取核查未完成')
  return await response.json()
}

/** 凭实体可见性回执登记人工复核结论，结果里保留原文核验状态。 */
export async function registerReviewFromReceipt(
  receipt: VisibilityReceipt,
  predId: string,
  conclusion: string,
): Promise<ActionResult> {
  const response = await request('/api/review/from-receipt', {
    method: 'POST',
    body: JSON.stringify({ receipt, pred_id: predId, conclusion }),
  })
  return await response.json()
}
