"""业务路由汇总：孔段复核专用路由优先，通用资源路由兜底按模块分派。"""
from __future__ import annotations

from app.routers import resource, section_review

# 顺序很重要：section_review 下的 /api/section-reviews/... 必须先于
# resource 的 /api/{module}、/api/{module}/{entry_id} 注册，
# 否则会被通用模块路由抢先匹配成未知模块。
ROUTERS = [section_review, resource]
