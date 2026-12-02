"""pytest 引导：把内存仓库固定到独立临时 sqlite，避免污染运行期数据。"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

# 必须在导入 app.* 之前设置；若评测环境已指定 WORKBENCH_DB 则尊重它。
if not os.environ.get("WORKBENCH_DB"):
    _dir = Path(tempfile.mkdtemp(prefix="k42-section-review-"))
    os.environ["WORKBENCH_DB"] = str(_dir / "workbench.sqlite3")
