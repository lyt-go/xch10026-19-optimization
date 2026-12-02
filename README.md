# 岩土工程勘察数据管理系统

岩土工程师、钻探技师和试验员共同管理勘察钻孔数据，记录岩土样品试验结果，核验地层分层后按勘察规范编制报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 项目登记 | `project_register` | 勘察项目 | 项目编号、项目名称、工程地点 |
| 钻孔记录 | `borehole_record` | 钻孔档案 | 钻孔编号、所属项目、钻孔深度 |
| 地层划分 | `stratum_layer` | 地层记录 | 所属钻孔、层序编号、层底深度 |
| 土样采集 | `soil_sample` | 土样档案 | 样品编号、取样钻孔、取样深度 |
| 室内试验 | `lab_test` | 试验记录 | 试验编号、样品编号、试验项目 |
| 原位测试 | `in_situ_test` | 测试记录 | 测试编号、测试钻孔、测试类型 |
| 岩样鉴定 | `rock_sample` | 岩样档案 | 岩样编号、取样钻孔、岩石名称 |
| 水文观测 | `groundwater_obs` | 水文记录 | 钻孔编号、初见水位、稳定水位 |
| 钻探日志 | `drilling_log` | 钻探记录 | 钻孔编号、钻进回次、进尺深度 |
| 测绘布点 | `survey_point` | 测点档案 | 测点编号、所属项目、坐标X |
| 剖面图编绘 | `profile_section` | 剖面资料 | 剖面编号、所属项目、剖面起点 |
| 承载力分析 | `bearing_capacity` | 分析结果 | 分析对象、持力层深度、承载力特征值 |
| 物探测试 | `seismic_survey` | 物探数据 | 测线编号、测试方法、测线长度 |
| 参数统计 | `parameter_stat` | 统计成果 | 统计范围、参数名称、样本数量 |
| 勘察报告 | `survey_report` | 报告编制 | 报告编号、所属项目、报告章节 |
| 质量审查 | `quality_check` | 审查记录 | 审查对象、审查类型、审查标准 |
| 仪器标定 | `equipment_calib` | 标定记录 | 仪器名称、仪器编号、标定日期 |
| 数据归档 | `data_archive` | 归档档案 | 归档对象、归档类型、数据量 |

## K42 岩样分页选集与孔段复核

岩样鉴定模块在通用列表之外，新增了「按钻孔进尺区间跨页选集 → 孔段复核提交 → 钻孔详情核对」的
专用链路（`app/services/section_review.py` + `app/routers/section_review.py`，
前端 `src/views/SectionReviewWorkspace.vue`、`src/views/BoreholeReviewPanel.vue`）。

示例数据内置 K42 钻孔：4–9m 原孔段有 C1–C4、C7（35cm，原登记 8.30m）、C8（7.75m）共 6 支
待鉴定岩芯，每页 5 条时 C7 在第一页、C8 在第二页；9–12m 相邻孔段有 C5、C6，C7 经
`CORR-K42-C7-01` 核准更正到 9.20m。

关键机制：

- **稳定分页**：选集会话（`review_sessions`）在首次检索时按岩样 id 稳定顺序钉住候选清单，
  翻页走会话快照；中途深度更正使实时结果集收缩（C7 移出 4–9m）不会造成 offset 漂移、
  漏掉第二页的 C8。已选样芯按岩样编号跨页记忆（服务端会话 + 前端托盘）。
- **深度口径**：`current`（已生效，应用全部更正，C7=9.20m）与 `legacy`（更正前，使用草稿
  登记的原始深度快照，C7=8.30m）。更正前已存在的草稿可在提交时二选一：保留更正前口径
  （C7 的 35cm 取得原采用资格）或升级当前口径（只扣除 C7 的 35cm、保留 C8）；新建复核
  一律 `current`，直接以 `legacy` 提交会被拒绝。
- **服务端权威校验**：提交接口同时校验钻孔编号、深度口径、区间（起点<终点）；区间外样芯
  进入 `excluded` 且不计总长；同孔同口径同一支样芯不得在多份已提交复核中重复计长
  （409 `core_already_counted`）；同次请求重复编号自动去重。
- **转段与领用**：提交结果写入 `adopted`、`excluded`、`total_length_cm/m`、`basis`、
  `c7_transfer`（C7 是否按新深度转 9–12m 待领用）；9–12m 复核按 9.2m 领用 C7 后，
  原 4–9m 复核上的转段说明回写为「已领用」并关联新复核编号。

主要接口（均在 `/api` 下）：

| 方法与路径 | 作用 |
| --- | --- |
| `GET /section-reviews/rock-cores/search` | 区间分页检索（`borehole_id/from/to/basis/page/size/session_id`），返回资格、更正变更、告警与已选汇总 |
| `POST /section-reviews/sessions` | 建立选集会话并钉住候选顺序 |
| `POST /section-reviews/sessions/{id}/selection` | 跨页增删/切换已选样芯 |
| `GET/POST /section-reviews/corrections` | 查询/核准深度更正（核准后同步岩样当前深度） |
| `POST /section-reviews/drafts`、`POST /drafts/{id}/update`、`POST /drafts/{id}/submit` | 草稿登记、更新、按选定口径提交 |
| `POST /section-reviews` | 无草稿直接提交（强制 current 口径） |
| `POST /section-reviews/claim` | 相邻孔段芯样领用登记 |
| `GET /section-reviews`、`GET /section-reviews/{id}` | 复核列表/详情（含采用值与服务端排除项） |
| `GET /borehole/{borehole_id}/section-reviews` | 钻孔维度复核详情（也并入 `/api/borehole/{id}/chain`） |

前端入口：侧边栏「孔段复核工作台」(`/section-review`)，岩样鉴定页内嵌同一工作台，
钻孔记录页内嵌「钻孔孔段复核详情」面板。后端场景测试见 `backend/tests/test_k42_section_review.py`
（`cd backend && .venv/bin/python -m pytest tests/ -q`）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
