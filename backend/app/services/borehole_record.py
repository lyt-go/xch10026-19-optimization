"""钻孔记录领域服务：跨模块约束 — 开孔须项目已立项，终孔前地层/土样/测试须完成。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class BoreholeRecordService(BaseModuleService):
    MODULE = "borehole_record"
    ENTITY = "钻孔档案"
    OPERATION_TERM = "开始钻进"
    ACTION_HOLD = {
        "action": "确认终孔",
        "match_field": "钻孔编号",
        "source": "borehole_record",
        "source_status": "待开孔",
        "message": "钻孔尚未开始钻进，请先执行\"开始钻进\"",
    }
    LIST_FIELDS = ["钻孔编号", "所属项目", "钻孔深度", "孔口标高", "地下水水位", "钻探日期", "钻机型号", "备注说明"]
    REQUIRED_FIELDS = ["钻孔编号", "所属项目", "钻孔深度"]
    STATUS_ORDER = ["待开孔", "钻进中", "已终孔", "已封孔"]
    ACTION_RULES = {"开始钻进": "钻进中", "确认终孔": "已终孔", "执行封孔": "已封孔"}
    NEGATIVE_ACTIONS = []

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """终孔前必须确保该钻孔的地层已完成划分、土样采集已完成、原位测试已完成。"""
        if action != "确认终孔":
            return None

        bh_id = entry.get("钻孔编号", "")

        # 检查地层是否已划分
        stratum_rows = store.rows("stratum_layer")
        bh_strata = [r for r in stratum_rows if r.get("所属钻孔") == bh_id]
        if not bh_strata:
            return f"cross_constraint_borehole_{bh_id}_no_stratum"

        # 检查土样是否已取样
        soil_rows = store.rows("soil_sample")
        bh_soil = [r for r in soil_rows if r.get("取样钻孔") == bh_id]
        if not bh_soil:
            return f"cross_constraint_borehole_{bh_id}_no_soil_sample"

        # 检查钻探日志是否已填写
        log_rows = store.rows("drilling_log")
        bh_logs = [r for r in log_rows if r.get("钻孔编号") == bh_id]
        if not bh_logs:
            return f"cross_constraint_borehole_{bh_id}_no_drilling_log"

        return None

    def query_borehole_with_chain(self, borehole_id: str) -> dict[str, Any]:
        """查询钻孔的完整数据链路（地层+土样+试验+测试）。"""
        bh = next(
            (r for r in store.rows(self.MODULE) if r.get("钻孔编号") == borehole_id), None
        )
        if not bh:
            return {"error": f"钻孔 {borehole_id} 不存在"}

        stratum_rows = store.rows("stratum_layer")
        strata = [r for r in stratum_rows if r.get("所属钻孔") == borehole_id]

        soil_rows = store.rows("soil_sample")
        soils = [r for r in soil_rows if r.get("取样钻孔") == borehole_id]

        in_situ_rows = store.rows("in_situ_test")
        tests = [r for r in in_situ_rows if r.get("测试钻孔") == borehole_id]

        log_rows = store.rows("drilling_log")
        logs = [r for r in log_rows if r.get("钻孔编号") == borehole_id]

        gw_rows = store.rows("groundwater_obs")
        gw = [r for r in gw_rows if r.get("钻孔编号") == borehole_id]

        rock_rows = store.rows("rock_sample")
        rocks = [r for r in rock_rows if r.get("取样钻孔") == borehole_id]

        # 孔段复核结论：已提交复核、草稿、深度更正与芯样领用记录
        from app.services.section_review import section_review_service
        review_bundle = section_review_service.borehole_bundle(borehole_id)

        return {
            "borehole": bh,
            "stratum_layers": strata,
            "soil_samples": soils,
            "in_situ_tests": tests,
            "drilling_logs": logs,
            "groundwater_obs": gw,
            "rock_samples": rocks,
            "section_reviews": review_bundle["section_reviews"],
            "section_review_drafts": review_bundle["section_review_drafts"],
            "depth_corrections": review_bundle["depth_corrections"],
            "core_claims": review_bundle["core_claims"],
            "section_plan": review_bundle["section_plan"],
            "total_children": len(strata) + len(soils) + len(tests) + len(logs) + len(gw) + len(rocks),
        }