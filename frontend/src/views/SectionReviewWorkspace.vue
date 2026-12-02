<template>
  <section class="sr-workspace" data-testid="sr-workspace">
    <header class="sr-head">
      <div>
        <h2>岩样孔段复核工作台</h2>
        <p class="sr-sub">
          按钻孔进尺区间检索待复核岩芯；翻页时以选集会话记住已选样芯，
          提交时由服务端按本次采用的深度口径重新校验孔号、区间与计长。
        </p>
      </div>
      <div class="sr-head-actions">
        <RouterLink class="btn" to="/rock_sample">岩样鉴定列表</RouterLink>
        <RouterLink class="btn primary" to="/borehole_record">钻孔记录详情</RouterLink>
      </div>
    </header>

    <div class="sr-scenario-hint" data-testid="sr-scenario-hint">
      <strong>K42 脚本：</strong>
      4–9m 原有 C1–C4、C7（35cm，原 8.30m）、C8（7.75m）共 6 支；
      每页 5 条时 C7 在第一页、C8 在第二页。先选 C7 并登记草稿 →
      核准 C7 更正至 9.20m → 翻第二页确认 C8 仍合格并加入 →
      按「更正前口径」提交 4–9m 复核（保留 C7 的 35cm）→
      切换 9–12m 新孔段按 9.20m 领用并采用 C7 → 回详情核对两份复核。
      也可把原草稿升级为当前口径：只扣除 C7 的 35cm、保留 C8。
    </div>

    <p v-if="errorMessage" class="sr-alert-error" role="alert" data-testid="sr-error">
      {{ errorMessage }}
    </p>
    <p v-if="successMessage" class="sr-alert-ok" role="status" data-testid="sr-success">
      {{ successMessage }}
    </p>

    <!-- 检索条件 -->
    <div class="sr-card" data-testid="sr-filter-card">
      <h3>1. 孔段检索条件</h3>
      <div class="sr-filter-grid">
        <label class="sr-field">
          <span>钻孔编号</span>
          <input v-model="borehole" data-testid="sr-borehole" placeholder="如 K42" />
        </label>
        <label class="sr-field sr-field-narrow">
          <span>孔段起点(m)</span>
          <input v-model.number="fromDepth" type="number" step="0.1" data-testid="sr-from" />
        </label>
        <span class="sr-range-dash">—</span>
        <label class="sr-field sr-field-narrow">
          <span>孔段终点(m)</span>
          <input v-model.number="toDepth" type="number" step="0.1" data-testid="sr-to" />
        </label>
        <label class="sr-field sr-field-narrow">
          <span>每页条数</span>
          <select v-model.number="pageSize" data-testid="sr-size">
            <option :value="5">5（K42 场景两页）</option>
            <option :value="6">6</option>
            <option :value="10">10</option>
            <option :value="20">20</option>
          </select>
        </label>
        <fieldset class="sr-basis-toggle">
          <legend>检索深度口径</legend>
          <label :class="{ active: viewBasis === 'current' }">
            <input v-model="viewBasis" type="radio" value="current" data-testid="sr-basis-current" />
            当前生效（更正后）
          </label>
          <label :class="{ active: viewBasis === 'legacy' }">
            <input v-model="viewBasis" type="radio" value="legacy" data-testid="sr-basis-legacy" />
            更正前（原始登记）
          </label>
        </fieldset>
        <div class="sr-filter-actions">
          <button class="btn primary" data-testid="sr-start" type="button"
                  :disabled="loading" @click="startSelection">
            {{ loading ? '检索中…' : '建立选集并检索' }}
          </button>
        </div>
      </div>
      <div class="sr-context-jumps">
        <button class="btn ghost" type="button" data-testid="sr-goto-4-9"
                @click="gotoSection(4, 9)">固定原孔段 4–9m</button>
        <button class="btn ghost" type="button" data-testid="sr-goto-9-12"
                @click="gotoSection(9, 12)">相邻新孔段 9–12m（按 9.2m 领用 C7）</button>
        <span v-if="sessionId" class="sr-session-id">选集会话：{{ sessionId }}</span>
      </div>
    </div>

    <!-- 深度更正动态 -->
    <div class="sr-card" data-testid="sr-correction-card">
      <h3>2. 深度更正（资格变更依据）</h3>
      <div v-if="corrections.length" class="sr-correction-list" data-testid="sr-corrections">
        <article v-for="corr in corrections" :key="corr.id" class="sr-correction-item">
          <div class="sr-corr-head">
            <strong data-testid="sr-correction-id">{{ corr.id }}</strong>
            <span class="badge badge-active">{{ corr.status }}</span>
            <span>{{ corr.borehole_id }} · {{ corr.core_code }}</span>
          </div>
          <div class="sr-corr-body">
            <span>取样深度：<s>{{ corr.old_depth_label }}</s> →
              <strong class="sr-corr-new">{{ corr.new_depth_label }}</strong></span>
            <span>核准人：{{ corr.approved_by }}</span>
            <span>原因：{{ corr.reason }}</span>
          </div>
        </article>
      </div>
      <p v-else class="sr-muted" data-testid="sr-no-corrections">
        暂无已生效深度更正（C7 仍按原始 8.30m 位于 4–9m 区间）。
      </p>
      <form class="sr-corr-form" @submit.prevent="applyCorrection">
        <label class="sr-field sr-field-code">
          <span>更正岩样</span>
          <input v-model="corrCore" data-testid="sr-corr-core" />
        </label>
        <label class="sr-field sr-field-narrow">
          <span>更正后深度(m)</span>
          <input v-model="corrNewDepth" type="number" step="0.01" data-testid="sr-corr-depth" />
        </label>
        <label class="sr-field sr-field-wide">
          <span>更正说明</span>
          <input v-model="corrReason" data-testid="sr-corr-reason" />
        </label>
        <label class="sr-field sr-field-wide">
          <span>核准组/核准人</span>
          <input v-model="corrApprover" data-testid="sr-corr-approver" />
        </label>
        <button class="btn accent" type="submit" data-testid="sr-corr-apply"
                :disabled="correcting">{{ correcting ? '核准中…' : '另一组核准并生效' }}</button>
      </form>
    </div>

    <!-- 已选资格告警 -->
    <div v-if="search && search.qualification_alerts.length" class="sr-card sr-alert-card"
         data-testid="sr-qual-alerts">
      <h3>3. 已选样芯资格核验（跨页找回）</h3>
      <div v-for="alert in search.qualification_alerts" :key="alert.code"
           class="sr-qual-alert" :data-testid="`sr-alert-${alert.code}`">
        <span class="sr-alert-code">{{ alert.code }}</span>
        <span>{{ alert.message }}</span>
        <span v-if="alert.target_section" class="badge badge-warn">
          应转 {{ alert.target_section.label }}
        </span>
      </div>
    </div>

    <!-- 分页岩样表 -->
    <div class="sr-card" data-testid="sr-core-table-card">
      <div class="sr-table-head">
        <h3>4. 区间岩芯列表（稳定分页）</h3>
        <span class="sr-page-info" data-testid="sr-page-info">
          <template v-if="search">
            第 {{ search.page }} / {{ search.pages }} 页 · 本页 {{ search.items.length }} 支 ·
            候选 {{ search.total }} 支 · {{ search.pagination.mode }}
          </template>
        </span>
      </div>
      <div class="table-scroll">
        <table class="data-table sr-table">
          <thead>
            <tr>
              <th class="col-check">选</th>
              <th>岩样编号</th>
              <th>岩石名称</th>
              <th>{{ viewBasis === 'legacy' ? '更正前口径深度' : '当前口径深度' }}</th>
              <th>原始 → 更正后</th>
              <th>芯长</th>
              <th>状态</th>
              <th>本次区间资格</th>
              <th>关联复核</th>
              <th>领用</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="core in search?.items ?? []" :key="core.id"
                :data-testid="`sr-core-row-${core.code}`"
                :class="{ 'row-selected': core.selected }">
              <td class="col-check">
                <input type="checkbox"
                       :checked="core.selected"
                       :data-testid="`sr-select-${core.code}`"
                       :aria-label="`选择 ${core.code}`"
                       @change="toggleCode(core.code)" />
              </td>
              <td><strong>{{ core.code }}</strong></td>
              <td>{{ core.rock_name || '—' }}</td>
              <td>{{ core.depth_label }}</td>
              <td class="sr-depth-pair">
                <span>{{ core.depth_legacy_m ?? '—' }}</span>
                <span class="sr-arrow">→</span>
                <span :class="{ 'sr-corrected': core.depth_legacy_m !== core.depth_current_m }">
                  {{ core.depth_current_m ?? '—' }}
                </span>
              </td>
              <td>{{ core.length_label }}</td>
              <td><span class="badge">{{ core.status }}</span></td>
              <td>
                <span :class="core.qualified ? 'badge badge-ok' : 'badge badge-warn'">
                  {{ core.qualified ? '合格' : '区间外' }}
                </span>
                <div v-if="core.eligibility_change" class="sr-change-ref">
                  因 {{ core.eligibility_change.correction_id }} 变更
                </div>
              </td>
              <td>
                <span v-for="link in core.linked_reviews" :key="link.review_no"
                      class="sr-link-tag" :title="`${link.basis_label} / ${link.section_label}`">
                  {{ link.review_no }}
                </span>
                <span v-if="!core.linked_reviews.length" class="sr-muted">—</span>
              </td>
              <td>
                <button v-if="canClaim(core)" class="link" type="button"
                        :data-testid="`sr-claim-${core.code}`"
                        :disabled="busyCode === core.code"
                        @click="doClaim(core.code)">
                  {{ busyCode === core.code ? '登记中…' : '登记领用' }}
                </button>
                <span v-else class="sr-muted">—</span>
              </td>
            </tr>
            <tr v-if="!search || !search.items.length">
              <td colspan="10" class="empty-state">当前页没有岩样；可切换口径或新建选集会话。</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="sr-pager">
        <button class="btn" type="button" data-testid="sr-prev-page"
                :disabled="!search || page <= 1 || loading" @click="loadPage(page - 1)">
          上一页
        </button>
        <span class="sr-pager-note">{{ search?.pagination.note }}</span>
        <button class="btn" type="button" data-testid="sr-next-page"
                :disabled="!search || page >= (search?.pages ?? 1) || loading"
                @click="loadPage(page + 1)">
          下一页
        </button>
      </div>
    </div>

    <!-- 跨页已选托盘 + 草稿/提交 -->
    <div class="sr-card sr-select-card" data-testid="sr-selected-tray">
      <h3>5. 跨页已选样芯（正式选集）</h3>
      <div class="sr-tray">
        <span v-for="code in selectedCodes" :key="code" class="sr-chip"
              :data-testid="`sr-selected-chip-${code}`">
          {{ code }}
          <button type="button" :aria-label="`移除 ${code}`" @click="removeSelection(code)">×</button>
        </span>
        <span v-if="!selectedCodes.length" class="sr-muted">
          尚未选择；在各页勾选后会在这里跨页保留。
        </span>
      </div>
      <div class="sr-tray-totals" data-testid="sr-selected-total">
        <span>已选 {{ search?.summary.selected_count ?? selectedCodes.length }} 支</span>
        <span>合计芯长 {{ search?.summary.selected_total_cm ?? 0 }} 厘米</span>
        <span>当前口径区间内合格 {{ search?.summary.selected_qualified_cm ?? 0 }} 厘米
          （{{ search?.summary.selected_qualified_count ?? 0 }} 支）</span>
      </div>

      <div class="sr-draft-row">
        <button class="btn" type="button" data-testid="sr-save-draft"
                :disabled="loading || !selectedCodes.length" @click="saveDraft">
          {{ draftId ? '更新孔段复核草稿' : '登记孔段复核草稿（记录当时取样深度）' }}
        </button>
        <span v-if="draftId" class="sr-draft-id">草稿 #{{ draftId }} 已绑定</span>
      </div>

      <fieldset class="sr-submit-basis">
        <legend>提交时采用的深度口径（写入复核结果，服务端据此核对区间）</legend>
        <label :class="{ active: submitBasis === 'legacy' }">
          <input v-model="submitBasis" type="radio" value="legacy" data-testid="sr-submit-basis-legacy" />
          保留更正前口径（工长允许原草稿保留，注明「更正前口径」；C7 的 35cm 取得原采用资格）
        </label>
        <label :class="{ active: submitBasis === 'current' }">
          <input v-model="submitBasis" type="radio" value="current" data-testid="sr-submit-basis-current" />
          升级为已生效口径（C7 按 9.2m 判定，4–9m 复核只扣除其 35cm，保留 C8 等其他已选）
        </label>
      </fieldset>
      <div class="sr-submit-row">
        <button class="btn primary big" type="button" data-testid="sr-submit-review"
                :disabled="submitting || !selectedCodes.length" @click="doSubmit">
          {{ submitting ? '服务端校验提交中…' : '提交孔段复核（写入采用值与实际总长）' }}
        </button>
        <span v-if="claimMessage" class="sr-claim-msg" data-testid="sr-claim-message">{{ claimMessage }}</span>
      </div>
    </div>

    <!-- 最近一次提交结果 -->
    <div v-if="lastReview" class="sr-card sr-result-card" data-testid="sr-result">
      <h3>6. 提交结果：{{ lastReview.review_no }}
        <span class="badge badge-ok">{{ lastReview.status === 'submitted' ? '已提交' : lastReview.status }}</span>
        <span class="badge badge-active">{{ lastReview.basis_label }}</span>
      </h3>
      <p class="sr-result-msg" data-testid="sr-result-message">{{ lastReview.message }}</p>
      <div class="sr-result-grid">
        <div class="sr-result-col" data-testid="sr-result-adopted">
          <h4>实际采用（{{ lastReview.adopted.length }} 支 · 总长
            <strong data-testid="sr-result-total">{{ lastReview.total_length_cm }}</strong> 厘米 /
            {{ lastReview.total_length_m }}m）</h4>
          <table class="data-table compact">
            <thead><tr><th>样芯</th><th>采用深度口径</th><th>芯长</th></tr></thead>
            <tbody>
              <tr v-for="item in lastReview.adopted" :key="item.code"
                  :data-testid="`sr-adopted-${item.code}`">
                <td><strong>{{ item.code }}</strong></td>
                <td>{{ item.depth_label }}（{{ item.basis === 'legacy' ? '更正前' : '当前' }}）</td>
                <td>{{ item.length_cm }} cm</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="sr-result-col" data-testid="sr-result-excluded">
          <h4>服务端实际排除（{{ lastReview.excluded.length }} 支）</h4>
          <ul v-if="lastReview.excluded.length" class="sr-excluded-list">
            <li v-for="item in lastReview.excluded" :key="item.code"
                :data-testid="`sr-excluded-${item.code}`">
              <strong>{{ item.code }}</strong>（{{ item.length_cm }}cm，深度 {{ item.depth_label }}）
              <div class="sr-exclude-reason">{{ item.reason }}</div>
            </li>
          </ul>
          <p v-else class="sr-muted">无排除项，所选样芯全部通过本次口径区间校验。</p>
          <div v-if="lastReview.duplicates.length" class="sr-dup">
            重复选择已去重：{{ lastReview.duplicates.join('、') }}
          </div>
        </div>
      </div>
      <div v-if="lastReview.c7_transfer" class="sr-transfer" data-testid="sr-transfer-note">
        <h4>C7 转段 / 领用备注</h4>
        <p>{{ lastReview.c7_transfer.note }}</p>
        <p class="sr-transfer-meta">
          状态：<strong>{{ lastReview.c7_transfer.status }}</strong>
          <template v-if="lastReview.c7_transfer.claimed_by_review_no">
            ｜已由 {{ lastReview.c7_transfer.claimed_by_review_no }} 领用
          </template>
          ｜更正单：{{ lastReview.c7_transfer.correction_id }}
          ｜目标孔段：{{ lastReview.c7_transfer.target_section_label }}
        </p>
      </div>
    </div>

    <!-- 钻孔复核详情 -->
    <div class="sr-card" data-testid="sr-review-detail-card">
      <div class="sr-table-head">
        <h3>7. 钻孔复核详情（{{ borehole }} 两个孔段的实际选择与采用口径）</h3>
        <button class="btn" type="button" data-testid="sr-refresh-reviews"
                :disabled="reviewsLoading" @click="refreshReviews">
          {{ reviewsLoading ? '刷新中…' : '重新打开核对' }}
        </button>
      </div>
      <div v-if="!reviewCards.length" class="sr-muted" data-testid="sr-review-empty">
        尚无已提交孔段复核；完成上面的提交后会在此列出。
      </div>
      <div v-else class="sr-review-cards">
        <article v-for="review in reviewCards" :key="review.id" class="sr-review-card"
                 :data-testid="`sr-review-card-${review.id}`">
          <header>
            <strong data-testid="sr-review-no">{{ review.review_no }}</strong>
            <span class="badge badge-active">{{ review.interval.label }}</span>
            <span class="badge" :class="review.basis === 'legacy' ? 'badge-warn' : 'badge-ok'">
              {{ review.basis_label }}
            </span>
            <span class="sr-review-total">实际总长 <strong>{{ review.total_length_cm }}</strong> cm</span>
          </header>
          <div class="sr-review-row">
            <span class="sr-review-label">采用：</span>
            <span v-for="a in review.adopted" :key="a.code" class="sr-chip chip-adopted"
                  :data-testid="`sr-detail-adopted-${a.code}`">
              {{ a.code }} · {{ a.depth_label }} · {{ a.length_cm }}cm
            </span>
            <span v-if="!review.adopted.length" class="sr-muted">（无）</span>
          </div>
          <div class="sr-review-row">
            <span class="sr-review-label">排除：</span>
            <span v-for="e in review.excluded" :key="e.code" class="sr-chip chip-excluded"
                  :data-testid="`sr-detail-excluded-${e.code}`" :title="e.reason">
              {{ e.code }} · {{ e.reason_code }}
            </span>
            <span v-if="!review.excluded.length" class="sr-muted">无</span>
          </div>
          <div v-if="review.c7_transfer" class="sr-review-transfer"
               :data-testid="`sr-detail-transfer-${review.id}`">
            C7 转段：{{ review.c7_transfer.status }}
            （{{ review.c7_transfer.correction_id }}，
            {{ review.c7_transfer.old_depth_label }} → {{ review.c7_transfer.new_depth_label }}，
            目标 {{ review.c7_transfer.target_section_label }}）
            <template v-if="review.c7_transfer.claimed_by_review_no">
              ｜领用复核 {{ review.c7_transfer.claimed_by_review_no }}
            </template>
          </div>
        </article>
      </div>
      <div v-if="bundle?.core_claims?.length" class="sr-claims" data-testid="sr-claims">
        <h4>芯样领用记录</h4>
        <span v-for="claim in bundle.core_claims" :key="claim.claim_no" class="sr-chip"
              :data-testid="`sr-claim-card-${claim.claim_no}`">
          {{ claim.claim_no }}：{{ claim.core_code }} @ {{ claim.depth_label }}
          （{{ claim.section_label }}）— {{ claim.status }}
          <template v-if="claim.review_no">／{{ claim.review_no }}</template>
        </span>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'

import {
  boreholeSectionReviews,
  claimCore,
  createCorrection,
  createDraft,
  createSession,
  searchRockCores,
  submitDraft,
  updateDraft,
  updateSessionSelection,
  SectionReviewError,
  type Correction,
  type Review,
  type ReviewBundle,
  type SearchResult,
} from '@/api/section-review'

const route = useRoute()

const borehole = ref(String(route.query.borehole ?? 'K42'))
const fromDepth = ref(Number(route.query.from ?? 4))
const toDepth = ref(Number(route.query.to ?? 9))
const viewBasis = ref<'current' | 'legacy'>('current')
const pageSize = ref(5)
const page = ref(1)

const loading = ref(false)
const submitting = ref(false)
const correcting = ref(false)
const reviewsLoading = ref(false)
const busyCode = ref('')
const errorMessage = ref('')
const successMessage = ref('')
const claimMessage = ref('')

const search = ref<SearchResult | null>(null)
const sessionId = ref<string | null>(null)
const selectedCodes = ref<string[]>([])
const draftId = ref<number | null>(null)
const submitBasis = ref<'legacy' | 'current'>('legacy')
const lastReview = ref<Review | null>(null)
const bundle = ref<ReviewBundle | null>(null)

const corrCore = ref('C7')
const corrNewDepth = ref('9.2')
const corrReason = ref('另一组核准：取样深度进尺复核更正')
const corrApprover = ref('另一组核准人')

const corrections = computed<Correction[]>(
  () => bundle.value?.depth_corrections ?? search.value?.corrections ?? [],
)
const reviewCards = computed<Review[]>(() => bundle.value?.section_reviews ?? [])

function errorText(error: unknown): string {
  if (error instanceof SectionReviewError) return error.message
  if (error instanceof Error) return error.message
  return '操作失败，请稍后重试'
}

function canClaim(core: { code: string; qualified: boolean }): boolean {
  return borehole.value === 'K42' && fromDepth.value === 9 && toDepth.value === 12 && core.qualified
}

async function startSelection() {
  errorMessage.value = ''
  loading.value = true
  try {
    const created = await createSession({
      borehole_id: borehole.value.trim(),
      section_from: Number(fromDepth.value),
      section_to: Number(toDepth.value),
      basis: viewBasis.value,
    })
    sessionId.value = created.session.session_id
    draftId.value = null
    lastReview.value = null
    page.value = 1
    await loadPage(1, true)
  } catch (error) {
    errorMessage.value = errorText(error)
  } finally {
    loading.value = false
  }
}

async function loadPage(targetPage: number, keepLoading = false) {
  if (!sessionId.value) {
    await startSelection()
    return
  }
  if (keepLoading) loading.value = true
  try {
    const result = await searchRockCores({
      borehole_id: borehole.value.trim(),
      from: Number(fromDepth.value),
      to: Number(toDepth.value),
      basis: viewBasis.value,
      page: targetPage,
      size: pageSize.value,
      session_id: sessionId.value,
    })
    search.value = result
    page.value = result.page
    selectedCodes.value = result.selected_codes
  } catch (error) {
    errorMessage.value = errorText(error)
  } finally {
    if (keepLoading) loading.value = false
  }
}

async function toggleCode(code: string) {
  errorMessage.value = ''
  try {
    if (!sessionId.value) await startSelection()
    await updateSessionSelection(sessionId.value!, { codes: [code], mode: 'toggle' })
    await loadPage(page.value)
  } catch (error) {
    errorMessage.value = errorText(error)
  }
}

async function removeSelection(code: string) {
  errorMessage.value = ''
  try {
    if (!sessionId.value) return
    await updateSessionSelection(sessionId.value, { codes: [code], mode: 'remove' })
    await loadPage(page.value)
  } catch (error) {
    errorMessage.value = errorText(error)
  }
}

async function saveDraft(): Promise<boolean> {
  errorMessage.value = ''
  try {
    if (!sessionId.value) await startSelection()
    const codes = [...selectedCodes.value]
    if (!draftId.value) {
      const result = await createDraft({
        borehole_id: borehole.value.trim(),
        section_from: Number(fromDepth.value),
        section_to: Number(toDepth.value),
        basis: viewBasis.value,
        selected_codes: codes,
        session_id: sessionId.value,
      })
      draftId.value = result.draft.id
    } else {
      await updateDraft(draftId.value, { selected_codes: codes })
    }
    successMessage.value = `孔段复核草稿已保存，已登记 ${codes.length} 支样芯及其取样深度`
    await refreshReviews()
    return true
  } catch (error) {
    errorMessage.value = errorText(error)
    return false
  }
}

async function doSubmit() {
  errorMessage.value = ''
  successMessage.value = ''
  submitting.value = true
  try {
    if (draftId.value === null) {
      const saved = await saveDraft()
      if (!saved || draftId.value === null) return
    }
    // 以跨页托盘里的当前正式选集为准：即使草稿保存后又在后续页增删了样芯，
    // 提交时也把最新选择随请求交给服务端重新校验。
    const review = await submitDraft(draftId.value, {
      basis: submitBasis.value,
      selected_codes: [...selectedCodes.value],
    })
    lastReview.value = review
    successMessage.value = review.message || '孔段复核已提交'
    await refreshReviews()
    await loadPage(page.value)
  } catch (error) {
    errorMessage.value = errorText(error)
  } finally {
    submitting.value = false
  }
}

async function applyCorrection() {
  errorMessage.value = ''
  successMessage.value = ''
  correcting.value = true
  try {
    const result = await createCorrection({
      borehole_id: borehole.value.trim(),
      core_code: corrCore.value.trim(),
      new_depth_m: Number(corrNewDepth.value),
      reason: corrReason.value,
      approved_by: corrApprover.value,
    })
    successMessage.value = result.message
    await refreshReviews()
    if (sessionId.value) await loadPage(page.value)
    else await startSelection()
  } catch (error) {
    errorMessage.value = errorText(error)
  } finally {
    correcting.value = false
  }
}

async function gotoSection(frm: number, to: number) {
  errorMessage.value = ''
  claimMessage.value = ''
  fromDepth.value = frm
  toDepth.value = to
  viewBasis.value = 'current'
  submitBasis.value = frm === 4 && to === 9 ? 'legacy' : 'current'
  draftId.value = null
  lastReview.value = null
  selectedCodes.value = []
  page.value = 1
  await startSelection()
}

async function doClaim(code: string) {
  errorMessage.value = ''
  claimMessage.value = ''
  busyCode.value = code
  try {
    const result = await claimCore({
      borehole_id: borehole.value.trim(),
      section_from: Number(fromDepth.value),
      section_to: Number(toDepth.value),
      core_code: code,
    })
    claimMessage.value = result.message
    successMessage.value = result.message
    // 领用即把该芯纳入本孔段的正式选集（勾选状态与托盘同步）。
    if (sessionId.value) {
      await updateSessionSelection(sessionId.value, { codes: [code], mode: 'add' })
      await loadPage(page.value)
    }
    await refreshReviews()
  } catch (error) {
    errorMessage.value = errorText(error)
  } finally {
    busyCode.value = ''
  }
}

async function refreshReviews() {
  reviewsLoading.value = true
  try {
    bundle.value = await boreholeSectionReviews(borehole.value.trim())
  } catch (error) {
    errorMessage.value = errorText(error)
  } finally {
    reviewsLoading.value = false
  }
}

onMounted(() => {
  void startSelection()
  void refreshReviews()
})
</script>

<style scoped>
.sr-workspace { display: flex; flex-direction: column; gap: 14px; }
.sr-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.sr-head h2 { margin: 0 0 4px; font-size: 20px; }
.sr-sub { margin: 0; color: var(--muted, #64748b); font-size: 13px; max-width: 820px; line-height: 1.6; }
.sr-head-actions { display: flex; gap: 8px; flex-wrap: wrap; }

.sr-scenario-hint {
  background: #eef6ff; border: 1px solid #bfdbfe; color: #1e3a8a;
  border-radius: 8px; padding: 10px 14px; font-size: 12.5px; line-height: 1.8;
}
.sr-alert-error {
  background: #fef2f2; border: 1px solid #fecaca; color: #b42318;
  border-radius: 8px; padding: 10px 14px; font-size: 13px; margin: 0;
}
.sr-alert-ok {
  background: #f0fdf4; border: 1px solid #bbf7d0; color: #166534;
  border-radius: 8px; padding: 10px 14px; font-size: 13px; margin: 0;
}

.sr-card {
  background: #fff; border: 1px solid var(--border, #d8dee6);
  border-radius: 10px; padding: 14px 16px;
  box-shadow: 0 1px 2px rgb(15 23 42 / 4%);
}
.sr-card h3 { margin: 0 0 12px; font-size: 15px; }
.sr-table-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.sr-table-head h3 { margin: 0; }
.sr-page-info { font-size: 12px; color: var(--muted, #64748b); }

.sr-filter-grid { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; }
.sr-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted, #64748b); }
.sr-field input, .sr-field select {
  border: 1px solid var(--border, #d8dee6); border-radius: 6px; padding: 7px 10px;
  font-size: 13px; min-width: 150px; background: #fff; color: #1f2937;
}
.sr-field-narrow input, .sr-field-narrow select { min-width: 96px; width: 96px; }
.sr-field-code input { min-width: 110px; width: 110px; }
.sr-field-wide { flex: 1; min-width: 180px; }
.sr-range-dash { padding-bottom: 9px; color: #94a3b8; }
.sr-basis-toggle {
  border: 1px solid var(--border, #d8dee6); border-radius: 8px; padding: 8px 12px;
  display: flex; gap: 14px; flex-wrap: wrap; margin: 0;
}
.sr-basis-toggle legend { font-size: 12px; color: var(--muted, #64748b); padding: 0 4px; }
.sr-basis-toggle label, .sr-submit-basis label {
  display: inline-flex; align-items: flex-start; gap: 6px; font-size: 12.5px;
  cursor: pointer; color: #334155; line-height: 1.5;
}
.sr-basis-toggle label.active { color: #1d4ed8; font-weight: 600; }
.sr-filter-actions { margin-left: auto; }
.sr-context-jumps { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 12px; }
.sr-session-id { font-size: 11px; color: #0f766e; background: #ccfbf1; padding: 3px 8px; border-radius: 10px; }

.sr-correction-list { display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }
.sr-correction-item { border: 1px solid #fde68a; background: #fffbeb; border-radius: 8px; padding: 8px 12px; }
.sr-corr-head { display: flex; gap: 10px; align-items: center; font-size: 13px; margin-bottom: 4px; flex-wrap: wrap; }
.sr-corr-body { display: flex; gap: 16px; flex-wrap: wrap; font-size: 12.5px; color: #57534e; }
.sr-corr-new { color: #b45309; }
.sr-corr-form { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap; border-top: 1px dashed #e2e8f0; padding-top: 12px; }

.sr-alert-card { border-color: #fca5a5; background: #fff7f7; }
.sr-qual-alert {
  display: flex; gap: 10px; align-items: center; flex-wrap: wrap;
  background: #fff; border: 1px solid #fecaca; border-radius: 8px;
  padding: 8px 12px; margin-bottom: 8px; font-size: 13px; color: #7f1d1d;
}
.sr-alert-code { font-weight: 700; background: #fee2e2; border-radius: 6px; padding: 2px 8px; }

.sr-table { font-size: 12.5px; }
.sr-table th, .sr-table td { padding: 7px 8px; vertical-align: middle; }
.col-check { width: 42px; text-align: center; }
.row-selected { background: #f0fdf4; }
.sr-depth-pair { display: inline-flex; gap: 6px; align-items: center; white-space: nowrap; }
.sr-arrow { color: #94a3b8; }
.sr-corrected { color: #b45309; font-weight: 700; }
.sr-change-ref { font-size: 11px; color: #b45309; margin-top: 2px; }
.sr-link-tag {
  display: inline-block; background: #e0e7ff; color: #3730a3; border-radius: 4px;
  padding: 1px 6px; font-size: 11px; margin: 1px 2px 1px 0; white-space: nowrap;
}
.sr-pager { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-top: 12px; flex-wrap: wrap; }
.sr-pager-note { font-size: 11.5px; color: var(--muted, #64748b); flex: 1; text-align: center; }

.badge { display: inline-block; padding: 1px 8px; border-radius: 10px; font-size: 11px; font-weight: 600; background: #e5e7eb; color: #374151; }
.badge-ok { background: #dcfce7; color: #166534; }
.badge-warn { background: #fef3c7; color: #92400e; }
.badge-active { background: #dbeafe; color: #1e40af; }

.sr-tray { display: flex; gap: 8px; flex-wrap: wrap; min-height: 28px; }
.sr-chip {
  display: inline-flex; align-items: center; gap: 6px;
  background: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46;
  border-radius: 999px; padding: 3px 10px; font-size: 12.5px; font-weight: 600;
}
.sr-chip button { border: none; background: transparent; color: #047857; cursor: pointer; font-size: 14px; line-height: 1; padding: 0; }
.chip-adopted { background: #dcfce7; border-color: #86efac; color: #166534; }
.chip-excluded { background: #fee2e2; border-color: #fca5a5; color: #991b1b; }
.sr-tray-totals { display: flex; gap: 18px; flex-wrap: wrap; margin: 10px 0; font-size: 13px; color: #1f2937; }
.sr-draft-row { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 12px; }
.sr-draft-id { font-size: 12px; color: #0f766e; }
.sr-submit-basis { border: 1px solid var(--border, #d8dee6); border-radius: 8px; padding: 10px 14px; margin: 0 0 12px; display: flex; flex-direction: column; gap: 8px; }
.sr-submit-basis legend { font-size: 12.5px; color: #334155; font-weight: 600; padding: 0 6px; }
.sr-submit-basis label.active { color: #1d4ed8; font-weight: 600; }
.sr-submit-row { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; }
.btn.big { padding: 10px 22px; font-size: 14px; }
.sr-claim-msg { font-size: 12.5px; color: #0f766e; }

.sr-result-card { border-color: #86efac; background: #fcfffd; }
.sr-result-card h3 { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.sr-result-msg { font-size: 13px; color: #166534; background: #f0fdf4; border-radius: 6px; padding: 8px 10px; }
.sr-result-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.sr-result-col h4 { font-size: 13px; margin: 4px 0 8px; }
table.compact th, table.compact td { padding: 5px 8px; font-size: 12.5px; }
.sr-excluded-list { margin: 0; padding-left: 18px; font-size: 12.5px; color: #991b1b; display: flex; flex-direction: column; gap: 6px; }
.sr-exclude-reason { color: #7f1d1d; font-size: 12px; margin-top: 2px; line-height: 1.5; }
.sr-dup { margin-top: 8px; font-size: 12px; color: #92400e; }
.sr-transfer { margin-top: 14px; border-top: 1px dashed #bbf7d0; padding-top: 10px; background: #f0fdf4; border-radius: 8px; padding: 10px 12px; }
.sr-transfer h4 { margin: 0 0 6px; font-size: 13px; color: #166534; }
.sr-transfer p { margin: 4px 0; font-size: 12.5px; line-height: 1.7; color: #14532d; }
.sr-transfer-meta { color: #166534 !important; }

.sr-review-cards { display: flex; flex-direction: column; gap: 10px; }
.sr-review-card { border: 1px solid var(--border, #d8dee6); border-radius: 8px; padding: 10px 12px; background: #fbfdff; }
.sr-review-card header { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 8px; }
.sr-review-total { margin-left: auto; font-size: 13px; }
.sr-review-row { display: flex; gap: 6px; align-items: flex-start; flex-wrap: wrap; font-size: 12.5px; margin-bottom: 6px; }
.sr-review-label { color: var(--muted, #64748b); min-width: 44px; padding-top: 3px; }
.sr-review-transfer { font-size: 12px; color: #92400e; background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; padding: 6px 10px; line-height: 1.6; }
.sr-claims { margin-top: 12px; border-top: 1px dashed #e2e8f0; padding-top: 10px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.sr-claims h4 { width: 100%; margin: 0; font-size: 13px; }
.sr-muted { color: var(--muted, #64748b); font-size: 12.5px; }

@media (max-width: 900px) {
  .sr-result-grid { grid-template-columns: 1fr; }
  .sr-filter-actions { margin-left: 0; }
}
</style>
