"""K42 岩样检索分页稳定性与孔段复核端到端场景测试。

覆盖任务叙述中的全部硬约束：
- 4–9m 原有 6 支待鉴定岩芯，size=5 时 C7 在第一页、C8 在第二页；
- 跨页选集会话按稳定顺序钉住候选，C7 被核准更正到 9.2m 后 C8 仍在第二页；
- 更正可被追溯到具体更正单，已选资格告警可见；
- 原草稿保留更正前口径时 C7 的 35cm 取得原采用资格，C8 从第二页纳入；
- 草稿升级当前口径时只扣除 C7 的 35cm、保留 C8；
- 9–12m 新孔段按 9.2m 取用 C7 并完成领用；
- 同口径重复计长被服务端拒绝；提交接口校验孔号/口径/区间；
- 钻孔复核详情与链路接口能核对两个孔段的实际选择与采用口径、服务端排除项。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _err(resp) -> dict:
    detail = resp.json().get("detail", {})
    return detail if isinstance(detail, dict) else {"message": str(detail)}


def test_health_and_seed_scenario() -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True

    # 通用岩样列表按钻孔过滤 + 服务端分页：第一页 5 条，C7 在第一页。
    resp = client.get("/api/rock_sample", params={"取样钻孔": "K42", "page": 1, "size": 5})
    assert resp.status_code == 200
    body = resp.json()
    codes = [row["岩样编号"] for row in body["items"]]
    assert codes == ["C1", "C2", "C3", "C4", "C7"]
    assert body["total"] == 8

    resp = client.get("/api/rock_sample", params={"取样钻孔": "K42", "page": 2, "size": 5})
    assert [row["岩样编号"] for row in resp.json()["items"]] == ["C8", "C5", "C6"]


def test_k42_full_pagination_and_review_narrative() -> None:
    # ---- 0. 更正前：4–9m 区间按当前（即原始）口径有 6 支合格芯 ----
    resp = client.get("/api/section-reviews/rock-cores/search",
                      params={"borehole_id": "K42", "from": 4, "to": 9,
                              "basis": "current", "page": 1, "size": 5})
    assert resp.status_code == 200
    p1 = resp.json()
    assert [i["code"] for i in p1["items"]] == ["C1", "C2", "C3", "C4", "C7"]
    assert p1["total"] == 6
    c7 = next(i for i in p1["items"] if i["code"] == "C7")
    assert c7["length_cm"] == 35 and c7["depth_m"] == 8.3
    assert c7["qualified"] is True

    resp = client.get("/api/section-reviews/rock-cores/search",
                      params={"borehole_id": "K42", "from": 4, "to": 9,
                              "basis": "current", "page": 2, "size": 5})
    p2_before = resp.json()
    assert [i["code"] for i in p2_before["items"]] == ["C8"]
    assert p2_before["items"][0]["depth_m"] == 7.75

    # ---- 1. 地质员建立同次正式选集会话（稳定钉住候选清单），第一页选 C7 ----
    resp = client.post("/api/section-reviews/sessions", json={
        "borehole_id": "K42", "section_from": 4, "section_to": 9, "basis": "current"})
    assert resp.status_code == 200, resp.text
    session = resp.json()["session"]
    sid = session["session_id"]
    assert session["candidate_codes"] == ["C1", "C2", "C3", "C4", "C7", "C8"]

    resp = client.post(f"/api/section-reviews/sessions/{sid}/selection",
                       json={"codes": ["C7"], "mode": "set"})
    assert resp.status_code == 200
    assert resp.json()["session"]["selected_codes"] == ["C7"]

    # 孔段复核草稿登记当时的取样深度（C7 = 8.30m）
    resp = client.post("/api/section-reviews/drafts", json={
        "borehole_id": "K42", "section_from": 4, "section_to": 9,
        "basis": "current", "selected_codes": ["C7"], "session_id": sid})
    assert resp.status_code == 200, resp.text
    draft = resp.json()["draft"]
    draft_id = draft["id"]
    assert draft["review_no"].startswith("DR-K42-4-9-")
    assert draft["depth_snapshot"] == {"C7": 8.3}

    # ---- 2. 切页前另一组核准：C7 由 8.30m 更正到 9.20m ----
    resp = client.post("/api/section-reviews/corrections", json={
        "borehole_id": "K42", "core_code": "C7",
        "old_depth_m": 8.3, "new_depth_m": 9.2,
        "reason": "钻孔进尺复核发现取样深度登记偏差",
        "approved_by": "另一组核准人"})
    assert resp.status_code == 200, resp.text
    correction = resp.json()["correction"]
    corr_id = correction["id"]
    assert corr_id == "CORR-K42-C7-01"
    assert correction["old_depth_m"] == 8.3 and correction["new_depth_m"] == 9.2
    assert correction["status"] == "已生效"

    # 岩样档案的当前深度展示已同步为 9.2
    resp = client.get("/api/rock_sample", params={"取样钻孔": "K42", "page": 1, "size": 20})
    c7_row = next(r for r in resp.json()["items"] if r["岩样编号"] == "C7")
    assert c7_row["取样深度"] == "9.2"
    assert c7_row["orig_depth_m"] == 8.3  # 原始登记保留，供更正前口径使用

    # ---- 3. 更正生效后打开第二页：会话快照仍把 C8 放在第二页 ----
    resp = client.get("/api/section-reviews/rock-cores/search", params={
        "borehole_id": "K42", "from": 4, "to": 9, "basis": "current",
        "page": 2, "size": 5, "session_id": sid})
    assert resp.status_code == 200, resp.text
    p2 = resp.json()
    assert [i["code"] for i in p2["items"]] == ["C8"], "C8 不得因 C7 移出而被跳过"
    c8 = p2["items"][0]
    assert c8["qualified"] is True and c8["depth_m"] == 7.75 and c8["length_cm"] == 60

    # 已选 C7 的资格变更可追溯到具体更正单
    alerts = p2["qualification_alerts"]
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert["code"] == "C7" and alert["qualified"] is False
    assert alert["reason_code"] == "depth_correction_out_of_interval"
    assert alert["correction_id"] == corr_id
    assert "8.3" in alert["message"] and "9.2" in alert["message"]
    assert alert["target_section"]["key"] == "9-12"

    # 对照：无会话的实时 offset 分页在结果集收缩后第二页为空，
    # 这正是分页不稳定的来源；正式选集靠会话钉住避免跳样。
    resp = client.get("/api/section-reviews/rock-cores/search", params={
        "borehole_id": "K42", "from": 4, "to": 9, "basis": "current",
        "page": 2, "size": 5})
    live_p2 = resp.json()
    assert live_p2["total"] == 5 and live_p2["items"] == []

    # ---- 4. 在第二页把仍合格的 C8 加入同次选集，并更新草稿 ----
    resp = client.post(f"/api/section-reviews/sessions/{sid}/selection",
                       json={"codes": ["C8"], "mode": "add"})
    assert resp.json()["session"]["selected_codes"] == ["C7", "C8"]
    resp = client.post(f"/api/section-reviews/drafts/{draft_id}/update",
                        json={"selected_codes": ["C7", "C8"]})
    assert resp.status_code == 200, resp.text
    updated = resp.json()["draft"]
    assert updated["selected_codes"] == ["C7", "C8"]
    assert updated["depth_snapshot"]["C7"] == 8.3  # 草稿保留当时登记深度
    assert updated["depth_snapshot"]["C8"] == 7.75

    # ---- 5. 原草稿按「更正前口径」提交：C7 的 35cm 取得原采用资格 ----
    resp = client.post(f"/api/section-reviews/drafts/{draft_id}/submit",
                       json={"basis": "legacy"})
    assert resp.status_code == 200, resp.text
    legacy_review = resp.json()
    assert legacy_review["review_no"] == "SR-K42-4-9-001"
    assert legacy_review["basis"] == "legacy"
    assert "更正前" in legacy_review["basis_label"]
    adopted = {(a["code"]): a for a in legacy_review["adopted"]}
    assert set(adopted) == {"C7", "C8"}
    assert adopted["C7"]["length_cm"] == 35 and adopted["C7"]["depth_m"] == 8.3
    assert adopted["C8"]["length_cm"] == 60 and adopted["C8"]["depth_m"] == 7.75
    assert legacy_review["total_length_cm"] == 95
    assert legacy_review["total_length_m"] == 0.95
    assert legacy_review["excluded"] == []
    transfer = legacy_review["c7_transfer"]
    assert transfer["correction_id"] == corr_id
    assert transfer["target_section_key"] == "9-12"
    assert "保留" in transfer["status"] and "35" in transfer["note"]
    assert "9.2" in transfer["note"]

    review1_id = legacy_review["id"]
    resp = client.get(f"/api/section-reviews/{review1_id}")
    assert resp.status_code == 200
    assert resp.json()["total_length_cm"] == 95

    # ---- 6. 另一次只具备新口径的选集：9–12m 按 9.2m 重新查找并领用 C7 ----
    resp = client.post("/api/section-reviews/sessions", json={
        "borehole_id": "K42", "section_from": 9, "section_to": 12, "basis": "current"})
    sid2 = resp.json()["session"]["session_id"]
    resp = client.get("/api/section-reviews/rock-cores/search", params={
        "borehole_id": "K42", "from": 9, "to": 12, "basis": "current",
        "page": 1, "size": 5, "session_id": sid2})
    q912 = resp.json()
    assert [i["code"] for i in q912["items"]] == ["C7", "C5", "C6"]
    c7_new = next(i for i in q912["items"] if i["code"] == "C7")
    assert c7_new["depth_m"] == 9.2 and c7_new["length_cm"] == 35
    assert c7_new["qualified"] is True

    resp = client.post("/api/section-reviews/claim", json={
        "borehole_id": "K42", "section_from": 9, "section_to": 12, "core_code": "C7"})
    assert resp.status_code == 200, resp.text
    claim = resp.json()["claim"]
    assert claim["claim_no"].startswith("CLM-K42-C7-")
    assert claim["depth_m"] == 9.2 and claim["status"] == "待领用"

    resp = client.post("/api/section-reviews", json={
        "borehole_id": "K42", "section_from": 9, "section_to": 12,
        "basis": "current", "selected_codes": ["C7"]})
    assert resp.status_code == 200, resp.text
    review912 = resp.json()
    assert review912["review_no"] == "SR-K42-9-12-001"
    assert len(review912["adopted"]) == 1
    assert review912["adopted"][0]["code"] == "C7"
    assert review912["adopted"][0]["depth_m"] == 9.2
    assert review912["total_length_cm"] == 35

    # ---- 7. 重新打开钻孔复核详情：两个孔段的实际选择与口径互相可核对 ----
    resp = client.get("/api/borehole/K42/section-reviews")
    assert resp.status_code == 200
    bundle = resp.json()
    nos = {r["review_no"]: r for r in bundle["section_reviews"]}
    assert "SR-K42-4-9-001" in nos and "SR-K42-9-12-001" in nos
    assert bundle["depth_corrections"][0]["id"] == corr_id
    claim_row = next(c for c in bundle["core_claims"] if c["core_code"] == "C7")
    assert claim_row["status"] == "已计入复核"
    assert claim_row["review_no"] == "SR-K42-9-12-001"

    # 4–9 旧口径复核上的 C7 转段说明已被 9–12 领用回写
    resp = client.get(f"/api/section-reviews/{review1_id}")
    reopened_49 = resp.json()
    assert reopened_49["c7_transfer"]["status"] == "已领用"
    assert reopened_49["c7_transfer"]["claimed_by_review_no"] == "SR-K42-9-12-001"

    # 钻孔完整链路也关联孔段复核结论与更正
    resp = client.get("/api/borehole/K42/chain")
    chain = resp.json()
    assert {r["review_no"] for r in chain["section_reviews"]} >= {
        "SR-K42-4-9-001", "SR-K42-9-12-001"}
    assert chain["depth_corrections"][0]["new_depth_m"] == 9.2
    assert any(p["key"] == "9-12" for p in chain["section_plan"])

    # 岩样筛选列表项上带有关联复核（列表与详情关联已选样芯）
    resp = client.get("/api/section-reviews/rock-cores/search", params={
        "borehole_id": "K42", "from": 9, "to": 12, "basis": "current", "size": 10})
    c7_linked = next(i for i in resp.json()["items"] if i["code"] == "C7")
    linked_nos = {r["review_no"] for r in c7_linked["linked_reviews"]}
    assert "SR-K42-9-12-001" in linked_nos
    assert "SR-K42-4-9-001" in linked_nos  # 旧口径复核同样采用过 C7（不同口径允许）

    # ---- 8. 另一分支：原草稿升级到当下口径 → 只扣除 C7 的 35cm，保留 C8 ----
    resp = client.post("/api/section-reviews/drafts", json={
        "borehole_id": "K42", "section_from": 4, "section_to": 9,
        "selected_codes": ["C7", "C8"]})
    draft_b = resp.json()["draft"]
    resp = client.post(f"/api/section-reviews/drafts/{draft_b['id']}/submit",
                       json={"basis": "current"})
    assert resp.status_code == 200, resp.text
    upgraded = resp.json()
    assert upgraded["review_no"] == "SR-K42-4-9-002"
    assert [a["code"] for a in upgraded["adopted"]] == ["C8"]
    assert upgraded["total_length_cm"] == 60
    assert len(upgraded["excluded"]) == 1
    excluded_c7 = upgraded["excluded"][0]
    assert excluded_c7["code"] == "C7"
    assert excluded_c7["reason_code"] == "depth_correction_out_of_interval"
    assert excluded_c7["correction_id"] == corr_id
    assert excluded_c7["length_cm"] == 35
    assert upgraded["c7_transfer"]["status"] == "待领用"

    # 服务端实际排除项可在重新打开的详情中核对
    resp = client.get(f"/api/section-reviews/{upgraded['id']}")
    detail_b = resp.json()
    assert [e["code"] for e in detail_b["excluded"]] == ["C7"]
    assert detail_b["total_length_cm"] == 60


def test_submit_validates_borehole_basis_interval_and_duplicates() -> None:
    # 孔号校验
    resp = client.post("/api/section-reviews", json={
        "borehole_id": "K-NOPE", "section_from": 4, "section_to": 9,
        "selected_codes": ["C8"]})
    assert resp.status_code == 400
    assert _err(resp)["error_code"] == "borehole_not_found"

    # 深度口径校验
    resp = client.post("/api/section-reviews", json={
        "borehole_id": "K42", "section_from": 4, "section_to": 9,
        "basis": "moon", "selected_codes": ["C8"]})
    assert resp.status_code == 400
    assert _err(resp)["error_code"] == "invalid_depth_basis"

    # 区间校验（起点 >= 终点）
    resp = client.post("/api/section-reviews", json={
        "borehole_id": "K42", "section_from": 9, "section_to": 4,
        "selected_codes": ["C8"]})
    assert resp.status_code == 400
    assert _err(resp)["error_code"] == "invalid_interval"

    # 不存在的样芯
    resp = client.post("/api/section-reviews", json={
        "borehole_id": "K42", "section_from": 4, "section_to": 9,
        "selected_codes": ["C9"]})
    assert resp.status_code == 400
    assert _err(resp)["error_code"] == "core_not_found"

    # 新建复核直接使用 legacy 口径被拒绝（后续新建一律当前口径）
    resp = client.post("/api/section-reviews", json={
        "borehole_id": "K42", "section_from": 4, "section_to": 9,
        "basis": "legacy", "selected_codes": ["C8"]})
    assert resp.status_code == 400
    assert _err(resp)["error_code"] == "legacy_basis_requires_existing_draft"

    # 区间外领用被拒绝：更正后 C7=9.2 不能在 4–9 领用
    resp = client.post("/api/section-reviews/claim", json={
        "borehole_id": "K42", "section_from": 4, "section_to": 9, "core_code": "C7"})
    assert resp.status_code == 400
    assert _err(resp)["error_code"] == "claim_out_of_interval"

    # 同口径重复计长：9–12 current 的 C7 已在 SR-K42-9-12-001 计入
    resp = client.post("/api/section-reviews", json={
        "borehole_id": "K42", "section_from": 9, "section_to": 12,
        "selected_codes": ["C7"]})
    assert resp.status_code == 409
    err = _err(resp)
    assert err["error_code"] == "core_already_counted"
    assert "SR-K42-9-12-001" in err["message"]

    # 同口径重复计长：4–9 current 的 C8 已在 SR-K42-4-9-002 计入
    resp = client.post("/api/section-reviews", json={
        "borehole_id": "K42", "section_from": 4, "section_to": 9,
        "selected_codes": ["C8"]})
    assert resp.status_code == 409
    assert _err(resp)["error_code"] == "core_already_counted"


def test_correction_requires_target_and_duplicate_noop() -> None:
    resp = client.post("/api/section-reviews/corrections", json={"borehole_id": "K42"})
    assert resp.status_code == 400
    assert _err(resp)["error_code"] == "missing_correction_target"

    # C7 当前已是 9.2，重复提交相同更正属于 noop 冲突
    resp = client.post("/api/section-reviews/corrections", json={
        "borehole_id": "K42", "core_code": "C7", "new_depth_m": 9.2})
    assert resp.status_code == 409
    assert _err(resp)["error_code"] == "correction_noop"

    # 更正列表可按钻孔查询
    resp = client.get("/api/section-reviews/corrections", params={"borehole_id": "K42"})
    assert resp.status_code == 200
    ids = [c["id"] for c in resp.json()["corrections"]]
    assert "CORR-K42-C7-01" in ids


def test_missing_session_and_review_return_404() -> None:
    resp = client.get("/api/section-reviews/sessions/SES-NOPE")
    assert resp.status_code == 404
    assert _err(resp)["error_code"] == "session_not_found"

    resp = client.get("/api/section-reviews/999999")
    assert resp.status_code == 404
    assert _err(resp)["error_code"] == "review_not_found"

    # 非整数 review_id 走 FastAPI 路径校验
    resp = client.get("/api/section-reviews/does-not-exist")
    assert resp.status_code == 422
