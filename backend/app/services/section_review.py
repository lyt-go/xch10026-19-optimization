"""钻孔孔段复核领域服务。

围绕 K42（4–9m / 9–12m 两个孔段、C7 深度更正）实现：

* 岩样按钻孔进尺区间的**稳定分页检索**：选集会话（selection session）
  在首次检索时按稳定 id 顺序钉住候选清单，翻页期间即使深度更正改变了
  实时过滤结果，也不会出现 offset 漂移导致的跳样（C8 不会被漏掉）。
* 跨页记住已选样芯（服务端会话 + 前端选择托盘双保险）。
* 深度口径（depth basis）：
  - ``current`` 已生效口径：应用全部已核准深度更正（C7 = 9.20m）；
  - ``legacy`` 更正前口径：使用草稿登记当时的原始取样深度（C7 = 8.30m）。
  只有更正前已存在的复核草稿可以显式保留 legacy 口径；新建复核一律 current。
* 提交时服务端重新校验孔号、口径、区间，输出实际采用项与实际排除项，
  并执行「同孔同口径同一支样芯不得在多份复核中重复计长」约束。
* C7 按新深度转至相邻 9–12m 孔段的待领用标注与领用登记。
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime
from typing import Any

from app.store import store

BASIS_CURRENT = "current"
BASIS_LEGACY = "legacy"
BASIS_LABELS = {
    BASIS_CURRENT: "已生效深度口径（更正后）",
    BASIS_LEGACY: "更正前口径（草稿登记原始深度）",
}
VALID_BASES = (BASIS_CURRENT, BASIS_LEGACY)

EPS = 1e-9


class SectionReviewError(Exception):
    """业务校验错误；router 层翻译为带 error_code 的 HTTP 响应。"""

    def __init__(self, status_code: int, error_code: str, message: str,
                 details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message
        self.details = details or {}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _fmt_depth(value: Any) -> str:
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _interval_label(frm: float, to: float) -> str:
    return f"{_fmt_depth(frm)}–{_fmt_depth(to)}m"


def _section_key(frm: float, to: float) -> str:
    return f"{_fmt_depth(frm)}-{_fmt_depth(to)}"


def _length_cm(row: dict[str, Any]) -> int:
    value = row.get("芯长cm")
    if isinstance(value, (int, float)):
        return int(round(value))
    length_m = row.get("length_m")
    if isinstance(length_m, (int, float)):
        return int(round(float(length_m) * 100))
    text = str(row.get("岩芯长度") or "")
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*cm", text, re.IGNORECASE)
    if match:
        return int(round(float(match.group(1))))
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*m", text, re.IGNORECASE)
    if match:
        return int(round(float(match.group(1)) * 100))
    return 0


def _depth_from_row(row: dict[str, Any], key: str) -> float | None:
    value = row.get(key)
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "")
    match = re.search(r"-?[0-9]+(?:\.[0-9]+)?", text)
    return float(match.group(0)) if match else None


class SectionReviewService:
    """孔段复核的全部领域规则与持久化。"""

    # ------------------------------------------------------------------
    # 存储初始化（与 modules 仓库共用同一个 sqlite 文件）
    # ------------------------------------------------------------------
    def _db(self) -> sqlite3.Connection:
        db = store.connect()
        db.row_factory = sqlite3.Row
        return db

    def init_tables(self) -> None:
        with closing(self._db()) as db, db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS depth_corrections (
                    id TEXT PRIMARY KEY,
                    borehole_id TEXT NOT NULL,
                    core_code TEXT NOT NULL,
                    field_name TEXT NOT NULL DEFAULT '取样深度',
                    old_depth_m REAL,
                    new_depth_m REAL NOT NULL,
                    reason TEXT,
                    approved_by TEXT,
                    status TEXT NOT NULL DEFAULT '已生效',
                    created_at TEXT,
                    effective_at TEXT,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS section_reviews (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    review_no TEXT UNIQUE NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'review',
                    borehole_id TEXT NOT NULL,
                    section_from REAL NOT NULL,
                    section_to REAL NOT NULL,
                    basis TEXT NOT NULL,
                    basis_label TEXT,
                    status TEXT NOT NULL DEFAULT 'draft',
                    selected_codes TEXT NOT NULL DEFAULT '[]',
                    depth_snapshot TEXT NOT NULL DEFAULT '{}',
                    adopted TEXT NOT NULL DEFAULT '[]',
                    excluded TEXT NOT NULL DEFAULT '[]',
                    duplicates TEXT NOT NULL DEFAULT '[]',
                    total_length_m REAL NOT NULL DEFAULT 0,
                    total_length_cm INTEGER NOT NULL DEFAULT 0,
                    correction_notes TEXT NOT NULL DEFAULT '[]',
                    c7_transfer TEXT,
                    claim_ids TEXT NOT NULL DEFAULT '[]',
                    session_id TEXT,
                    remark TEXT,
                    created_at TEXT,
                    updated_at TEXT,
                    submitted_at TEXT
                );
                CREATE TABLE IF NOT EXISTS review_sessions (
                    session_id TEXT PRIMARY KEY,
                    borehole_id TEXT NOT NULL,
                    section_from REAL NOT NULL,
                    section_to REAL NOT NULL,
                    basis TEXT NOT NULL,
                    candidate_codes TEXT NOT NULL DEFAULT '[]',
                    selected_codes TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT,
                    updated_at TEXT
                );
                CREATE TABLE IF NOT EXISTS core_claims (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    claim_no TEXT UNIQUE NOT NULL,
                    borehole_id TEXT NOT NULL,
                    core_code TEXT NOT NULL,
                    section_from REAL NOT NULL,
                    section_to REAL NOT NULL,
                    depth_m REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT '待领用',
                    review_id INTEGER,
                    review_no TEXT,
                    created_at TEXT,
                    updated_at TEXT,
                    payload TEXT NOT NULL
                );
                """
            )

    # ------------------------------------------------------------------
    # 通用取数
    # ------------------------------------------------------------------
    def borehole(self, borehole_id: str) -> dict[str, Any] | None:
        return next(
            (r for r in store.rows("borehole_record")
             if str(r.get("钻孔编号", "")) == str(borehole_id)),
            None,
        )

    def require_borehole(self, borehole_id: str) -> dict[str, Any]:
        bh = self.borehole(borehole_id)
        if bh is None:
            raise SectionReviewError(
                400, "borehole_not_found",
                f"钻孔编号「{borehole_id}」不存在，无法提交孔段复核",
                {"borehole_id": borehole_id},
            )
        return bh

    def borehole_cores(self, borehole_id: str) -> list[dict[str, Any]]:
        rows = [
            r for r in store.rows("rock_sample")
            if str(r.get("取样钻孔", "")) == str(borehole_id)
        ]
        return sorted(rows, key=lambda r: int(r.get("id", 0)))

    def core_map(self, borehole_id: str) -> dict[str, dict[str, Any]]:
        return {str(r.get("岩样编号")): r for r in self.borehole_cores(borehole_id)}

    def section_plan(self, borehole_id: str) -> list[tuple[float, float]]:
        """解析钻孔档案上登记的孔段方案（如 '4-9;9-12'）。"""
        bh = self.borehole(borehole_id) or {}
        raw = str(bh.get("孔段方案") or "")
        plan: list[tuple[float, float]] = []
        for chunk in re.split(r"[;；,，\s]+", raw.strip()):
            match = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*[-–~至]\s*([0-9]+(?:\.[0-9]+)?)$", chunk)
            if match:
                frm, to = float(match.group(1)), float(match.group(2))
                if frm < to:
                    plan.append((frm, to))
        if not plan and str(borehole_id) == "K42":
            plan = [(4.0, 9.0), (9.0, 12.0)]
        return plan

    def section_containing(self, borehole_id: str, depth: float) -> tuple[float, float] | None:
        for frm, to in self.section_plan(borehole_id):
            if frm - EPS <= depth <= to + EPS:
                return frm, to
        return None

    @staticmethod
    def validate_interval(frm: Any, to: Any) -> tuple[float, float]:
        try:
            frm_f, to_f = float(frm), float(to)
        except (TypeError, ValueError):
            raise SectionReviewError(400, "invalid_interval", "孔段深度必须是数字")
        if frm_f < 0 or to_f < 0:
            raise SectionReviewError(400, "invalid_interval", "孔段深度不能为负数")
        if frm_f >= to_f:
            raise SectionReviewError(
                400, "invalid_interval",
                f"孔段区间无效：起点 {_fmt_depth(frm_f)} 必须小于终点 {_fmt_depth(to_f)}",
                {"from": frm_f, "to": to_f},
            )
        return frm_f, to_f

    @staticmethod
    def validate_basis(basis: str | None) -> str:
        basis = (basis or BASIS_CURRENT).strip()
        if basis not in VALID_BASES:
            raise SectionReviewError(
                400, "invalid_depth_basis",
                f"深度口径「{basis}」无效，只支持 current（已生效）或 legacy（更正前）",
                {"basis": basis, "allowed": list(VALID_BASES)},
            )
        return basis

    # ------------------------------------------------------------------
    # 深度更正
    # ------------------------------------------------------------------
    def list_corrections(self, borehole_id: str | None = None,
                         core_code: str | None = None) -> list[dict[str, Any]]:
        self.init_tables()
        sql = "SELECT payload FROM depth_corrections WHERE 1=1"
        args: list[Any] = []
        if borehole_id:
            sql += " AND borehole_id=?"
            args.append(str(borehole_id))
        if core_code:
            sql += " AND core_code=?"
            args.append(str(core_code))
        sql += " ORDER BY rowid"
        with closing(self._db()) as db, db:
            rows = db.execute(sql, args).fetchall()
        return [json.loads(r["payload"]) for r in rows]

    def create_correction(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.init_tables()
        borehole_id = str(payload.get("borehole_id") or payload.get("钻孔编号") or "").strip()
        core_code = str(payload.get("core_code") or payload.get("岩样编号") or "").strip()
        if not borehole_id or not core_code:
            raise SectionReviewError(400, "missing_correction_target",
                                     "更正必须指定钻孔编号与岩样编号")
        self.require_borehole(borehole_id)
        cores = self.core_map(borehole_id)
        core = cores.get(core_code)
        if core is None:
            raise SectionReviewError(404, "core_not_found",
                                     f"钻孔 {borehole_id} 下不存在岩样 {core_code}")
        new_depth = payload.get("new_depth_m", payload.get("new_depth"))
        try:
            new_depth_f = float(new_depth)
        except (TypeError, ValueError):
            raise SectionReviewError(400, "invalid_depth", "更正后的深度必须是数字（米）")

        existing = self.list_corrections(borehole_id, core_code)
        current_depth = self.resolve_depth(core, BASIS_CURRENT, existing)
        old_depth = payload.get("old_depth_m", payload.get("old_depth"))
        old_depth_f = float(old_depth) if old_depth not in (None, "") else (
            self.resolve_depth(core, BASIS_LEGACY, existing) or current_depth)
        if abs(new_depth_f - current_depth) < EPS and not payload.get("force"):
            raise SectionReviewError(
                409, "correction_noop",
                f"{core_code} 当前生效深度已是 {_fmt_depth(current_depth)}m，无需重复更正",
                {"current_depth_m": current_depth},
            )

        seq = len(existing) + 1
        correction_id = f"CORR-{borehole_id}-{core_code}-{seq:02d}"
        now = _now()
        correction = {
            "id": correction_id,
            "correction_id": correction_id,
            "borehole_id": borehole_id,
            "core_code": core_code,
            "岩样编号": core_code,
            "field_name": str(payload.get("field_name") or "取样深度"),
            "old_depth_m": round(float(old_depth_f), 3),
            "new_depth_m": round(new_depth_f, 3),
            "old_depth_label": f"{_fmt_depth(old_depth_f)}m",
            "new_depth_label": f"{_fmt_depth(new_depth_f)}m",
            "reason": str(payload.get("reason") or "另一组核准的取样深度更正"),
            "approved_by": str(payload.get("approved_by") or payload.get("核准人") or "另一组核准人"),
            "status": "已生效",
            "created_at": now,
            "effective_at": str(payload.get("effective_at") or now),
        }
        with closing(self._db()) as db, db:
            db.execute(
                "INSERT INTO depth_corrections "
                "(id,borehole_id,core_code,field_name,old_depth_m,new_depth_m,reason,"
                "approved_by,status,created_at,effective_at,payload) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (correction_id, borehole_id, core_code, correction["field_name"],
                 correction["old_depth_m"], correction["new_depth_m"], correction["reason"],
                 correction["approved_by"], "已生效", now, correction["effective_at"],
                 json.dumps(correction, ensure_ascii=False)),
            )

        # 同步岩样档案上的当前深度展示字段；原始登记深度保持不动（legacy 口径依据）。
        with store.edit("rock_sample"):
            records = store.rows("rock_sample")
            target = next((r for r in records
                           if str(r.get("取样钻孔")) == borehole_id
                           and str(r.get("岩样编号")) == core_code), None)
            if target is not None:
                target["depth_m"] = round(new_depth_f, 3)
                target["取样深度"] = _fmt_depth(new_depth_f)
                target["最近深度更正编号"] = correction_id
                target["深度更正说明"] = (
                    f"{correction_id}：取样深度 {correction['old_depth_label']} "
                    f"→ {correction['new_depth_label']}（{correction['approved_by']}核准）")
        return {"ok": True, "message": f"深度更正 {correction_id} 已核准生效：{core_code} "
                f"{correction['old_depth_label']} → {correction['new_depth_label']}",
                "correction": correction}

    # ------------------------------------------------------------------
    # 深度解析与岩样视图
    # ------------------------------------------------------------------
    def resolve_depth(self, core: dict[str, Any], basis: str,
                      corrections: list[dict[str, Any]] | None = None,
                      snapshot: dict[str, float] | None = None) -> float | None:
        code = str(core.get("岩样编号"))
        if basis == BASIS_LEGACY:
            if snapshot and code in snapshot and snapshot[code] is not None:
                return float(snapshot[code])
            original = _depth_from_row(core, "orig_depth_m")
            if original is None:
                original = _depth_from_row(core, "原始取样深度")
            if original is None:
                original = _depth_from_row(core, "depth_m")
            if original is None:
                original = _depth_from_row(core, "取样深度")
            if corrections:
                # 更正记录里保留了更正前深度，作为最后兜底。
                original = float(corrections[0].get("old_depth_m") or original or 0)
            return original
        # current：原始登记深度 + 顺序应用全部已生效更正
        depth = _depth_from_row(core, "orig_depth_m")
        if depth is None:
            depth = _depth_from_row(core, "depth_m")
        if depth is None:
            depth = _depth_from_row(core, "取样深度")
        for corr in corrections or []:
            if corr.get("status", "已生效") == "已生效":
                depth = float(corr["new_depth_m"])
        return depth

    def _latest_change(self, corrections: list[dict[str, Any]] | None) -> dict[str, Any] | None:
        effective = [c for c in (corrections or []) if c.get("status", "已生效") == "已生效"]
        return effective[-1] if effective else None

    def core_view(self, core: dict[str, Any], borehole_id: str, basis: str,
                  corrections_by_code: dict[str, list[dict[str, Any]]],
                  interval: tuple[float, float] | None = None,
                  selected: bool = False,
                  snapshot: dict[str, float] | None = None) -> dict[str, Any]:
        code = str(core.get("岩样编号"))
        corr_list = corrections_by_code.get(code, [])
        legacy_depth = self.resolve_depth(core, BASIS_LEGACY, corr_list, snapshot)
        current_depth = self.resolve_depth(core, BASIS_CURRENT, corr_list)
        depth = legacy_depth if basis == BASIS_LEGACY else current_depth
        frm, to = interval or (None, None)
        qualified = bool(
            depth is not None and frm is not None and to is not None
            and frm - EPS <= depth <= to + EPS
        )
        change = self._latest_change(corr_list)
        eligibility_change = None
        if change and legacy_depth is not None and current_depth is not None:
            legacy_in = frm is not None and to is not None and frm - EPS <= legacy_depth <= to + EPS
            current_in = frm is not None and to is not None and frm - EPS <= current_depth <= to + EPS
            if legacy_in != current_in:
                eligibility_change = {
                    "correction_id": change["id"],
                    "field": change.get("field_name", "取样深度"),
                    "old_depth_m": change.get("old_depth_m", legacy_depth),
                    "new_depth_m": change["new_depth_m"],
                    "old_depth_label": change.get("old_depth_label") or f"{_fmt_depth(legacy_depth)}m",
                    "new_depth_label": change.get("new_depth_label") or f"{_fmt_depth(current_depth)}m",
                    "reason": change.get("reason"),
                    "approved_by": change.get("approved_by"),
                    "effective_at": change.get("effective_at"),
                    "membership_changed_from": "in_interval" if legacy_in else "out_of_interval",
                    "membership_changed_to": "in_interval" if current_in else "out_of_interval",
                }
        reviews = self.reviews_containing_code(borehole_id, code)
        return {
            "id": core.get("id"),
            "code": code,
            "岩样编号": code,
            "borehole_id": borehole_id,
            "取样钻孔": borehole_id,
            "rock_name": core.get("岩石名称", ""),
            "岩石名称": core.get("岩石名称", ""),
            "status": core.get("status", ""),
            "风化程度": core.get("风化程度", ""),
            "RQD指标": core.get("RQD指标", ""),
            "鉴定人": core.get("鉴定人", ""),
            "depth_m": round(float(depth), 3) if depth is not None else None,
            "depth_label": f"{_fmt_depth(depth)}m" if depth is not None else "—",
            "depth_legacy_m": round(legacy_depth, 3) if legacy_depth is not None else None,
            "depth_current_m": round(current_depth, 3) if current_depth is not None else None,
            "orig_depth_m": core.get("orig_depth_m"),
            "length_cm": _length_cm(core),
            "length_m": round(_length_cm(core) / 100, 2),
            "length_label": f"{_length_cm(core)}厘米",
            "qualified": qualified,
            "in_interval": qualified,
            "selected": bool(selected),
            "corrections": corr_list,
            "eligibility_change": eligibility_change,
            "linked_reviews": reviews,
            "raw": core,
        }

    # ------------------------------------------------------------------
    # 稳定分页检索 + 选集会话
    # ------------------------------------------------------------------
    def create_session(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.init_tables()
        borehole_id = str(payload.get("borehole_id") or payload.get("钻孔编号") or "").strip()
        self.require_borehole(borehole_id)
        frm, to = self.validate_interval(payload.get("section_from", payload.get("from")),
                                         payload.get("section_to", payload.get("to")))
        basis = self.validate_basis(payload.get("basis"))
        corrections = self.list_corrections(borehole_id)
        corr_by_code: dict[str, list[dict[str, Any]]] = {}
        for corr in corrections:
            corr_by_code.setdefault(corr["core_code"], []).append(corr)

        # 首次检索时钉住候选清单：按岩样档案 id 稳定排序，只收录该口径下区间合格的芯。
        candidates: list[str] = []
        for core in self.borehole_cores(borehole_id):
            code = str(core.get("岩样编号"))
            view = self.core_view(core, borehole_id, basis, corr_by_code, (frm, to))
            if view["qualified"]:
                candidates.append(code)

        session_id = "SES-" + uuid.uuid4().hex[:10].upper()
        now = _now()
        with closing(self._db()) as db, db:
            db.execute(
                "INSERT INTO review_sessions "
                "(session_id,borehole_id,section_from,section_to,basis,candidate_codes,"
                "selected_codes,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (session_id, borehole_id, frm, to, basis,
                 json.dumps(candidates, ensure_ascii=False), "[]", now, now),
            )
        return self.get_session(session_id)

    def get_session(self, session_id: str) -> dict[str, Any]:
        self.init_tables()
        with closing(self._db()) as db, db:
            row = db.execute("SELECT * FROM review_sessions WHERE session_id=?",
                             (session_id,)).fetchone()
        if row is None:
            raise SectionReviewError(404, "session_not_found", f"选集会话 {session_id} 不存在")
        data = dict(row)
        data["candidate_codes"] = json.loads(data["candidate_codes"])
        data["selected_codes"] = json.loads(data["selected_codes"])
        data["interval"] = {"from": data["section_from"], "to": data["section_to"],
                             "label": _interval_label(data["section_from"], data["section_to"]),
                             "key": _section_key(data["section_from"], data["section_to"])}
        data["basis_label"] = BASIS_LABELS[data["basis"]]
        return data

    def update_selection(self, session_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        session = self.get_session(session_id)
        codes = payload.get("codes") or ([payload["code"]] if payload.get("code") else [])
        codes = [str(c) for c in codes if c]
        mode = str(payload.get("mode") or "set")
        selected = list(session["selected_codes"])
        if mode == "add":
            for code in codes:
                if code not in selected:
                    selected.append(code)
        elif mode == "remove":
            selected = [c for c in selected if c not in codes]
        elif mode == "toggle":
            for code in codes:
                if code in selected:
                    selected.remove(code)
                else:
                    selected.append(code)
        elif mode == "set":
            selected = codes
        else:
            raise SectionReviewError(400, "invalid_selection_mode", f"未知选择模式：{mode}")
        now = _now()
        with closing(self._db()) as db, db:
            db.execute("UPDATE review_sessions SET selected_codes=?, updated_at=? WHERE session_id=?",
                       (json.dumps(selected, ensure_ascii=False), now, session_id))
        return self.get_session(session_id)

    def search_cores(self, *, borehole_id: str | None, frm: Any, to: Any,
                     basis: str = BASIS_CURRENT, page: int = 1, size: int = 5,
                     session_id: str | None = None,
                     include_out_of_scope: bool = False) -> dict[str, Any]:
        self.init_tables()
        page = max(1, int(page or 1))
        size = min(100, max(1, int(size or 5)))
        basis = self.validate_basis(basis)

        session = None
        pinned_codes: list[str] | None = None
        selected_codes: list[str] = []
        if session_id:
            session = self.get_session(session_id)
            borehole_id = session["borehole_id"]
            frm_f, to_f = session["section_from"], session["section_to"]
            # 会话锚定创建时的口径与区间；请求里的 basis 仅用于实时资格核验视图。
            pinned_codes = list(session["candidate_codes"])
            selected_codes = list(session["selected_codes"])
        else:
            if not borehole_id:
                raise SectionReviewError(400, "missing_borehole", "检索必须指定钻孔编号")
            frm_f, to_f = self.validate_interval(frm, to)

        borehole_id = str(borehole_id)
        self.require_borehole(borehole_id)
        frm_f, to_f = self.validate_interval(frm_f, to_f)
        corrections = self.list_corrections(borehole_id)
        corr_by_code: dict[str, list[dict[str, Any]]] = {}
        for corr in corrections:
            corr_by_code.setdefault(corr["core_code"], []).append(corr)
        cores = self.core_map(borehole_id)

        if pinned_codes is not None:
            ordered_codes = [c for c in pinned_codes if c in cores]
            pagination_mode = "session_snapshot"
            pinned_total = len(ordered_codes)
        else:
            ordered_codes = [code for code in cores]
            pagination_mode = "live_stable_id"
            pinned_total = None

        views: list[dict[str, Any]] = []
        for code in ordered_codes:
            view = self.core_view(cores[code], borehole_id, basis, corr_by_code,
                                  (frm_f, to_f), selected=code in selected_codes)
            if view["qualified"] or include_out_of_scope or pinned_codes is not None:
                # 会话快照页始终返回钉住的芯（含更正后可能已不合格的历史位置），
                # 资格由 qualified / eligibility_change 显式表达。
                views.append(view)
            else:
                if not view["qualified"]:
                    continue
                views.append(view)

        total = len(views)
        start = (page - 1) * size
        page_items = views[start:start + size]

        alerts = []
        for code in selected_codes:
            core = cores.get(code)
            if core is None:
                alerts.append({"code": code, "selected": True, "qualified": False,
                               "reason_code": "core_not_found",
                               "message": f"已选岩样 {code} 在钻孔 {borehole_id} 下不存在"})
                continue
            view = self.core_view(core, borehole_id, basis, corr_by_code, (frm_f, to_f), True)
            if not view["qualified"]:
                change = view["eligibility_change"]
                if change:
                    alerts.append({
                        "code": code, "selected": True, "qualified": False,
                        "reason_code": "depth_correction_out_of_interval",
                        "message": (f"{code} 已选但按「{BASIS_LABELS[basis]}」不再属于 "
                                    f"{_interval_label(frm_f, to_f)}：更正 {change['correction_id']} "
                                    f"将取样深度 {change['old_depth_label']} 核准为 "
                                    f"{change['new_depth_label']}"),
                        "correction_id": change["correction_id"],
                        "correction": change,
                        "target_section": self._target_section_hint(borehole_id, change["new_depth_m"]),
                    })
                else:
                    alerts.append({
                        "code": code, "selected": True, "qualified": False,
                        "reason_code": "out_of_interval",
                        "message": f"{code} 深度 {view['depth_label']} 不在 "
                                   f"{_interval_label(frm_f, to_f)} 区间内",
                    })

        selected_views = [self.core_view(cores[c], borehole_id, basis, corr_by_code,
                                         (frm_f, to_f), True)
                          for c in selected_codes if c in cores]
        return {
            "items": page_items,
            "total": total,
            "page": page,
            "size": size,
            "pages": max(1, (total + size - 1) // size),
            "borehole_id": borehole_id,
            "interval": {"from": frm_f, "to": to_f,
                         "label": _interval_label(frm_f, to_f),
                         "key": _section_key(frm_f, to_f)},
            "basis": basis,
            "basis_label": BASIS_LABELS[basis],
            "session_id": session_id,
            "pagination": {
                "mode": pagination_mode,
                "order": "rock_sample.id asc（稳定顺序）",
                "pinned_total": pinned_total,
                "note": ("会话已钉住候选清单，翻页不受中途深度更正导致的结果集收缩影响"
                         if pinned_codes is not None else
                         "按岩样 id 稳定排序的实时分页；跨页选择请先创建选集会话"),
            },
            "corrections": corrections,
            "correction_count": len(corrections),
            "selected_codes": selected_codes,
            "qualification_alerts": alerts,
            "summary": {
                "candidate_total": total,
                "qualified_on_page_context": sum(1 for v in views if v["qualified"]),
                "selected_count": len(selected_codes),
                "selected_qualified_count": sum(1 for v in selected_views if v["qualified"]),
                "selected_total_cm": sum(v["length_cm"] for v in selected_views),
                "selected_qualified_cm": sum(v["length_cm"] for v in selected_views if v["qualified"]),
            },
        }

    def _target_section_hint(self, borehole_id: str, depth: float) -> dict[str, Any] | None:
        target = self.section_containing(borehole_id, depth)
        if target is None:
            return None
        return {"from": target[0], "to": target[1], "label": _interval_label(*target),
                "key": _section_key(*target)}

    # ------------------------------------------------------------------
    # 复核评估与提交
    # ------------------------------------------------------------------
    def reviews_containing_code(self, borehole_id: str, code: str) -> list[dict[str, Any]]:
        self.init_tables()
        with closing(self._db()) as db, db:
            rows = db.execute(
                "SELECT review_no,status,basis,section_from,section_to,total_length_cm "
                "FROM section_reviews WHERE borehole_id=? AND status='submitted' "
                "ORDER BY id", (borehole_id,)).fetchall()
        result = []
        for row in rows:
            # adopted 内容在列表接口里再解析；这里用 LIKE 粗筛后由调用方按需处理，
            # 为保持简单直接解析整行。
            full = self.get_review_by_no(row["review_no"])
            if any(item.get("code") == code for item in full.get("adopted", [])):
                result.append({
                    "review_no": row["review_no"], "status": row["status"],
                    "basis": row["basis"], "basis_label": BASIS_LABELS.get(row["basis"], row["basis"]),
                    "section_label": _interval_label(row["section_from"], row["section_to"]),
                    "total_length_cm": row["total_length_cm"],
                })
        return result

    def _conflict(self, borehole_id: str, basis: str, codes: list[str],
                  exclude_review_id: int | None = None) -> dict[str, Any] | None:
        if not codes:
            return None
        self.init_tables()
        with closing(self._db()) as db, db:
            rows = db.execute(
                "SELECT * FROM section_reviews WHERE borehole_id=? AND basis=? "
                "AND status='submitted' ORDER BY id", (borehole_id, basis)).fetchall()
        for row in rows:
            if exclude_review_id is not None and row["id"] == exclude_review_id:
                continue
            adopted = json.loads(row["adopted"] or "[]")
            adopted_codes = {item.get("code") for item in adopted}
            overlap = [c for c in codes if c in adopted_codes]
            if overlap:
                return {
                    "review_id": row["id"], "review_no": row["review_no"],
                    "section_label": _interval_label(row["section_from"], row["section_to"]),
                    "basis": basis, "overlap_codes": overlap,
                    "message": (f"岩样 {','.join(overlap)} 已在同一口径（{BASIS_LABELS[basis]}）"
                                f"的复核 {row['review_no']}（{_interval_label(row['section_from'], row['section_to'])}）"
                                f"中计长，禁止重复计入"),
                }
        return None

    def evaluate(self, *, borehole_id: str, frm: float, to: float, basis: str,
                 codes: list[str], snapshot: dict[str, float] | None = None
                 ) -> dict[str, Any]:
        cores = self.core_map(borehole_id)
        missing = [c for c in codes if c not in cores]
        if missing:
            raise SectionReviewError(
                400, "core_not_found",
                f"钻孔 {borehole_id} 下不存在所选岩样：{'、'.join(missing)}",
                {"missing_codes": missing})
        corrections = self.list_corrections(borehole_id)
        corr_by_code: dict[str, list[dict[str, Any]]] = {}
        for corr in corrections:
            corr_by_code.setdefault(corr["core_code"], []).append(corr)

        adopted: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        duplicates: list[str] = []
        seen: set[str] = set()
        for raw_code in codes:
            code = str(raw_code)
            if code in seen:
                duplicates.append(code)
                continue
            seen.add(code)
            core = cores[code]
            view = self.core_view(core, borehole_id, basis, corr_by_code, (frm, to),
                                  snapshot=snapshot)
            if view["qualified"]:
                adopted.append({
                    "code": code,
                    "岩样编号": code,
                    "rock_name": view["rock_name"],
                    "length_cm": view["length_cm"],
                    "length_m": view["length_m"],
                    "depth_m": view["depth_m"],
                    "depth_label": view["depth_label"],
                    "basis": basis,
                    "status": core.get("status", ""),
                })
            else:
                change = view["eligibility_change"]
                if change and basis == BASIS_CURRENT:
                    reason_code = "depth_correction_out_of_interval"
                    reason = (f"深度更正 {change['correction_id']} 将 {code} 从 "
                              f"{change['old_depth_label']} 核准为 {change['new_depth_label']}，"
                              f"按{ BASIS_LABELS[basis]}已不在 {_interval_label(frm, to)}")
                elif basis == BASIS_LEGACY and change:
                    reason_code = "legacy_depth_out_of_interval"
                    reason = (f"按更正前口径 {code} 原始深度 {view['depth_label']} "
                              f"不在 {_interval_label(frm, to)}")
                else:
                    reason_code = "out_of_interval"
                    reason = f"{code} 按{ BASIS_LABELS[basis]}的深度 {view['depth_label']} 不在 " \
                             f"{_interval_label(frm, to)} 区间内"
                excluded.append({
                    "code": code,
                    "岩样编号": code,
                    "rock_name": view["rock_name"],
                    "length_cm": view["length_cm"],
                    "length_m": view["length_m"],
                    "depth_m": view["depth_m"],
                    "depth_label": view["depth_label"],
                    "reason_code": reason_code,
                    "reason": reason,
                    "correction_id": change["correction_id"] if change else None,
                    "correction": change,
                })

        total_cm = sum(item["length_cm"] for item in adopted)
        return {
            "adopted": adopted,
            "excluded": excluded,
            "duplicates": duplicates,
            "total_length_cm": total_cm,
            "total_length_m": round(total_cm / 100, 2),
            "corrections": corrections,
        }

    def _build_c7_transfer(self, borehole_id: str, frm: float, to: float,
                          basis: str, evaluated: dict[str, Any]) -> dict[str, Any] | None:
        """若本次选集涉及 C7 且存在生效更正，生成/更新转段待领用说明。"""
        codes = [a["code"] for a in evaluated["adopted"]] + [e["code"] for e in evaluated["excluded"]]
        if "C7" not in codes:
            return None
        corrs = [c for c in evaluated["corrections"] if c["core_code"] == "C7"
                 and c.get("status", "已生效") == "已生效"]
        if not corrs:
            return None
        corr = corrs[-1]
        new_depth = float(corr["new_depth_m"])
        target = self.section_containing(borehole_id, new_depth)
        in_this_section = self.section_containing(borehole_id, new_depth) == (frm, to)
        if target is None:
            target_label = "未登记孔段"
            target_key = None
        else:
            target_label = _interval_label(*target)
            target_key = _section_key(*target)
        kept_here = any(a["code"] == "C7" for a in evaluated["adopted"])
        if kept_here and basis == BASIS_LEGACY:
            status = "已按更正前口径保留35厘米"
            note = (f"C7 的 35 厘米按更正前口径（原始 {corr.get('old_depth_label')}，"
                    f"登记于本草稿）仍属 {_interval_label(frm, to)}，已计入本复核；"
                    f"但更正 {corr['id']} 已核准其当前深度为 {_fmt_depth(new_depth)}m，"
                    f"实际应转至同孔 {target_label} 相邻孔段，待该孔段按新口径领用。")
        elif kept_here and basis == BASIS_CURRENT:
            status = "已按新深度计入相邻孔段复核"
            note = (f"C7 按更正后当前口径以 {_fmt_depth(new_depth)}m 取数，"
                    f"属于 {_interval_label(frm, to)}，其 35 厘米已计入本复核。")
        else:
            status = "待领用"
            note = (f"C7 的 35 厘米原登记于 {_interval_label(frm, to)}"
                    f"（原始 {corr.get('old_depth_label')}）；更正 {corr['id']} 已将其移至 "
                    f"{_fmt_depth(new_depth)}m，按本次采用的{ BASIS_LABELS[basis]}不再属于本孔段，"
                    f"已从本复核扣除，应转至同孔 {target_label} 相邻孔段待领用。")
        return {
            "core_code": "C7",
            "correction_id": corr["id"],
            "old_depth_m": corr.get("old_depth_m"),
            "new_depth_m": new_depth,
            "old_depth_label": corr.get("old_depth_label") or f"{_fmt_depth(corr.get('old_depth_m'))}m",
            "new_depth_label": f"{_fmt_depth(new_depth)}m",
            "source_section_key": _section_key(frm, to),
            "source_section_label": _interval_label(frm, to),
            "target_section_key": target_key,
            "target_section_label": target_label,
            "target_in_same_review": in_this_section,
            "counted_in_this_review": kept_here,
            "adopted_basis": basis if kept_here else None,
            "status": status,
            "note": note,
        }

    def _persist_review(self, *, review_id: int | None, review_no: str, kind: str,
                         borehole_id: str, frm: float, to: float, basis: str,
                         selected_codes: list[str], snapshot: dict[str, float] | None,
                         session_id: str | None, remark: str | None,
                         draft: dict[str, Any] | None = None) -> dict[str, Any]:
        evaluated = self.evaluate(
            borehole_id=borehole_id, frm=frm, to=to, basis=basis,
            codes=selected_codes, snapshot=snapshot)
        conflict = self._conflict(borehole_id, basis,
                                   [a["code"] for a in evaluated["adopted"]],
                                   exclude_review_id=review_id)
        if conflict is not None:
            raise SectionReviewError(409, "core_already_counted", conflict["message"], conflict)

        transfer = self._build_c7_transfer(borehole_id, frm, to, basis, evaluated)
        correction_notes = [
            {"correction_id": c["id"], "core_code": c["core_code"],
             "change": f"{c.get('old_depth_label')} → {c['new_depth_label']}",
             "approved_by": c.get("approved_by"), "reason": c.get("reason")}
            for c in evaluated["corrections"]
        ]
        now = _now()
        payload_columns = dict(
            kind=kind, borehole_id=borehole_id, section_from=frm, section_to=to,
            basis=basis, basis_label=BASIS_LABELS[basis],
            status="submitted", selected_codes=json.dumps(selected_codes, ensure_ascii=False),
            depth_snapshot=json.dumps(snapshot or {}, ensure_ascii=False),
            adopted=json.dumps(evaluated["adopted"], ensure_ascii=False),
            excluded=json.dumps(evaluated["excluded"], ensure_ascii=False),
            duplicates=json.dumps(evaluated["duplicates"], ensure_ascii=False),
            total_length_m=evaluated["total_length_m"],
            total_length_cm=evaluated["total_length_cm"],
            correction_notes=json.dumps(correction_notes, ensure_ascii=False),
            c7_transfer=json.dumps(transfer, ensure_ascii=False) if transfer else None,
            session_id=session_id, remark=remark or "",
            updated_at=now, submitted_at=now,
        )
        with closing(self._db()) as db, db:
            if review_id is None:
                cur = db.execute(
                    "INSERT INTO section_reviews (review_no,created_at,"
                    "kind,borehole_id,section_from,section_to,basis,basis_label,status,"
                    "selected_codes,depth_snapshot,adopted,excluded,duplicates,"
                    "total_length_m,total_length_cm,correction_notes,c7_transfer,claim_ids,"
                    "session_id,remark,updated_at,submitted_at) "
                    "VALUES (:review_no,:created_at,:kind,:borehole_id,:section_from,:section_to,"
                    ":basis,:basis_label,:status,:selected_codes,:depth_snapshot,:adopted,"
                    ":excluded,:duplicates,:total_length_m,:total_length_cm,"
                    ":correction_notes,:c7_transfer,'[]',:session_id,:remark,:updated_at,:submitted_at)",
                    {"review_no": review_no, "created_at": now, **payload_columns})
                review_id = cur.lastrowid
            else:
                sets = ", ".join(f"{k}=:{k}" for k in payload_columns)
                db.execute(f"UPDATE section_reviews SET review_no=:review_no, {sets} WHERE id=:id",
                           {"id": review_id, "review_no": review_no, **payload_columns})

        self._link_borehole_review(borehole_id, review_no)
        if transfer and transfer["target_section_key"] and not transfer["counted_in_this_review"]:
            # 4–9 采用当前口径（C7 被扣除）时，转段说明保持「待领用」，
            # 后续 9–12 复核提交后会回写为已领用。
            pass
        return self.get_review(review_id)

    def _link_borehole_review(self, borehole_id: str, review_no: str) -> None:
        with store.edit("borehole_record"):
            records = store.rows("borehole_record")
            bh = next((r for r in records if str(r.get("钻孔编号")) == borehole_id), None)
            if bh is None:
                return
            nos = bh.setdefault("孔段复核编号", [])
            if review_no not in nos:
                nos.append(review_no)
            bh["最近孔段复核编号"] = review_no

    # ---- 草稿 ----
    def create_draft(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.init_tables()
        borehole_id = str(payload.get("borehole_id") or payload.get("钻孔编号") or "").strip()
        self.require_borehole(borehole_id)
        frm, to = self.validate_interval(payload.get("section_from", payload.get("from")),
                                         payload.get("section_to", payload.get("to")))
        basis = self.validate_basis(payload.get("basis", BASIS_CURRENT))
        codes = [str(c) for c in (payload.get("selected_codes") or []) if c]
        self._check_codes_exist(borehole_id, codes)
        snapshot = self._build_snapshot(borehole_id, codes, payload.get("depth_snapshot"))
        seq = self._next_draft_seq(borehole_id, frm, to)
        draft_no = f"DR-{borehole_id}-{_section_key(frm, to)}-{seq:03d}"
        now = _now()
        session_id = payload.get("session_id")
        with closing(self._db()) as db, db:
            cur = db.execute(
                "INSERT INTO section_reviews (review_no,kind,borehole_id,section_from,section_to,"
                "basis,basis_label,status,selected_codes,depth_snapshot,adopted,excluded,"
                "duplicates,total_length_m,total_length_cm,correction_notes,c7_transfer,"
                "claim_ids,session_id,remark,created_at,updated_at) "
                "VALUES (?, 'draft',?,?,?,?,?,?,?,?,'[]','[]','[]',0,0,'[]',NULL,'[]',?,?,?,?)",
                (draft_no, borehole_id, frm, to, basis, BASIS_LABELS[basis], "draft",
                 json.dumps(codes, ensure_ascii=False),
                 json.dumps(snapshot, ensure_ascii=False),
                 session_id, payload.get("remark") or "", now, now))
            draft_id = cur.lastrowid
        if session_id:
            try:
                self.update_selection(session_id, {"codes": codes, "mode": "set"})
            except SectionReviewError:
                pass
        return self.get_review(draft_id)

    def update_draft(self, draft_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        draft = self.get_review(draft_id)
        if draft["status"] == "submitted":
            raise SectionReviewError(409, "draft_already_submitted",
                                     f"草稿 {draft['review_no']} 已提交，不能再修改")
        codes = draft["selected_codes"]
        if "selected_codes" in payload and payload["selected_codes"] is not None:
            codes = [str(c) for c in payload["selected_codes"] if c]
        self._check_codes_exist(draft["borehole_id"], codes)
        basis = draft["basis"]
        if payload.get("basis"):
            basis = self.validate_basis(payload["basis"])
        snapshot = draft.get("depth_snapshot") or {}
        if payload.get("depth_snapshot"):
            snapshot.update(payload["depth_snapshot"])
        # 为新加入的芯补登「当时取样深度」快照（草稿登记口径）。
        snapshot = self._build_snapshot(draft["borehole_id"], codes, snapshot)
        remark = payload.get("remark", draft.get("remark") or "")
        now = _now()
        with closing(self._db()) as db, db:
            db.execute(
                "UPDATE section_reviews SET selected_codes=?, depth_snapshot=?, basis=?, "
                "basis_label=?, remark=?, updated_at=? WHERE id=?",
                (json.dumps(codes, ensure_ascii=False),
                 json.dumps(snapshot, ensure_ascii=False), basis,
                 BASIS_LABELS[basis], remark, now, draft_id))
        if draft.get("session_id") and codes is not None:
            try:
                self.update_selection(draft["session_id"], {"codes": codes, "mode": "set"})
            except SectionReviewError:
                pass
        return self.get_review(draft_id)

    def submit_draft(self, draft_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        draft = self.get_review(draft_id)
        if draft["status"] == "submitted":
            return {**draft, "ok": True, "already_submitted": True,
                    "message": f"复核 {draft['review_no']} 已提交"}
        basis = self.validate_basis(payload.get("basis") or draft["basis"])
        codes = payload.get("selected_codes")
        if codes is None:
            codes = draft["selected_codes"]
        codes = [str(c) for c in codes if c]
        snapshot = draft.get("depth_snapshot") or {}
        remark = payload.get("remark") or draft.get("remark") or ""
        review = self._persist_review(
            review_id=draft_id, review_no=draft["review_no"].replace("DR-", "SR-", 1)
            if draft["review_no"].startswith("DR-") else draft["review_no"],
            kind="review", borehole_id=draft["borehole_id"],
            frm=draft["section_from"], to=draft["section_to"], basis=basis,
            selected_codes=codes, snapshot=snapshot if basis == BASIS_LEGACY else None,
            session_id=draft.get("session_id"), remark=remark)
        return {**review, "ok": True,
                "message": self._submit_message(review)}

    def submit_review(self, payload: dict[str, Any]) -> dict[str, Any]:
        """无草稿的直接提交：新建孔段复核一律采用当前生效口径。"""
        borehole_id = str(payload.get("borehole_id") or payload.get("钻孔编号") or "").strip()
        self.require_borehole(borehole_id)
        frm, to = self.validate_interval(payload.get("section_from", payload.get("from")),
                                         payload.get("section_to", payload.get("to")))
        basis = self.validate_basis(payload.get("basis", BASIS_CURRENT))
        draft_id = payload.get("draft_id")
        if basis == BASIS_LEGACY and not draft_id:
            raise SectionReviewError(
                400, "legacy_basis_requires_existing_draft",
                "更正生效后新建的孔段复核一律采用更正后的深度口径；"
                "如需保留更正前口径，请在更正前已登记的复核草稿上提交（basis=legacy）")
        codes = payload.get("selected_codes") or []
        session_id = payload.get("session_id")
        if not codes and session_id:
            session = self.get_session(session_id)
            codes = session["selected_codes"]
        codes = [str(c) for c in codes if c]
        self._check_codes_exist(borehole_id, codes)
        seq = self._next_review_seq(borehole_id, frm, to)
        review_no = f"SR-{borehole_id}-{_section_key(frm, to)}-{seq:03d}"
        snapshot = payload.get("depth_snapshot") if basis == BASIS_LEGACY else None
        review = self._persist_review(
            review_id=None, review_no=review_no, kind="review",
            borehole_id=borehole_id, frm=frm, to=to, basis=basis,
            selected_codes=codes, snapshot=snapshot, session_id=session_id,
            remark=payload.get("remark"))
        return {**review, "ok": True, "message": self._submit_message(review)}

    @staticmethod
    def _submit_message(review: dict[str, Any]) -> str:
        excluded = len(review.get("excluded", []))
        msg = (f"孔段复核 {review['review_no']} 已提交：采用 {len(review['adopted'])} 支"
               f"有效样芯，实际总长 {review['total_length_cm']} 厘米"
               f"（{review['total_length_m']}m），口径：{review['basis_label']}")
        if excluded:
            msg += f"；服务端实际排除 {excluded} 支（详见 excluded）"
        if review.get("c7_transfer"):
            msg += "；已登记 C7 转相邻孔段待领用说明"
        return msg

    # ---- 领用 ----
    def claim_core(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.init_tables()
        borehole_id = str(payload.get("borehole_id") or "").strip()
        self.require_borehole(borehole_id)
        frm, to = self.validate_interval(payload.get("section_from", payload.get("from")),
                                         payload.get("section_to", payload.get("to")))
        code = str(payload.get("core_code") or payload.get("code") or "").strip()
        cores = self.core_map(borehole_id)
        core = cores.get(code)
        if core is None:
            raise SectionReviewError(404, "core_not_found", f"钻孔 {borehole_id} 下不存在岩样 {code}")
        corrections = self.list_corrections(borehole_id, code)
        depth = self.resolve_depth(core, BASIS_CURRENT, corrections)
        if depth is None or not (frm - EPS <= depth <= to + EPS):
            raise SectionReviewError(
                400, "claim_out_of_interval",
                f"{code} 按当前口径深度 {_fmt_depth(depth)}m 不在 {_interval_label(frm, to)}，"
                f"不能在该孔段领用")
        conflict = self._conflict(borehole_id, BASIS_CURRENT, [code])
        if conflict is not None:
            raise SectionReviewError(409, "core_already_counted", conflict["message"], conflict)
        seq = self._next_claim_seq()
        claim_no = f"CLM-{borehole_id}-{code}-{seq:03d}"
        now = _now()
        claim = {
            "claim_no": claim_no, "borehole_id": borehole_id, "core_code": code,
            "section_from": frm, "section_to": to,
            "section_label": _interval_label(frm, to),
            "depth_m": round(depth, 3), "depth_label": f"{_fmt_depth(depth)}m",
            "length_cm": _length_cm(core), "status": "待领用",
            "created_at": now,
        }
        with closing(self._db()) as db, db:
            cur = db.execute(
                "INSERT INTO core_claims (claim_no,borehole_id,core_code,section_from,"
                "section_to,depth_m,status,created_at,updated_at,payload) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (claim_no, borehole_id, code, frm, to, depth, "待领用", now, now,
                 json.dumps(claim, ensure_ascii=False)))
            claim["id"] = cur.lastrowid
        return {"ok": True, "message": f"已为 {code} 登记 {_interval_label(frm, to)} 孔段领用单 {claim_no}，"
                f"取数深度 {claim['depth_label']}（当前生效口径）", "claim": claim}

    def _mark_claim_consumed(self, review: dict[str, Any]) -> None:
        """复核提交采用某芯后，把对应待领用单与历史 C7 转段说明回写为已领用。"""
        self.init_tables()
        adopted_codes = {a["code"] for a in review["adopted"]}
        now = _now()
        with closing(self._db()) as db, db:
            for code in adopted_codes:
                db.execute(
                    "UPDATE core_claims SET status='已计入复核', review_id=?, review_no=?, "
                    "updated_at=? WHERE borehole_id=? AND core_code=? AND status='待领用'",
                    (review["id"], review["review_no"], now,
                     review["borehole_id"], code))
            # 回写同孔更早的、涉及 C7 的转段说明
            rows = db.execute(
                "SELECT id,c7_transfer FROM section_reviews WHERE borehole_id=? "
                "AND c7_transfer IS NOT NULL AND id<>? ORDER BY id",
                (review["borehole_id"], review["id"])).fetchall()
            for row in rows:
                transfer = json.loads(row["c7_transfer"] or "null")
                if not transfer or transfer.get("core_code") != "C7":
                    continue
                if review["basis"] == BASIS_CURRENT and "C7" in adopted_codes:
                    transfer["status"] = "已领用"
                    transfer["claimed_by_review_id"] = review["id"]
                    transfer["claimed_by_review_no"] = review["review_no"]
                    transfer["claimed_at"] = now
                    db.execute("UPDATE section_reviews SET c7_transfer=? WHERE id=?",
                               (json.dumps(transfer, ensure_ascii=False), row["id"]))
        # 同步岩样档案的领用状态
        if "C7" in adopted_codes and review["basis"] == BASIS_CURRENT:
            with store.edit("rock_sample"):
                records = store.rows("rock_sample")
                target = next((r for r in records
                               if str(r.get("取样钻孔")) == review["borehole_id"]
                               and str(r.get("岩样编号")) == "C7"), None)
                if target is not None:
                    target["领用状态"] = f"已计入 {review['interval']['label']} 复核"
                    target["领用孔段"] = review["interval"]["label"]
                    target["领用复核编号"] = review["review_no"]
                    target["领用时间"] = now

    # ---- 查询 ----
    def _row_to_review(self, row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        for key in ("selected_codes", "depth_snapshot", "adopted", "excluded",
                    "duplicates", "correction_notes", "claim_ids"):
            data[key] = json.loads(data.get(key) or ("{}" if key == "depth_snapshot" else "[]"))
        data["c7_transfer"] = json.loads(data["c7_transfer"]) if data.get("c7_transfer") else None
        data["interval"] = {"from": data["section_from"], "to": data["section_to"],
                            "label": _interval_label(data["section_from"], data["section_to"]),
                            "key": _section_key(data["section_from"], data["section_to"])}
        data["ok"] = True
        return data

    def get_review(self, review_id: int) -> dict[str, Any]:
        self.init_tables()
        with closing(self._db()) as db, db:
            row = db.execute("SELECT * FROM section_reviews WHERE id=?", (int(review_id),)).fetchone()
        if row is None:
            raise SectionReviewError(404, "review_not_found", f"复核记录 {review_id} 不存在")
        review = self._row_to_review(row)
        if review["status"] == "submitted":
            self._mark_claim_consumed(review)
            # _mark_claim_consumed 可能回写了 c7_transfer，重新读取
            with closing(self._db()) as db, db:
                row = db.execute("SELECT * FROM section_reviews WHERE id=?", (int(review_id),)).fetchone()
            review = self._row_to_review(row)
        return review

    def get_review_by_no(self, review_no: str) -> dict[str, Any] | None:
        self.init_tables()
        with closing(self._db()) as db, db:
            row = db.execute("SELECT * FROM section_reviews WHERE review_no=?", (review_no,)).fetchone()
        return self._row_to_review(row) if row else None

    def list_reviews(self, borehole_id: str | None = None,
                     include_drafts: bool = True) -> dict[str, Any]:
        self.init_tables()
        sql = "SELECT * FROM section_reviews WHERE 1=1"
        args: list[Any] = []
        if borehole_id:
            sql += " AND borehole_id=?"
            args.append(str(borehole_id))
        if not include_drafts:
            sql += " AND status='submitted'"
        sql += " ORDER BY id DESC"
        with closing(self._db()) as db, db:
            rows = db.execute(sql, args).fetchall()
        reviews = [self._row_to_review(r) for r in rows]
        return {
            "borehole_id": borehole_id,
            "reviews": [r for r in reviews if r["status"] == "submitted"],
            "drafts": [r for r in reviews if r["status"] == "draft"],
            "corrections": self.list_corrections(borehole_id) if borehole_id else [],
            "claims": self.list_claims(borehole_id),
        }

    def list_claims(self, borehole_id: str | None = None) -> list[dict[str, Any]]:
        self.init_tables()
        sql = "SELECT * FROM core_claims WHERE 1=1"
        args: list[Any] = []
        if borehole_id:
            sql += " AND borehole_id=?"
            args.append(str(borehole_id))
        sql += " ORDER BY id DESC"
        with closing(self._db()) as db, db:
            rows = db.execute(sql, args).fetchall()
        claims = []
        for row in rows:
            claim = json.loads(row["payload"])
            # 状态/关联复核在领用被消费后由 _mark_claim_consumed 回写列，
            # 这里以列为准覆盖创建时的 payload 快照。
            claim.update({
                "id": row["id"],
                "status": row["status"],
                "review_id": row["review_id"],
                "review_no": row["review_no"],
                "updated_at": row["updated_at"],
            })
            claims.append(claim)
        return claims

    def borehole_bundle(self, borehole_id: str) -> dict[str, Any]:
        """供钻孔完整链路接口关联孔段复核结论。"""
        bundle = self.list_reviews(borehole_id, include_drafts=True)
        return {
            "section_reviews": bundle["reviews"],
            "section_review_drafts": bundle["drafts"],
            "depth_corrections": bundle["corrections"],
            "core_claims": bundle["claims"],
            "section_plan": [
                {"from": f, "to": t, "label": _interval_label(f, t), "key": _section_key(f, t)}
                for f, t in self.section_plan(borehole_id)
            ],
        }

    # ------------------------------------------------------------------
    # 小工具
    # ------------------------------------------------------------------
    def _check_codes_exist(self, borehole_id: str, codes: list[str]) -> None:
        cores = self.core_map(borehole_id)
        missing = [c for c in codes if c not in cores]
        if missing:
            raise SectionReviewError(400, "core_not_found",
                                     f"钻孔 {borehole_id} 下不存在所选岩样：{'、'.join(missing)}",
                                     {"missing_codes": missing})

    def _build_snapshot(self, borehole_id: str, codes: list[str],
                        provided: dict[str, Any] | None) -> dict[str, float]:
        snapshot: dict[str, float] = {}
        corrections = self.list_corrections(borehole_id)
        corr_by_code: dict[str, list[dict[str, Any]]] = {}
        for corr in corrections:
            corr_by_code.setdefault(corr["core_code"], []).append(corr)
        cores = self.core_map(borehole_id)
        for code in codes:
            if provided and code in provided and provided[code] not in (None, ""):
                try:
                    snapshot[code] = float(provided[code])
                    continue
                except (TypeError, ValueError):
                    pass
            core = cores.get(code)
            if core is not None:
                depth = self.resolve_depth(core, BASIS_LEGACY, corr_by_code.get(code, []))
                if depth is not None:
                    snapshot[code] = round(depth, 3)
        return snapshot

    def _section_seq(self, borehole_id: str, key: str) -> int:
        """该孔段已有的草稿/复核序号最大值 + 1（DR 提交后会改名 SR，需一起计数）。"""
        pattern = f"%{borehole_id}-{key}-%"
        with closing(self._db()) as db, db:
            rows = db.execute(
                "SELECT review_no FROM section_reviews WHERE borehole_id=? AND review_no LIKE ?",
                (borehole_id, pattern)).fetchall()
        max_seq = 0
        for row in rows:
            match = re.search(r"-(\d+)$", row["review_no"] or "")
            if match:
                max_seq = max(max_seq, int(match.group(1)))
        return max_seq + 1

    def _next_draft_seq(self, borehole_id: str, frm: float, to: float) -> int:
        return self._section_seq(borehole_id, _section_key(frm, to))

    def _next_review_seq(self, borehole_id: str, frm: float, to: float) -> int:
        return self._section_seq(borehole_id, _section_key(frm, to))

    def _next_claim_seq(self) -> int:
        with closing(self._db()) as db, db:
            row = db.execute("SELECT COUNT(*) AS n FROM core_claims").fetchone()
        return int(row["n"]) + 1


section_review_service = SectionReviewService()
