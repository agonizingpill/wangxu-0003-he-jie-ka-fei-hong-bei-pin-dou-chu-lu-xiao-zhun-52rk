# 褐界 · 咖啡烘焙拼豆出炉校准

木埠咖啡的六人烘焙和品控组用褐界把拼豆配方、烘焙探针、独立杯测和出杯单串联起来。烘焙师登记时把称量账与滚筒探针 CSV 绑到同一炉次。品控人员拿到盲码后提交杯测，门店只在出杯清单中领取已放行炉次。

过去三类问题拖到班末才发现：同样的拼豆在不同滚筒上套用了同一参考曲线，同一天的重复样本被混进训练与验证，出杯单漏掉了杯测签名。褐界以配方和设备划分历史参考，对日期分组留出，并把独立杯测设置为签发前置条件。

## 一次交班

1. 08:10，操作员从拼豆目录确认 `BROWN-42` 配方为 65% 云南普洱日晒和 35% 危地马拉安提瓜水洗，登记 `BR-1129-01` 和 3600 克生豆。
2. 烘焙师登记 `br-1129-01-drum-a.csv`，标明一爆在第 534 秒、203°C 下豆在第 632 秒。系统封存采集值，计算 15.51% 发展占比。
3. 操作员发起评分。任务进程读取滚筒 A 的 45 个已杯测参考，模型证据返回独立验证日、特征与置信度。
4. 操作员凭密封样袋加发盲杯码。杯测用该码，记录平衡度和感官描述。
5. 管理员核对模型、杯测与校准阈值，为旗舰店午后手冲签发出杯单。
6. 门店读取出杯清单。另一炉 `BR-1129-02` 的探针以 221.5°C 下豆，模型报烘深。品控记录分歧后把该炉留样，清单里只出现已放行炉次。

种子内含上述两炉探针、滚筒 A 的历史参考和第二个未标定的配方 `DOCK-17`。

## 启动

```bash
cp .env.example .env
docker compose up --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl http://localhost:18422/health
docker compose down
```

网关 API 位于 `http://localhost:18422`，直连 API 位于 `http://localhost:19422`，OpenAPI 位于 `/openapi.json`。PostgreSQL 在本机端口 `17922`。运行 `docker compose ps` 可查看网关、API、评分进程、PostgreSQL 和 Redis。

| 登录账号 | 演示密码 | 主要权限 |
|---|---|---|
| `admin` | `admin-wangxu-demo` | 维护配方和历史参考，接独立杯测，签放行或留样单 |
| `operator` | `operator-wangxu-demo` | 登记炉次、录入探针、请求评分、配发盲码及独立杯测 |
| `viewer` | `viewer-wangxu-demo` | 核验炉次、评分、已签回执和门店清单 |

`POST /auth/login` 接收 `username` 和 `password`，返回后续请求所需的 `Authorization: Bearer <access_token>`。由同一用户登记炉次、录入探针或签发盲码时，该用户不得判定该份盲样。盲杯接口用盲码查验，响应不提供炉次和模型输出。

| 请求 | 业务动作 |
|---|---|
| `GET/POST /blends` | 查看拼豆配方或登记新配方 |
| `GET/POST /roasts` | 按滚筒查看炉次或登记一炉 |
| `GET/POST /roasts/{code}/trace` | 保存后查验不可覆写的探针轨迹 |
| `POST /calibration/references`、`GET /calibration/coverage` | 导入独立杯测历史曲线或查验校准覆盖 |
| `POST /calibration/references/{code}/corrections`、`GET /calibration/references/{code}/corrections` | 更正记错的历史杯测（仅管理员，附原因）并查看版本流水 |
| `POST /roasts/{code}/grade`、`GET /jobs/{id}`、`GET /roasts/{code}/score` | 异步评分并查看校准证据 |
| `GET /roasts/{code}/score/history` | 查看被更正替换掉的历次评分依据 |
| `POST/GET /calibration/roasts/{code}/recalculation` | 失败后重试重算，或查询某炉重算状态与所用杯测版本 |
| `POST /roasts/{code}/panel-packet`、`GET /blind-panel/{code}`、`POST /blind-panel/{code}/result` | 用盲码派样、验样和回填感官结果 |
| `GET/POST /roasts/{code}/disposition`、`GET /service-loadout` | 签看处置单，读门店交接单 |

## 杯测更正与评分重算

历史杯测记错时，管理员对该参考提交更正并附原因。系统不覆写原始杯测，而是在 `cup_reference_revisions` 中追加一个新版本（版本号递增），训练集与覆盖统计只取最新版本。一次更正会立即失效**同拼方、同滚筒、烘焙日晚于该参考日且已发起评分**的炉次评分，并为每炉入队一条 `recalc_roast` 重算任务；其他炉次不受影响。

- 重算合格前，受影响炉次暂停签发处置单（含留样）、暂停派盲样，已签发的放行单暂时从门店交接单中隐藏；未受影响炉次照常作业。
- 用旧参考算出、在更正之后才完成的评分一律作废，不会覆盖失效状态。
- 已签处置单保留当时所依据的评分任务（`score_job_id`）与历史评分；重算合格后原单自动恢复领用，无需重签。
- 重算任务失败可通过 `POST /calibration/roasts/{code}/recalculation` 重试；评分证据中的 `cup_reference_versions` 记录每条参考实际使用的杯测版本，`GET /roasts/{code}/score/history` 可复核历次被替换的评分依据。
- 无实际变化（与当前杯测级别相同）的更正会被拒绝。

## 模型与放行口径

探针输入为从零起计的时间秒、豆温、排气温度和一爆时间。特征为下豆秒、下豆温、发展时间百分比、末段豆温升速（°C/min）和发展阶段的平均排气温。随机森林含 72 棵树，种子为 89，预测分类为欠熟、平衡与烘深。训练限同拼方同滚筒且早于当前上海当地烘焙日的参考，每个参与拟合的日期均包含三个杯测级别。至少需要三个完整日期及 18 条参考。三折 GroupKFold 按日期留组，记录每折平衡准确率及输入摘要 SHA-256。评分证据同时给出 `cup_reference_versions`，列明训练集中每条参考实际采用的杯测版本（未更正者为版本 0）。放行要求平均平衡准确率至少 0.70、平衡类置信度至少 0.65，且独立杯测判为平衡。无法满足放行条件时，可凭签署的杯测结果留样待查。合成参考用于复现流程，投产需要本地杯测档案和门店复审标准。

## 技术与目录

- Python 3.11、FastAPI 和 Uvicorn 提供 JSON API。PostgreSQL 保存实体和持久任务队列，Redis 支持进程心跳，Nginx 转发 HTTP。
- `backend/domain` 内持有领域入参、炉次、轨迹、参考、模型、盲样、签单和种子。 `backend/migrations` 负责表与键约束。`backend/core` 提供 JWT、审计、事务、错误和运行状态。`backend/scripts/seed_demo.py` 支持按自然键增补演示数据。
- 杯测枚举 `underdeveloped`、`balanced`、`overdeveloped` 与处置枚举 `release`、`hold` 分别出现在 `domain/contracts.py` 和对应 SQL 检查约束。
- 本地开发可先启动 `db`、`redis`，在 `backend` 的 Python 虚拟环境安装 `requirements.txt`，设置 `PROJECT_ID=wangxu-0003`、`DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 与 `SEED_DEMO`，分别运行 `uvicorn main:app` 和 `python -m core.queue_worker`。数据库和 Redis 可用容器内网络地址或配置为本地实例；Compose 写法见 `docker-compose.yml`。
- 环境变量清单见 `.env.example`。数据库密码和签名密钥在定制部署前改为专用随机值。

MIT 许可，详见 `LICENSE`。
