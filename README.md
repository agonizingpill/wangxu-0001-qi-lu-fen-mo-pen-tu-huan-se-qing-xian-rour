# 漆路 · 粉末喷涂换色清线

Vela 五金涂装组有两间喷房、六名操作员和一名班长。换色前，操作员记录旧粉隔离和清线试片，后台用实验室标样估计夹色风险。班长依据当前试片和独立首件读数确认新色，下一班从交接记录读取已放行的颜色。

车间目前用纸单记录上一色、用纸箱标签追溯回收粉，再由班长逐张对照试片。跨班最常见的问题是上一色过期、复洗后误拿旧试片及已清线但未验首件。工单系统提供目标颜色，漆路接管换色见证与放行，正式工单从交接接口读取签条和实测值。

## 本地启动

```sh
cp .env.example .env
docker compose config --quiet
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://127.0.0.1:18420/health
```

HTTP 网关监听 `127.0.0.1:18420`，FastAPI 直接监听 `127.0.0.1:19420`，PostgreSQL 监听 `127.0.0.1:17920`。两种 HTTP 访问方式共享 `/openapi.json`。Nginx 转发请求，FastAPI 管理业务事务，worker 从 PostgreSQL 领取作业，Redis 持有 worker 的实时心跳。

```sh
curl -fsS http://127.0.0.1:18420/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"operator","password":"operator-wangxu-demo"}'
```

后续业务请求携带登录返回的 `access_token`，格式为 `Authorization: Bearer <access_token>`。

| 演示账号 | 密码 | 权限 |
|---|---|---|
| `admin` | `admin-wangxu-demo` | 喷房和标样登记、排换色单、清线见证、独立签首件、读审计 |
| `operator` | `operator-wangxu-demo` | 排换色单、签回收粉隔离、录试片和查询作业 |
| `viewer` | `viewer-wangxu-demo` | 查询喷房、换色进度、隔离记录和首件交接 |

`SEED_DEMO` 控制启动时装载的本地演示数据。种子包括南侧 `LINE-V7`、北侧 `LINE-V8`、144 条可重放的模拟标样及三个账号。手动种子命令可重复运行。单独执行 Python 时，从 `backend/` 安装 `requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`PROJECT_ID` 和 `JWT_SECRET`，分别运行 `uvicorn main:app` 和 `python -m core.queue_worker`，用上面的 seed 命令完成数据库初始化。

## 车间交接

1. 08:30，操作员登记工单 `SHOP-0826`，在 `LINE-V7` 把石墨黑 `graphite` 换成象牙白 `ivory`。同一喷房只保留一张未放行的换色单。
2. 08:38，将 900 克旧粉入隔离桶 `QB-0826-1` 并封签。完成 40 秒清线后采集 `CT-0826-1`。
3. 08:42，试片录得 12 个异色点、色差 4.5 及残粉 100 毫克。worker 回写模型判定 `hold`，喷房仍保留石墨黑交接状态。
4. 08:50，创建新的隔离记录并清线 210 秒。复测 `CT-0826-2` 的残粉为 3 毫克、色差 0.08、异色点为零。模型判定 `inspect`，允许班长进入首件独立核验。
5. 09:00，班长在首件 `FA-0826-2` 上实测色差 1.4，记录该次阻断。值班人员再次清线并采集第三轮试片。
6. 09:12，班长核验独立的首件 `FA-0826-3`，实测色差 0.25、1 个异色点。签放行后才把喷房当前色改为象牙白。
7. 09:18，下一班读 `/changeovers/CO-0826/handoff`，根据已签记录建立象牙白到墨绿的下一张工单。

| 职责 | API | 业务约束 |
|---|---|---|
| 喷房与换色序列 | `GET/POST /lines`、`GET/POST /changeovers`、`GET /changeovers/{code}` | 出发颜色等于当前已放行颜色，单线单活动工单 |
| 隔离及试片 | `POST /changeovers/{code}/isolation`、`POST /changeovers/{code}/coupons`、`GET /changeovers/{code}/cleanout` | 每轮引用唯一已封隔离桶，只登记一张试片，留存各轮证据 |
| 标样与模型 | `GET /calibration/coverage`、`POST /calibration/references`、`GET /jobs/{job_id}` | 标样以唯一编号追加并登记炉号；无炉号标样可登记但不入训；词汇覆盖、样本量和标签双类是计算条件 |
| 炉号撤回与筛查留痕 | `POST /calibration/furnaces/withdraw`、`GET /calibration/furnaces`、`GET /changeovers/{code}/screening` | 撤回仅管理员；待签试片用过该炉即判失效并重算，已签交接留原判 |
| 首件与交接 | `POST /changeovers/{code}/first-article`、`GET /changeovers/{code}/handoff` | 首件须独立于试片人员、与当前轮和目标颜色一致；色差 ≤1.0 且异色点 ≤2；筛查阻塞或判失效时拒签 |

## 炉号与逐炉筛查

同炉标样可能一起偏色，因此模型结论必须对单个炉号的去留保持稳健：

1. **登记入训**：标样登记时带 `furnace_code`，炉号首次出现即建档。没有炉号的标样允许登记，但不进入任何训练语料。
2. **送检定样**：试片送检时把当时“已登记炉号且未撤回”的标样编号固化为 `screening_runs` 快照。筛查中断（如 worker 重启）后仍按这版快照恢复，事后新登记或撤回的标样不改变在途运行的用样。
3. **全样风险**：用快照语料训练逻辑回归，得到夹色概率与 `hold/inspect` 判定，留存样本数、阈值和语料 SHA-256。
4. **逐炉剔除重算**：对快照中的每个炉号做留一炉（leave-one-furnace-out）重算。剔除后翻判（`hold`↔`inspect`）记 `flips_decision`，样本数低于 24、标签只剩单类或丢失颜色词汇记 `insufficient_corpus`。
5. **暂停签放**：只要有一个炉号命中上述情形，运行标记为 `blocked`，结果列出炉号，不写正式判定，换色单停在 `held`，首件签放被拒。
6. **撤回失效**：管理员撤回炉号后，所有仍待签（`screening/release_ready/held`）且快照用过该炉的试片，当前判立即作废：旧运行置 `superseded`、删除正式判定、换色单回到 `screening`，并入队按“当前有效标样”重新固化的下一版运行。已 `released` 的交接保留原判，不追溯。
7. **并发口径**：撤回与首件签字同时提交时，由换色单与筛查运行的行锁串行，先办成的事务生效：签字先提交则撤回不再推翻；撤回先提交则旧判失效、签字被拒。已作废运行的作业即使晚回也只返回 `stale`，不会重新放行。

## 模型口径

每项作业读取送检时固化的标样快照，按标样编号排序，分别独热编码上色和目标色，标准化清线时长、试片异色点、色差、残粉质量，使用 L2 正则化逻辑回归计算夹色概率。概率达到 0.45 时进入复洗，其他结果进入人工首件核验。全样判定之后再对每个炉号做留一炉重算，剔除后翻判或凑不齐训练样本即暂停签放。作业保留概率、阈值、样本数和训练语料 SHA-256。训练至少需要 24 个标样、两个标签类别及对应的新旧颜色词汇。模拟标样使用随机种子 31109，模型参数固定，回放同一输入得到同一结论。144 个模拟标样按复现轮次归入 12 个炉号（每炉 12 片），用于演示同炉偏色与逐炉筛查。

## 结构及配置

| 路径 | 职责 |
|---|---|
| `backend/domain/` | 换色约束、隔离计量、校准样本、炉号撤回、逐炉筛查、模型、独立首件、HTTP 路由 |
| `backend/migrations/` | PostgreSQL 领域表、唯一索引、外键 |
| `backend/core/` | JWT、异常映射、请求 ID、审计、队列、心跳 |
| `backend/tests/` | 基于真实 PostgreSQL 的炉号筛查、撤回失效与并发签放测试（需 `TEST_DATABASE_URL`） |
| `backend/scripts/seed_demo.py` | 演示数据初始化、内容指纹 |
| `gateway/default.conf` | API 转发 |
| `docker-compose.yml` | 网关、API、worker、数据库、Redis |

`Color` 和 `Phase` 在 `domain/grade_policy.py` 定义，并在 PostgreSQL 迁移中用 CHECK 约束落地。角色权限由 `core/access.py` 以及各路由声明。端口、数据库密码、JWT 密钥、自动种子和各演示密码均可由 Compose 环境变量覆盖。运行技术包括 Python 3.11、FastAPI、scikit-learn、PostgreSQL、Redis 与 Nginx。

代码按 [MIT](LICENSE) 许可。清理本地容器可执行 `docker compose down`。
