# 面向固定电商经营分析场景的可审计混合式数据分析 Agent

用自然语言查询电商经营指标，自动生成 SQL、Plotly 图表与 Markdown 分析报告，并保留完整可审计的逐步执行轨迹。

---

## 项目定位

这是一个面向**固定电商业务域**的混合式数据分析 Agent，核心特点：

- **混合路线**：确定性 SQL 模板负责核心指标（稳定性优先），LLM 负责选表、修复和报告润色
- **可审计**：每次查询的执行步骤、生成 SQL、原始结果、图表数据均持久化到 `trace` 表，前端可逐步展开
- **有界修复**：SQL 执行失败时最多自动修复 3 次，路由逻辑由 LangGraph 条件边显式控制
- **越界拒答**：对超出业务范围的问题（广告 ROI、利润率、供应商等）给出确定性拒绝

这不是通用 NL2SQL 平台，而是专为可控电商经营分析设计的工程化 Agent。

---

## 技术栈

| 层次 | 技术 |
|------|------|
| 前端 | React 18 + Vite + TypeScript |
| 后端 | Python 3.11 + FastAPI + LangGraph |
| 数据库 | PostgreSQL 16（三 schema：`biz` / `system` / `trace`） |
| 图表执行 | Docker 隔离沙箱（Pandas + Plotly） |
| 元数据 | `metadata/schema.yaml` 驱动，无管理 UI |
| LLM | OpenAI 兼容接口（测试环境：SiliconFlow + `Qwen/Qwen2.5-7B-Instruct`） |
| 评测 | JSONL 评测集 + 自定义 batch runner |

---

## Agent 工作流

```
用户提问
   │
   ▼
resolve_followup   ← 识别追问，继承上轮 metric 和时间窗
   │
   ▼
select_schema      ← 确定性越界检查 + LLM 辅助选表
   │
   ├──[rejected]──────────────────────────────────┐
   ▼                                               │
nl2sql             ← 规则 SQL 优先，LLM 辅助兜底   │
   │                                               │
   ▼                                               │
execute_sql ──[error, retries < 3]──► fix_sql      │
   │                          ▲           │        │
   │                          └───────────┘        │
   │[success 或 retries 耗尽]                       │
   ▼                                               │
execute_python     ← Docker 沙箱生成 Plotly 图表   │
   │                                               │
   ▼                                               │
generate_report ◄──────────────────────────────────┘
   │
   ▼
返回：报告 + SQL + 图表 + Trace
```

---

## 支持的分析能力

| 指标 | 支持维度 |
|------|---------|
| GMV / 订单量趋势 | 周 / 日 / 渠道 / 城市级别拆分 |
| 退款率分析 | 趋势、维度拆分、当期 vs 上期对比 |
| 客单价（AOV） | 趋势与分组对比 |
| 品类销售排行 | 按 GMV / 销量 |
| 活动 GMV 贡献 | 关联折扣、闪购、优惠券 |
| 复购率分析 | 总览与维度拆分 |
| 多轮追问 | 继承上轮 metric，支持维度细化、时间窗调整、渠道过滤 |

**明确拒绝**：流量 / UV / PV、广告投放 / ROAS / ROI、利润率 / 毛利、供应商、客服满意度、员工数据等超出当前数据域的问题。

---

## 数据库设计

```
biz schema（业务数据）
├── categories       商品分类（支持父子级）
├── products         商品（分类、价格、库存）
├── users            用户（渠道、城市、年龄段、城市级别）
├── orders           订单（状态、GMV、支付方式、地域）
├── order_items      订单明细（商品、数量、单价）
├── refunds          退款记录
├── campaigns        营销活动（折扣 / 闪购 / 优惠券）
└── order_campaigns  订单与活动关联

system schema（会话管理）
├── sessions         会话（含标题、时间）
└── messages         消息（含 trace_id 关联）

trace schema（审计）
└── trace_records    执行轨迹（steps JSON、final_sql、result_json、
                     chart_json、report_md、llm_tokens、duration_ms、status）
```

种子数据规模：分类 16 个 / 商品 120 件 / 用户 800 人 / 订单 4000 条 / 退款约 110 条

---

## 项目结构

```
Agent/
├── backend/
│   ├── agent/
│   │   ├── graph.py          LangGraph StateGraph 主流程
│   │   ├── nodes.py          全部节点逻辑（规则 SQL + LLM 辅助）
│   │   └── state.py          AgentState dataclass
│   ├── routers/
│   │   └── query.py          FastAPI 路由，trace 持久化写入
│   ├── eval/
│   │   ├── run_eval.py       批量评测 runner
│   │   ├── dev_set.jsonl     开发集（18 条）
│   │   ├── holdout_set.jsonl 保留集（14 条）
│   │   └── all_results_current.json  当前评测输出
│   └── tests/                pytest 测试套件（11 个用例）
├── frontend/
│   └── src/                  React + TypeScript 前端
├── db/
│   ├── init_biz.sql          biz schema 初始化
│   ├── init_system.sql       system schema 初始化
│   ├── init_trace.sql        trace schema 初始化
│   └── seed_data.py          种子数据写入
├── metadata/
│   └── schema.yaml           业务 schema 数据字典（LLM 选表依据）
├── sandbox_image/            Docker 沙箱镜像
└── docker-compose.yml        三服务编排（db + backend + frontend）
```

---

## 快速启动

### 前提条件

- Docker Desktop（运行中）
- Python 3.11+

### 方式一：一键启动

适合首次启动。脚本会自动创建 `.env`、构建图表沙箱镜像、启动 `db / backend / frontend`，并写入电商种子数据。

```powershell
python start.py
```

- 前端：`http://127.0.0.1:4173`
- 后端 API 文档：`http://127.0.0.1:8000/docs`

### 方式二：标准 Docker Compose

如果不用启动脚本，可以按常见方式手动执行：

```powershell
Copy-Item .env.example .env
docker build -t text2sql_sandbox:latest .\sandbox_image
docker compose up --build -d
docker compose exec backend python /app/db/seed_data.py
```

停止服务：

```powershell
docker compose down
```

查看日志：

```powershell
docker compose logs -f
```

### 端口冲突时覆盖

```powershell
$env:DB_PORT='15432'
$env:BACKEND_PORT='18000'
$env:FRONTEND_PORT='14173'
python start.py
```

---

## 本地开发

### 后端

```powershell
cd .\backend
$env:PYTHONPATH=(Get-Location).Path
$env:DB_URL='postgresql+asyncpg://dbuser:dbpass@127.0.0.1:5432/text2sql'
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

### 前端

```powershell
cd .\frontend
npm install
$env:VITE_BACKEND_TARGET='http://127.0.0.1:8000'
npm run dev
```

---

## 环境变量（`.env`）

```env
# 数据库
DB_URL=postgresql+asyncpg://dbuser:dbpass@localhost:5432/text2sql

# LLM（支持 OpenAI 兼容接口）
OPENAI_BASE_URL=https://api.siliconflow.cn/v1
OPENAI_API_KEY=your_api_key
CHAT_MODEL=Qwen/Qwen2.5-7B-Instruct
LLM_BACKEND=openai_compatible

# 沙箱
SANDBOX_IMAGE=text2sql_sandbox:latest
```

---

## 运行测试

```powershell
cd .\backend
python -m pytest
```

当前结果：**11 passed**

| 测试文件 | 覆盖内容 |
|---------|---------|
| `test_graph.py` | LangGraph 图结构 + SQL 修复循环（含边界值） |
| `test_followup.py` | 追问解析 + followup SQL 模板 |
| `test_api.py` | API 接口 response shape + trace 字段 |
| `test_report.py` | 报告质量过滤 + LLM 回退逻辑 |
| `test_metadata_loader.py` | schema YAML 加载与 context 生成 |
| `test_validator.py` | SQL 注入防护 + Python 沙箱安全过滤 |

---

## 运行评测

```powershell
cd .\backend
python -m eval.run_eval \
  --datasets eval\dev_set.jsonl eval\holdout_set.jsonl \
  --output eval\all_results_current.json
```

评测维度：状态正确率 / 选表命中率 / SQL 结果一致性 / 图表类型准确率 / 越界拒绝准确率

---

## 评测结果

### 当前混合路线（生产路径）

环境：SiliconFlow + `Qwen/Qwen2.5-7B-Instruct`  
路线：确定性 SQL 模板（核心指标）+ LLM 辅助选表和报告生成

| 数据集 | 通过率 | 结果准确率 | 拒绝准确率 | 平均耗时 | 平均 Token |
|--------|--------|-----------|-----------|---------|-----------|
| dev（18 条） | **18/18 = 100%** | 1.0 | 1.0 | 6,400 ms | 630 |
| holdout（14 条） | **14/14 = 100%** | 1.0 | 1.0 | 5,254 ms | 565 |

### 纯 LLM Text-to-SQL 基线（对比）


路线：完全由 LLM 生成 SQL，无规则模板

| 数据集 | 通过率 | 结果准确率 | 拒绝准确率 | 平均耗时 | 平均 Token |
|--------|--------|-----------|-----------|---------|-----------|
| dev（18 条） | **6/18 = 33%** | 0.33 | 1.0 | 11,447 ms | 1,631 |
| holdout（14 条） | **6/14 = 43%** | 0.43 | 1.0 | 12,085 ms | 1,576 |

**结论**：越界拒绝在纯 LLM 模式下已经稳定，但核心指标的 SQL 生成对 7B 模型不够可靠。混合路线将通过率从 33%/43% 提升到 100%/100%，同时将平均耗时降低约 50%，token 消耗降低约 60%。

---

## Demo 启动路径

推荐启动的问题序列（已 smoke test 验证）：

1. `按渠道看 GMV 和客单价` → 柱状图，3 行数据
2. 追问：`只看付费广告渠道` → 继承上轮，过滤渠道
3. `最近 8 周退款率趋势如何` → 折线图，8 个时间点
4. `这个指标最近 30 天的情况` → 追问识别，时间窗继承
5. `ROAS 趋势如何` → 越界拒绝演示

---

## API 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/analyze` | 提交分析问题，返回报告 + SQL + 图表 + trace |
| GET | `/api/v1/sessions` | 获取会话列表 |
| GET | `/api/v1/sessions/{id}` | 获取会话详情（含消息列表） |
| GET | `/api/v1/sessions/{id}/trace/{trace_id}` | 获取执行轨迹详情 |
| GET | `/api/v1/schema` | 获取业务 schema 信息 |
| GET | `/api/v1/health` | 健康检查 |

请求示例：

```json
POST /api/v1/analyze
{
  "question": "最近 8 周退款率趋势如何",
  "session_id": "可选，传入则追加到已有会话"
}
```

响应包含：`status` / `report` / `sql` / `chart` / `chart_type` / `result_preview` / `trace.steps`

---

## 核心工程决策

### 为什么选混合路线

在评测阶段对两条路线做了实测：纯 7B LLM SQL 路线在核心指标（GMV 计算字段选择、时间桶逻辑）上存在明显不稳定性，通过率 33%/43%；混合路线通过率 100%/100%，且耗时和 token 消耗均更低。收束代价是业务覆盖范围更窄，但对固定电商分析场景是合理取舍。

### 为什么用 LangGraph

`StateGraph` 让 SQL 修复循环的路由逻辑（`execute_sql → fix_sql → execute_sql`，最多 3 次）可以用条件边显式表达，比手写状态机更清晰，图结构也可以直接作为架构说明用于文档。

### 为什么做 trace 持久化

"可审计"是本项目的核心卖点。每次查询的完整执行步骤、最终 SQL、原始结果、图表数据均写入 `trace.trace_records`，前端可逐步展开，便于调试和解释结论来源。

---

## 大概的边界

- 业务域固定为当前电商 schema，不支持自由扩展表结构
- 图表执行依赖宿主机 Docker socket，生产部署需注意安全隔离
- 当前 benchmark 覆盖的分析路径是固定的，新指标需同步扩展规则 SQL 和评测集
