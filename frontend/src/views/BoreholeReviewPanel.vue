<template>
  <section class="bh-review-panel" data-testid="borehole-review-panel">
    <div class="bhrp-head">
      <h3>钻孔孔段复核详情</h3>
      <div class="bhrp-controls">
        <input v-model="boreholeId" class="bhrp-input" data-testid="bhrp-borehole"
               placeholder="钻孔编号，如 K42" @keyup.enter="load" />
        <button class="btn" type="button" data-testid="bhrp-refresh" :disabled="loading" @click="load">
          {{ loading ? '加载中…' : '查询复核详情' }}
        </button>
        <RouterLink class="btn primary" :to="`/section-review?borehole=${encodeURIComponent(boreholeId)}`"
                    data-testid="bhrp-open-workspace">
          前往岩样孔段复核
        </RouterLink>
      </div>
    </div>

    <p v-if="errorMessage" class="bhrp-error" role="alert" data-testid="bhrp-error">{{ errorMessage }}</p>

    <div v-if="bundle" class="bhrp-body">
      <div v-if="plan.length" class="bhrp-plan" data-testid="bhrp-plan">
        <span v-for="section in plan" :key="section.key" class="bhrp-plan-tag">
          孔段 {{ section.label }}
        </span>
        <span class="bhrp-corr-count">深度更正 {{ bundle.depth_corrections.length }} 项</span>
      </div>

      <div v-if="!reviews.length" class="bhrp-empty" data-testid="bhrp-empty">
        钻孔 {{ boreholeId }} 暂无已提交的孔段复核。
      </div>

      <article v-for="review in reviews" :key="review.id" class="bhrp-card"
               :data-testid="`bhrp-review-${review.id}`">
        <header>
          <strong>{{ review.review_no }}</strong>
          <span class="bhrp-badge bhrp-section">{{ review.interval.label }}</span>
          <span class="bhrp-badge" :class="review.basis === 'legacy' ? 'bhrp-warn' : 'bhrp-ok'">
            {{ review.basis_label }}
          </span>
          <span class="bhrp-total">实际岩芯总长 <strong>{{ review.total_length_cm }}</strong> cm
            （{{ review.total_length_m }}m）</span>
        </header>
        <div class="bhrp-line">
          <span class="bhrp-label">采用有效样芯（{{ review.adopted.length }}）：</span>
          <span v-for="a in review.adopted" :key="a.code" class="bhrp-chip bhrp-chip-ok"
                :data-testid="`bhrp-adopted-${a.code}`">
            {{ a.code }}｜{{ a.depth_label }}｜{{ a.length_cm }}cm
          </span>
          <span v-if="!review.adopted.length" class="bhrp-muted">无</span>
        </div>
        <div class="bhrp-line">
          <span class="bhrp-label">服务端排除（{{ review.excluded.length }}）：</span>
          <span v-for="e in review.excluded" :key="e.code" class="bhrp-chip bhrp-chip-ex"
                :data-testid="`bhrp-excluded-${e.code}`" :title="e.reason">
            {{ e.code }}｜{{ e.reason_code }}｜{{ e.length_cm }}cm
          </span>
          <span v-if="!review.excluded.length" class="bhrp-muted">无（全部合格）</span>
        </div>
        <div v-if="review.c7_transfer" class="bhrp-transfer"
             :data-testid="`bhrp-transfer-${review.id}`">
          C7 转段结论：{{ review.c7_transfer.status }}；
          更正 {{ review.c7_transfer.correction_id }}（{{ review.c7_transfer.old_depth_label }}
          → {{ review.c7_transfer.new_depth_label }}）；目标孔段
          {{ review.c7_transfer.target_section_label }}。
          <template v-if="review.c7_transfer.claimed_by_review_no">
            已由 {{ review.c7_transfer.claimed_by_review_no }} 领用计入。
          </template>
          <div class="bhrp-transfer-note">{{ review.c7_transfer.note }}</div>
        </div>
      </article>

      <div v-if="bundle.core_claims.length" class="bhrp-claims" data-testid="bhrp-claims">
        <strong>领用记录：</strong>
        <span v-for="claim in bundle.core_claims" :key="claim.claim_no" class="bhrp-chip">
          {{ claim.claim_no }}：{{ claim.core_code }} @ {{ claim.depth_label }}
          （{{ claim.section_label }}）— {{ claim.status }}
          <template v-if="claim.review_no">／{{ claim.review_no }}</template>
        </span>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { boreholeSectionReviews, SectionReviewError, type Review, type ReviewBundle } from '@/api/section-review'

const boreholeId = ref('K42')
const loading = ref(false)
const errorMessage = ref('')
const bundle = ref<ReviewBundle | null>(null)

const reviews = ref<Review[]>([])
const plan = ref<NonNullable<ReviewBundle['section_plan']>>([])

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await boreholeSectionReviews(boreholeId.value.trim())
    bundle.value = data
    reviews.value = data.section_reviews
    plan.value = data.section_plan ?? []
  } catch (error) {
    bundle.value = null
    reviews.value = []
    if (error instanceof SectionReviewError) errorMessage.value = error.message
    else if (error instanceof Error) errorMessage.value = error.message
    else errorMessage.value = '孔段复核详情读取失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.bh-review-panel {
  margin: 12px 0;
  padding: 12px 16px;
  background: #fff;
  border: 1px solid #bbf7d0;
  border-radius: 8px;
}
.bhrp-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.bhrp-head h3 { margin: 0; font-size: 15px; }
.bhrp-controls { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.bhrp-input { border: 1px solid var(--border, #d8dee6); border-radius: 6px; padding: 6px 10px; font-size: 13px; width: 130px; }
.bhrp-error { color: #b42318; font-size: 13px; margin: 6px 0; }
.bhrp-plan { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 10px; font-size: 12.5px; }
.bhrp-plan-tag { background: #dcfce7; color: #166534; border-radius: 10px; padding: 2px 10px; font-weight: 600; }
.bhrp-corr-count { color: #92400e; background: #fef3c7; border-radius: 10px; padding: 2px 10px; }
.bhrp-empty, .bhrp-muted { color: var(--muted, #64748b); font-size: 12.5px; }
.bhrp-card { border: 1px solid var(--border, #d8dee6); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; background: #fbfdff; }
.bhrp-card header { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 8px; }
.bhrp-badge { display: inline-block; padding: 1px 8px; border-radius: 10px; font-size: 11px; font-weight: 600; background: #e5e7eb; color: #374151; }
.bhrp-section { background: #dbeafe; color: #1e40af; }
.bhrp-ok { background: #dcfce7; color: #166534; }
.bhrp-warn { background: #fef3c7; color: #92400e; }
.bhrp-total { margin-left: auto; font-size: 13px; }
.bhrp-line { display: flex; gap: 6px; align-items: flex-start; flex-wrap: wrap; font-size: 12.5px; margin-bottom: 6px; }
.bhrp-label { color: var(--muted, #64748b); min-width: 150px; padding-top: 2px; }
.bhrp-chip { display: inline-block; border-radius: 6px; padding: 2px 8px; font-size: 12px; font-weight: 600; }
.bhrp-chip-ok { background: #dcfce7; color: #166534; }
.bhrp-chip-ex { background: #fee2e2; color: #991b1b; }
.bhrp-transfer { background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; padding: 8px 10px; font-size: 12.5px; color: #78350f; line-height: 1.7; }
.bhrp-transfer-note { color: #92400e; margin-top: 4px; }
.bhrp-claims { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 12.5px; border-top: 1px dashed #e2e8f0; padding-top: 8px; }
</style>
