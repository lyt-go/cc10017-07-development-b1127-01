# 岩土工程勘察数据管理系统

岩土工程师、钻探技师和试验员共同管理勘察钻孔数据，记录岩土样品试验结果，核验地层分层后按勘察规范编制报告。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块 + 1张分样交接单配置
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
| 土样采集 | `soil_sample` | 土样档案 | 样品编号、取样钻孔、取样深度、留样克数 |
| 室内试验 | `lab_test` | 试验记录 | 试验编号、样品编号、试验项目、实际用量克数 |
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

## 分样交接单（留样克数台账）

试验室不再逐次登记土样，而是按检测项目批量领用同一土样的留样：

- 分样交接单以 `split_handover` 键登记，明细按检测项目记录申请克数；提交后立即接单，
  返回「本轮可开做项目」与「待补样项目」。交接单放在辅助台账里，不改变概览/健康检查的 18 模块口径。
- 接单只做预留，真正的扣减发生在室内试验「开始试验」：按本次实际用量扣减单内明细，
  授权量不能超过同一样品当时的可用余额，且不能跨钻孔借扣。
- 同一张交接单重复提交、同一份回执重复发送只生效一次，扣减幂等。
- 补样登记（土样送检登记或交接单上的「补样」动作）保留原缺口克数与原交接单/明细线索；
  补齐缺口后重新接单，再开始试验。
- 留样克数未登记的历史样品，可用量与可用余额返回 `null`（未知，不能当 0 克）；
  `查询原样品` 会列出没有克数记录的历史试验，可在土样送检登记补录。
- 用样审计接口 `GET /api/sample-usage/audit` 核对每笔进入试验的克数都能对应到已允许的同孔留样。

常用接口：

```text
POST /api/split_handover                      {values:{样品编号, 明细:[{试验项目,申请克数}]}}
POST /api/split_handover/{id}/actions          接单 / 补样 / 完成交接
GET  /api/split-handover/{单号}/status         本轮可开做项目、待补样项目、待办项目
GET  /api/sample-stock/{样品编号}              可用量、已预留、可用余额、历史未记录试验
POST /api/lab_test/{id}/actions                领用 / 开始试验（可带 实际用量克数、回执编号）
POST /api/soil_sample/{id}/actions             送检登记 / 补样登记 / 查询原样品
```

## 约定

- 全部模块共享前端工作台和一套资源路由。各模块的业务规则位于 `backend/app/services/`。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
