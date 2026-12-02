"""岩样鉴定领域服务：跨模块约束 — 取样以钻孔为前提，鉴定后联动土层划分。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class RockSampleService(BaseModuleService):
    MODULE = "rock_sample"
    ENTITY = "岩样档案"
    OPERATION_TERM = "确认鉴定"
    ACTION_HOLD = None
    LIST_FIELDS = ["岩样编号", "取样钻孔", "岩石名称", "风化程度", "RQD指标", "鉴定人", "鉴定日期", "取样深度", "岩芯长度", "备注说明"]
    REQUIRED_FIELDS = ["岩样编号", "取样钻孔", "岩石名称"]
    STATUS_ORDER = ["待鉴定", "已鉴定", "已复核", "需补充"]
    ACTION_RULES = {"确认鉴定": "已鉴定", "提交复核": "已复核", "补充信息": "需补充"}
    NEGATIVE_ACTIONS = []

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """确认鉴定前钻孔须已钻进。"""
        if action == "确认鉴定":
            bh_id = entry.get("取样钻孔", "")
            bh_rows = store.rows("borehole_record")
            bh = next((r for r in bh_rows if r.get("钻孔编号") == bh_id), None)
            if not bh:
                return f"cross_constraint_rock_sample_{bh_id}_borehole_not_found"
            if bh.get("status") == "待开孔":
                return f"cross_constraint_rock_sample_{bh_id}_borehole_not_started"
        return None

    def compute_rqd_summary(self, borehole_id: str) -> dict[str, Any]:
        """计算指定钻孔的RQD汇总统计。"""
        rows = store.rows(self.MODULE)
        rqd_values = []
        for r in rows:
            if r.get("取样钻孔") == borehole_id:
                try:
                    val = float(str(r.get("RQD指标", "0")).replace("%", "").strip())
                    rqd_values.append(val)
                except (ValueError, TypeError):
                    continue
        if not rqd_values:
            return {"borehole_id": borehole_id, "rqd_count": 0, "avg_rqd": 0}
        return {
            "borehole_id": borehole_id,
            "rqd_count": len(rqd_values),
            "avg_rqd": round(sum(rqd_values) / len(rqd_values), 1),
            "min_rqd": min(rqd_values),
            "max_rqd": max(rqd_values),
            "quality": "优良" if sum(rqd_values) / len(rqd_values) >= 75 else "一般" if sum(rqd_values) / len(rqd_values) >= 50 else "较差",
        }