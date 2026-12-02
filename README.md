# 栖廊护理·病区餐车脚轮备件补给

从领用日报估算间歇需求，在整数包装和采购预算约束下生成补给单。

栖廊护理后勤机务组 · 8 人，维护公共餐车，负责脚轮替换和配件补给。系统只处理脚轮与仓库记录。每周由机务值班员根据逐日出库、货架实盘和到货确认单安排采购，供货商按脚轮料号整包发货。

- 若将未入账的日子当成零，当前领用率会被低估。
- 零领用和突然更换一对脚轮都常见，近几日简单平均跳动明显。
- 预算可能仅够部分包装，带刹脚轮短缺需要向采购员单独交接。

**上游** 读取有完整日历的领用计数和四个料号同一计划日的库存快照。

**下游** 将复核员签发的采购行发送给采购组，机务值班员跟踪未覆盖缺口。

## 业务接口

| 模块 | 接口 |
|---|---|
| 脚轮领用与库存 | `GET /api/datasets` 查询，`POST /api/datasets` 按内容哈希登记 CSV |
| 脚轮补给计算 | `POST /api/runs` 提交异步计算，`GET /api/runs/{id}` 读取状态、结果和指标 |
| 按料号采购建议 | `GET /api/domain/caster-purchase/{run_id}` 提供下游结构化数据，`GET /api/runs/{id}/csv` 导出明细 |
| 采购领料单 | `POST /api/runs/{id}/review` 复核签发，`GET /api/runs/{id}/handoff.csv` 导出已签发项目 |
| 日报错报核查 | `POST /api/audits/shifts` 开班抽件，`GET /api/audits/shifts/{id}` 读待查样本与漏报估计，`POST /api/audits/shifts/{id}/verdicts` 回填核查结论 |
| 审计 | `GET /api/audit` 读取导入、计算、签发、退回记录 |

## 模型与输入

**Croston–SBA 间歇需求预测与整包预算优化**

固定 α=0.20，分别对非零领用量 z 和非零领用间隔 q 作指数平滑。日需求为 (1−α/2)z/q。保护期为供货提前期加 7 天复核间隔，库存目标为日需求乘保护期加料号安全余量后向上取整。库存位置为实盘加期内确认在途减预留。整数动态规划在预算内最大化已满足缺口乘料号优先权，平局取支出更小的方案并以料号顺序稳定决策。滚动回测在最后三个非重叠窗口按当时可见记录与 28 天均值基线比较。预测只作采购期望，未包含缺货造成的领用截断。

| CSV 字段 | 含义 | 格式 |
|---|---|---|
| `sample_id` | 记录号 | text |
| `sku` | 脚轮料号 | QF-75B / QF-75R / QF-100B / QF-100R |
| `kind` | 记录用途 | 领用 / 盘点 |
| `day` | 日期（YYYY-MM-DD） | text |
| `used` | 当日领用（只） | 0–150 · 可空 |
| `on_hand` | 实盘（只） | 0–500 · 可空 |
| `on_order` | 保护期内确认在途（只） | 0–500 · 可空 |
| `reserved` | 预留（只） | 0–500 · 可空 |

运行参数 `budget` 默认 206，范围 0–5000。约束整数包装购置总价。

数据不足或输入口径不成立时，任务返回 `failed` 及诊断信息。演示使用固定种子；可用数据版本 SHA-256、运行参数与依赖版本复现。

## 日报错报核查

脚轮日报偶有抄错，集中换轮又会让领用量骤增。核查班次从领用日报中抽件，由机务组回填“正确/错报”，供风险模型训练与漏报估计。

```bash
# 开班：同一 dataset_id + shift_key 只会冻结一次样本，重跑返回原样本
curl -fsS -X POST http://127.0.0.1:19528/api/audits/shifts \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"dataset_id":"<uuid>","shift_key":"2026-12-02","max_samples":12}'

# 回填核查结论
curl -fsS -X POST http://127.0.0.1:19528/api/audits/shifts/<shift_id>/verdicts \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"sample_id":"QF-75B-D19","incorrect":true,"note":"实盘少 1 只"}'
```

规则：

- 每班最多查 12 条。随机层先对全体未查日报做简单随机抽样（约一半配额，且不少于 5 条），风险层再按模型分数从其余日报中补齐。
- 漏报估计只用**随机层**的核查结果外推未送查日报（Wilson 95% 区间）。风险层按分数挑，比例有偏，不参与估计。
- 随机层有效核查不足 5 条时，估计返回 `status: "insufficient"`，`estimated_missed` 为 `null`，不给出数字。
- 样本一经派出即冻结。`shift_key` 相同重跑返回同一批样本；不同班次只从“从未被挑中”的日报中抽。
- 迟到的核查记录不改动已派样本，留到下次开班训练时并入；响应中 `estimator.late_records` 给出并入条数。
- 日报身份按“料号 + 日期”认定，跨数据版本去重：次日导出重新编号的 `sample_id` 不会被当成新日报再抽一次。
- 已核实日报达到 8 条且两类样本各不少于 2 条时训练逻辑回归风险模型，否则暂用规则打分（`estimator.type` 为 `heuristic`）。
- 开班与回填仅复核员可用。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19528/healthz
```

API `http://127.0.0.1:19528`，OpenAPI 入口 `/docs`，数据库端口 `18028`（loopback）。
网关、FastAPI、计算 worker、PostgreSQL 16、Redis 均由 Compose 管理。SQLAlchemy 负责持久化，scikit-learn/NumPy 与 SciPy 用于计算。

默认演示账号的邮箱为 `analyst@demo.local`、`reviewer@demo.local` 和 `viewer@demo.local`，统一密码 `Yangfan-demo-2026`。

| 角色 | 权限 |
|---|---|
| 分析员 `analyst` | 导入 CSV、提交计算、读取结果与导出 |
| 复核员 `reviewer` | 检查业务结果、签发或退回复核 |
| 观察员 `viewer` | 读取数据、计算、交接与审计 |

```bash
curl -fsS http://127.0.0.1:19528/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}'
```

携带返回的 `token`，以 `Authorization: Bearer <token>` 访问业务接口。

## 演示班次

种子数据 `栖廊_餐车脚轮领用实盘_2026-11-29.csv` 的文件可从数据版本接口导出。

1. 07:45 值班员导出栖廊_餐车脚轮领用实盘_2026-11-29.csv。
2. 08:00 核查四个料号各有 63 天连续领用和 11 月 29 日实盘。
3. 08:10 提交 206 元计划，按真实包装换算数量。
4. 08:15 核对 QF-100B 和 QF-75B 各采购一包，QF-75R 货架余量充足。
5. 08:25 复核员签发采购行。
6. 08:30 采购组从采购领料单发送订货，值班员另登记未满足缺口。

## 维护

- 在容器内重播 seed，执行 `docker compose exec -T backend python -m scripts.seed_demo`。同内容只登记一次。
- 本地跑核查相关测试：进入 `backend/`，`python -m pytest tests -q`（使用临时 SQLite，不依赖 Compose）。
- 本地开发可安装 `backend/requirements.txt`，进入 `backend/` 后为 API 与 worker 设置相同的数据库和 Redis 连接，再分别运行 `uvicorn src.main:app` 和 `python -m src.worker`。
- `backend/src/business` 存放数据生成、核心算法和业务交接（含 `report_features.py` 日报特征与 `audit_sampling.py` 抽样/漏报估计），`models/routes/services` 管理存储、认证、任务、复核与核查，`scripts/seed_demo.py` 与 `migrations` 负责初始化。
- `BACKEND_PORT`、`DB_PORT` 控制本机端口，`SEED_DEMO` 控制启动演示数据，`DB_PASSWORD` 和 `JWT_SECRET` 配置连接与签名。部署时使用独立签名密钥及数据库密码，并关闭演示数据。
- `Role`、`Stage`、`Decision` 位于 `src/constants/workflow.py`，用于 JWT、运行响应和复核接口。
- 停止本项目用 `docker compose down`，保留数据库与计算产物命名卷。

本项目采用 MIT 许可，详见 LICENSE。
