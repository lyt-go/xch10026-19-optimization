/** 孔段复核 / 岩样跨页选集接口封装。 */

export type CoreView = {
  id: number
  code: string
  岩样编号: string
  borehole_id: string
  rock_name: string
  岩石名称: string
  status: string
  风化程度: string
  RQD指标: string
  鉴定人: string
  depth_m: number | null
  depth_label: string
  depth_legacy_m: number | null
  depth_current_m: number | null
  length_cm: number
  length_m: number
  length_label: string
  qualified: boolean
  in_interval: boolean
  selected: boolean
  corrections: Correction[]
  eligibility_change: EligibilityChange | null
  linked_reviews: LinkedReview[]
}

export type EligibilityChange = {
  correction_id: string
  field: string
  old_depth_m: number
  new_depth_m: number
  old_depth_label: string
  new_depth_label: string
  reason?: string
  approved_by?: string
  membership_changed_from: string
  membership_changed_to: string
}

export type Correction = {
  id: string
  correction_id: string
  borehole_id: string
  core_code: string
  old_depth_m: number
  new_depth_m: number
  old_depth_label: string
  new_depth_label: string
  reason: string
  approved_by: string
  status: string
  created_at: string
  effective_at: string
}

export type QualificationAlert = {
  code: string
  selected: boolean
  qualified: boolean
  reason_code: string
  message: string
  correction_id?: string
  correction?: EligibilityChange
  target_section?: { from: number; to: number; label: string; key: string } | null
}

export type SearchResult = {
  items: CoreView[]
  total: number
  page: number
  size: number
  pages: number
  borehole_id: string
  interval: { from: number; to: number; label: string; key: string }
  basis: string
  basis_label: string
  session_id: string | null
  pagination: { mode: string; order: string; pinned_total: number | null; note: string }
  corrections: Correction[]
  correction_count: number
  selected_codes: string[]
  qualification_alerts: QualificationAlert[]
  summary: {
    candidate_total: number
    qualified_on_page_context: number
    selected_count: number
    selected_qualified_count: number
    selected_total_cm: number
    selected_qualified_cm: number
  }
}

export type Session = {
  session_id: string
  borehole_id: string
  section_from: number
  section_to: number
  basis: string
  basis_label: string
  candidate_codes: string[]
  selected_codes: string[]
  interval: { from: number; to: number; label: string; key: string }
}

export type AdoptedItem = {
  code: string
  rock_name: string
  length_cm: number
  length_m: number
  depth_m: number
  depth_label: string
  basis: string
  status: string
}

export type ExcludedItem = {
  code: string
  rock_name: string
  length_cm: number
  length_m: number
  depth_m: number
  depth_label: string
  reason_code: string
  reason: string
  correction_id: string | null
  correction: EligibilityChange | null
}

export type C7Transfer = {
  core_code: string
  correction_id: string
  old_depth_m: number
  new_depth_m: number
  old_depth_label: string
  new_depth_label: string
  source_section_label: string
  target_section_key: string | null
  target_section_label: string
  counted_in_this_review: boolean
  adopted_basis: string | null
  status: string
  note: string
  claimed_by_review_no?: string
  claimed_at?: string
}

export type Review = {
  id: number
  review_no: string
  kind: string
  borehole_id: string
  section_from: number
  section_to: number
  basis: string
  basis_label: string
  status: string
  selected_codes: string[]
  depth_snapshot: Record<string, number>
  adopted: AdoptedItem[]
  excluded: ExcludedItem[]
  duplicates: string[]
  total_length_m: number
  total_length_cm: number
  correction_notes: { correction_id: string; core_code: string; change: string; approved_by: string; reason: string }[]
  c7_transfer: C7Transfer | null
  session_id: string | null
  remark: string
  created_at: string
  updated_at: string
  submitted_at?: string
  interval: { from: number; to: number; label: string; key: string }
  ok?: boolean
  message?: string
  already_submitted?: boolean
}

export type ReviewBundle = {
  ok?: boolean
  borehole_id: string
  section_reviews: Review[]
  section_review_drafts?: Review[]
  drafts?: Review[]
  depth_corrections: Correction[]
  core_claims: Claim[]
  section_plan?: { from: number; to: number; label: string; key: string }[]
}

export type Claim = {
  id?: number
  claim_no: string
  borehole_id: string
  core_code: string
  section_from: number
  section_to: number
  section_label: string
  depth_m: number
  depth_label: string
  length_cm: number
  status: string
  review_no?: string | null
  created_at: string
}

export type LinkedReview = {
  review_no: string
  status: string
  basis: string
  basis_label: string
  section_label: string
  total_length_cm: number
}

export class SectionReviewError extends Error {
  status: number
  errorCode?: string
  details?: Record<string, unknown>

  constructor(message: string, status: number, errorCode?: string, details?: Record<string, unknown>) {
    super(message)
    this.name = 'SectionReviewError'
    this.status = status
    this.errorCode = errorCode
    this.details = details
  }
}

async function srRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  const data = await response.json().catch(() => ({} as Record<string, unknown>))
  if (!response.ok) {
    const detail = (data as { detail?: unknown }).detail
    const detailObj = (detail && typeof detail === 'object' ? detail : {}) as {
      message?: string
      error_code?: string
      details?: Record<string, unknown>
    }
    const message = detailObj.message
      || (data as { message?: string }).message
      || `孔段复核请求失败（HTTP ${response.status}）`
    throw new SectionReviewError(message, response.status, detailObj.error_code, detailObj.details)
  }
  return data as T
}

function query(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== '') search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

export function searchRockCores(params: {
  borehole_id: string
  from: number
  to: number
  basis?: string
  page?: number
  size?: number
  session_id?: string | null
  include_out_of_scope?: boolean
}): Promise<SearchResult> {
  return srRequest(`/api/section-reviews/rock-cores/search${query({
    borehole_id: params.borehole_id,
    from: params.from,
    to: params.to,
    basis: params.basis ?? 'current',
    page: params.page ?? 1,
    size: params.size ?? 5,
    session_id: params.session_id ?? undefined,
    include_out_of_scope: params.include_out_of_scope ?? false,
  })}`)
}

export function createSession(body: {
  borehole_id: string
  section_from: number
  section_to: number
  basis?: string
}): Promise<{ ok: boolean; message: string; session: Session }> {
  return srRequest('/api/section-reviews/sessions', { method: 'POST', body: JSON.stringify(body) })
}

export function updateSessionSelection(
  sessionId: string,
  body: { codes?: string[]; code?: string; mode: 'add' | 'remove' | 'toggle' | 'set' },
): Promise<{ ok: boolean; message: string; session: Session }> {
  return srRequest(`/api/section-reviews/sessions/${sessionId}/selection`, {
    method: 'POST', body: JSON.stringify(body),
  })
}

export function listCorrections(boreholeId: string): Promise<{ ok: boolean; corrections: Correction[] }> {
  return srRequest(`/api/section-reviews/corrections${query({ borehole_id: boreholeId })}`)
}

export function createCorrection(body: {
  borehole_id: string
  core_code: string
  old_depth_m?: number
  new_depth_m: number
  reason?: string
  approved_by?: string
}): Promise<{ ok: boolean; message: string; correction: Correction }> {
  return srRequest('/api/section-reviews/corrections', { method: 'POST', body: JSON.stringify(body) })
}

export function createDraft(body: {
  borehole_id: string
  section_from: number
  section_to: number
  basis?: string
  selected_codes?: string[]
  session_id?: string | null
  remark?: string
}): Promise<{ ok: boolean; message: string; draft: Review }> {
  return srRequest('/api/section-reviews/drafts', { method: 'POST', body: JSON.stringify(body) })
}

export function updateDraft(
  draftId: number,
  body: { selected_codes?: string[]; basis?: string; remark?: string; depth_snapshot?: Record<string, number> },
): Promise<{ ok: boolean; message: string; draft: Review }> {
  return srRequest(`/api/section-reviews/drafts/${draftId}/update`, {
    method: 'POST', body: JSON.stringify(body),
  })
}

export function submitDraft(
  draftId: number,
  body: { basis?: 'legacy' | 'current'; selected_codes?: string[]; remark?: string },
): Promise<Review> {
  return srRequest(`/api/section-reviews/drafts/${draftId}/submit`, {
    method: 'POST', body: JSON.stringify(body),
  })
}

export function submitReview(body: {
  borehole_id: string
  section_from: number
  section_to: number
  basis?: 'legacy' | 'current'
  selected_codes?: string[]
  session_id?: string | null
  remark?: string
}): Promise<Review> {
  return srRequest('/api/section-reviews', { method: 'POST', body: JSON.stringify(body) })
}

export function claimCore(body: {
  borehole_id: string
  section_from: number
  section_to: number
  core_code: string
}): Promise<{ ok: boolean; message: string; claim: Claim }> {
  return srRequest('/api/section-reviews/claim', { method: 'POST', body: JSON.stringify(body) })
}

export function boreholeSectionReviews(boreholeId: string): Promise<ReviewBundle> {
  return srRequest(`/api/borehole/${encodeURIComponent(boreholeId)}/section-reviews`)
}

export function getReview(reviewId: number): Promise<Review> {
  return srRequest(`/api/section-reviews/${reviewId}`)
}
