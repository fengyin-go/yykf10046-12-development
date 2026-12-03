<template>
  <div class="entity-access">
    <p v-if="note" class="access-note" data-testid="entity-note">{{ note }}</p>
    <p v-if="loading" class="access-note" role="status">正在核对实体查看许可…</p>

    <div v-if="receipt" class="access-body">
      <section class="access-panel">
        <h4>实体可见性回执</h4>
        <dl class="access-meta">
          <dt>案例编号</dt><dd>{{ receipt.案例编号 }}</dd>
          <dt>实体</dt><dd>{{ receipt.实体名称 }}（{{ receipt.实体类型 }}）</dd>
          <dt>原文来源</dt><dd>{{ receipt.原文来源 }}</dd>
          <dt>可见 / 遮蔽</dt>
          <dd data-testid="visible-count">
            {{ receipt.可见位置数 }} 处可见，{{ receipt.遮蔽位置数 }} 处遮蔽
          </dd>
        </dl>
        <pre class="masked-body" data-testid="masked-body">{{ receipt['正文（遮蔽）'] }}</pre>
        <ul class="position-list">
          <li
            v-for="line in receipt.位置清单"
            :key="line.序号"
            :data-testid="`position-${line.序号}`"
            :data-state="line.可见状态"
            class="position-line"
          >
            <span class="position-state" :class="line.可见状态 === '原文' ? 'is-visible' : 'is-masked'">
              {{ line.可见状态 }}
            </span>
            <span class="position-desc">{{ line.位置说明 }}</span>
            <span class="position-reason">{{ line.归因解释 }}</span>
            <button
              class="btn"
              type="button"
              :data-testid="`open-position-${line.序号}`"
              @click="openOriginal(line)"
            >
              打开该处详情
            </button>
          </li>
        </ul>
        <p v-if="receipt.遮蔽原因" class="masked-hint" data-testid="masked-hint">
          {{ receipt.遮蔽原因 }}
        </p>
      </section>

      <section class="access-panel">
        <h4>许可与读取回执</h4>
        <table class="data-table access-table">
          <thead><tr><th>许可编号</th><th>位置</th><th>状态</th><th>批准人</th><th>撤销</th></tr></thead>
          <tbody>
            <tr v-for="permission in receipt.许可" :key="permission.许可编号">
              <td>{{ permission.许可编号 }}</td>
              <td>字符 {{ permission.实体位置[0] }}-{{ permission.实体位置[1] }}</td>
              <td>{{ permission.状态 }}</td>
              <td>{{ permission.批准人 }}</td>
              <td>
                <span v-if="permission.撤销">
                  {{ permission.撤销.撤销人 }} · {{ permission.撤销.撤销时间 }}
                </span>
                <button
                  v-else
                  class="link"
                  type="button"
                  :data-testid="`revoke-${permission.许可编号}`"
                  @click="revoke(permission)"
                >撤销许可</button>
              </td>
            </tr>
            <tr v-if="!receipt.许可.length">
              <td colspan="5" class="empty-state">没有针对本实体的查看许可，原文全部遮蔽</td>
            </tr>
          </tbody>
        </table>

        <div v-if="reader" class="reader" data-testid="reader">
          <h5>读取回执 {{ reader['读取回执'].读取回执 }}</h5>
          <p :data-testid="`reader-state-${reader.状态}`">
            结果：{{ reader.状态 }} · 位置 字符 {{ reader.实体位置[0] }}-{{ reader.实体位置[1] }}
            <span v-if="reader.迟到读取"> · 迟到返回</span>
          </p>
          <p v-if="reader.状态 === '原文'" class="read-plain" data-testid="read-plain">
            该处原文：{{ reader.该处原文 }}
          </p>
          <pre class="read-result" data-testid="read-result">{{ reader.内容 }}</pre>
          <p v-if="reader.归因解释" class="masked-hint" data-testid="reader-reason">
            {{ reader.归因解释 }}
          </p>
        </div>

        <div class="access-actions">
          <button
            class="btn"
            type="button"
            data-testid="late-read-check"
            :disabled="checking"
            @click="checkLateRead"
          >延迟读取并撤许可核查</button>
          <span v-if="checkResult" class="check-text" data-testid="late-check-result">
            迟到返回：{{ checkResult.读取状态 }} · 检出原文：{{ checkResult.检出原文 ? '是' : '否' }}
            · 遮蔽说明可用：{{ checkResult.遮蔽说明仍可用 ? '是' : '否' }}
          </span>
        </div>
      </section>

      <section class="access-panel">
        <h4>凭回执登记人工复核</h4>
        <p class="access-note">
          {{ receipt['可办理但需注明的结论'] }}
        </p>
        <label class="create-field">
          <span>预测编号</span>
          <input v-model="reviewPredId" data-testid="review-pred" placeholder="如 PRED-0001" />
        </label>
        <label class="create-field">
          <span>复核结论</span>
          <input v-model="reviewConclusion" data-testid="review-conclusion" placeholder="不需要原文即可给出的结论" />
        </label>
        <button class="btn primary" type="button" data-testid="register-review" :disabled="registering" @click="registerReview">
          凭回执登记检查结果
        </button>
        <div v-if="reviewResult" class="review-result" data-testid="review-result">
          <p>{{ reviewResult.message }}</p>
          <p data-testid="review-verification">
            原文核验：{{ reviewResult.entry?.['原文核验'] }}
          </p>
          <p data-testid="review-opinion">{{ reviewResult.entry?.['复核意见'] }}</p>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  loadEntityReceipt,
  readEntityOriginal,
  registerReviewFromReceipt,
  revokeEntityPermission,
  runLateReadCheck,
} from '@/api/backend-service'
import type { LateReadCheck, PositionLine, ReadReceipt, VisibilityReceipt } from '@/data/entity-access'
import type { ActionResult } from '@/data/types'

const props = defineProps<{ entryId: number }>()

const receipt = ref<VisibilityReceipt | null>(null)
const reader = ref<ReadReceipt | null>(null)
const checkResult = ref<LateReadCheck | null>(null)
const reviewResult = ref<ActionResult | null>(null)
const loading = ref(false)
const checking = ref(false)
const registering = ref(false)
const note = ref('')
const reviewPredId = ref('')
const reviewConclusion = ref('')

async function loadReceipt(viewer = '经办人') {
  loading.value = true
  try {
    receipt.value = await loadEntityReceipt(props.entryId, viewer)
  } catch (error) {
    note.value = error instanceof Error ? error.message : '回执读取失败'
  } finally {
    loading.value = false
  }
}

async function openOriginal(line: PositionLine) {
  note.value = ''
  try {
    reader.value = await readEntityOriginal(props.entryId, line.实体位置)
    if (reader.value.状态 === '遮蔽') {
      note.value = '该处没有有效许可，只返回遮蔽内容'
    }
  } catch (error) {
    note.value = error instanceof Error ? error.message : '原文读取失败'
  }
}

async function revoke(permission: VisibilityReceipt['许可'][number]) {
  note.value = ''
  const result = await revokeEntityPermission(props.entryId, permission.许可编号)
  note.value = result.message
  reader.value = null
  checkResult.value = null
  await loadReceipt()
}

async function checkLateRead() {
  const permission = receipt.value?.许可.find((item) => item.状态 === '有效')
  if (!permission) {
    note.value = '当前没有可撤销的有效许可，无法核查迟到读取'
    return
  }
  checking.value = true
  note.value = ''
  try {
    checkResult.value = await runLateReadCheck(
      props.entryId, permission.实体位置, permission.许可编号,
    )
    reader.value = await readEntityOriginal(
      props.entryId, permission.实体位置, '专员', 300,
    )
    await loadReceipt()
  } catch (error) {
    note.value = error instanceof Error ? error.message : '迟到读取核查失败'
  } finally {
    checking.value = false
  }
}

async function registerReview() {
  if (!receipt.value) return
  registering.value = true
  reviewResult.value = null
  try {
    reviewResult.value = await registerReviewFromReceipt(
      receipt.value, reviewPredId.value, reviewConclusion.value,
    )
    note.value = reviewResult.value.message
  } finally {
    registering.value = false
  }
}

onMounted(() => loadReceipt())
</script>

<style scoped>
.entity-access { border-top: 2px solid var(--border); margin-top: 16px; padding-top: 12px; }
.access-note { color: var(--muted); font-size: 13px; }
.access-body { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); }
.access-panel { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 14px; }
.access-meta { display: grid; grid-template-columns: 84px 1fr; gap: 4px 8px; font-size: 13px; }
.access-meta dt { color: var(--muted); }
.access-meta dd { margin: 0; }
.masked-body, .read-result { background: #f4f6f5; border: 1px solid var(--border); border-radius: 6px; padding: 8px; font-size: 13px; white-space: pre-wrap; word-break: break-all; }
.read-plain { font-size: 13px; color: #17623f; }
.position-list { list-style: none; margin: 10px 0 0; padding: 0; display: grid; gap: 8px; }
.position-line { display: grid; grid-template-columns: 52px 1fr; gap: 2px 8px; font-size: 13px; align-items: center; }
.position-state { font-weight: 600; }
.position-state.is-visible { color: #17623f; }
.position-state.is-masked { color: #8a5a12; }
.position-reason { grid-column: 2; color: var(--muted); }
.position-line .btn { grid-column: 2; justify-self: start; }
.masked-hint { color: #8a5a12; font-size: 12px; }
.access-table { font-size: 12px; margin-bottom: 10px; }
.check-text { font-size: 12px; color: var(--muted); margin-left: 8px; }
.review-result { margin-top: 10px; font-size: 13px; }
</style>
