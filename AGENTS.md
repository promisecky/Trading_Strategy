# ETF 买卖分析系统 — 开发规范与量化推演流程

> 本文件是本项目（QoderCN / opencode 等任何 Agent）的行为准则：代码开发规范 + 金融量化算法推演方法论。
> 所有新增/修改代码必须符合本规范；与本规范冲突的旧代码，修改时一并修正。

## 0. 快速上手（Agent 必读）

命令在对应子目录执行（`backend/`、`frontend/`）。

```bash
./start.sh                  # 一键启动前后端；交互终端下自动 nohup 后台化（日志 nohup.out）
./start.sh --foreground     # 前台运行（退出时统一清理）
# 停止后台服务: pkill -f 'uvicorn main:app.*--port 8001'
./start-prod.sh [--daemon|--skip-build]   # 生产: 前端构建 dist 由后端单进程托管
# 手动: cd backend && python3 -m uvicorn main:app --port 8001   (API :8001)
#       cd frontend && npm run dev                              (UI :5174, /api 代理到 :8001)
```

检查框架（提交前必须全过，见第 5 节）：

```bash
cd backend && ruff check . && ruff format --check . && mypy .
cd backend && pytest -q                        # 全量测试
cd backend && pytest pentad/tests -q            # Pentad 子系统测试(157 项, 原样迁入)
cd backend && pytest tests/test_zz.py -q       # 单文件（pytest.ini 已设 pythonpath=.）
cd frontend && npm run lint                    # eslint，0 error（react-refresh warning 属容忍）
cd frontend && npm run build                   # = tsc && vite build（无独立 typecheck 脚本）
cd frontend && npx tsc --noEmit                # 仅类型检查
python3 scripts/backtest_portfolio.py          # 组合回测验证
```

- 数据库：`~/.etf-monitor/etf_monitor.db`（`ETF_MONITOR_HOME` 覆盖）；空库首次启动只回填情绪，ETF 日度需在「数据管理」页点「一键重建」。
- `./start.sh` 会先 `kill -9` 8001/5174 端口并删 `__pycache__`：不要并发跑多个实例。
- `nohup.out` 是运行日志（已 gitignore，可达数 MB）：排查用 `tail`，**不要整体读取**。
- 工具配置的**有意容忍项，勿"顺手修"**：
  - ruff：`target=py39, line-length=120`，故意 `ignore DTZ005/DTZ007`（中国市场 naive datetime 约定）与 `BLE001`（第三方库宽异常）。
  - mypy：对 `akshare/requests/apscheduler/fastapi/pydantic` 忽略缺失 stubs。
  - eslint：`react-hooks/set-state-in-effect`、`react-hooks/refs` 显式关闭（React 18 合法模式），勿重新开启。
  - tsc 开启 `noUnusedLocals/noUnusedParameters`：未用变量会让 `npm run build` 失败。
- `cli/resonance.py` / `cli/band.py` 已与 `base/` 重构脱节（import 仍是 `from config`/`from store...`；`band.py` 另有 py3.9 f-string 语法错误），当前不可用，勿据此判断数据问题。
- 方法论/数据文档：`docs/strategy_algorithms.md`、`docs/data_lineage.md`、`docs/algorithm_technical.md`、根目录《量化买卖规律发现方法论与可靠性评估.md》（`scripts/event_study.py` 的方法论依据）。

## 1. 核心铁律

1. **单文件 ≤ 300 行**：任何源码文件（`.py` / `.ts` / `.tsx`）严禁超过 300 行；接近 250 行时必须拆分。
   例外：`package.json`、`tsconfig.json`、`ruff.toml` 等纯配置文件。
   存量超标文件（`base/store/daily_repo.py`、`pages/Resonance.tsx`、`pages/DataManage.tsx`、`components/sentiment/SentimentLineChart.tsx`、`components/resonance/ResonanceHeatmap.tsx`）改动时顺手拆分，禁止继续往里堆逻辑。
2. **按领域组织目录**：代码按领域放对应目录，禁止在无关目录或根目录散落新文件；新增领域先建目录，禁止在已有大文件里堆功能。
3. **提交前必须通过代码检查框架**：后端 ruff + mypy，前端 tsc + eslint（见第 5 节）。

## 2. 目录结构（按页面领域聚合）

### 2.1 后端 `backend/`（页面领域目录 + 共用 base）

按前端页面划分领域目录，一个页面领域一个文件夹（含该页面的 `api` 与 `analysis`）；多个页面共用的功能全部下沉 `base/`。

```
backend/
├── base/            # 共用功能（多页面领域共用）
│   ├── config.py    # 系统级命名常量（阈值/窗口/调度/限流；ETFS 为运行时镜像, 真源在 etfs 表）
│   ├── fetch/       # HTTP 请求与原始数据解析（kline/realtime/shares/sentiment/calendar/adjust_factor/turnover_official/supply）
│   ├── store/       # 全部 SQLite 操作（参数化查询；database 连接建表迁移 + 各表 repo）
│   │                #   etf_repo.py: etfs 清单表 CRUD/覆盖统计/load_into_config 镜像刷新
│   ├── scheduler/   # 任务编排（tasks/daily_tasks/intraday_tasks/job_manager/job_registry/
│   │                #   scheduled_defs/rebuild/recalc/time_guard/state + 各回填 jobs + calendar_slots）
│   │                #   etf_backfill_job.py: 单标的五阶段回填; shares_fill.py: 份额逐日写入核心
│   ├── analysis/    # 共用纯函数计算
│   │   ├── sentiment/   # 市场情绪（共振页 + 情绪页共用）
│   │   ├── strategy/    # 各 ETF 专属买卖点（共振页 + 组合回测共用）
│   │   ├── shares_adjust.py  # 份额复权
│   │   └── etf_naming.py     # ETF 简称→指数名标签(动态添加时带出)
│   └── api/         # 共用接口（etf.py 列表/K线/刷新、etf_manage.py 清单增删、sentiment.py 情绪概览、static.py 静态托管）
├── resonance/       # 多指标共振页面领域
│   ├── analysis/    # core.py 共振计算、evidence*.py 日级证据、composite.py 综合概率、factors.py 份额因子、intraday.py 盘中信号
│   └── api.py       # /api/resonance 路由（overview/day/trades）
├── portfolio/       # 组合回测页面领域
│   ├── analysis/    # simulator.py 净值模拟（纯函数）
│   └── api.py       # /api/portfolio 路由（backtest，买卖点复用 base/analysis/strategy）
├── api/             # 其余页面接口（calendar/data/realtime/signals/stats，迁移完成前暂存）
└── tests/           # pytest 单测（策略/信号/组合/份额复权）

# 顶层: cli/（外部 Agent 读库出口，见第 0 节失效说明）、scripts/（直跑脚本）、docs/（算法/数据血缘文档）
# 独立策略模块(各自五件套 config/store/engine/fetch/api + 自有表, 互不复用, 禁止交叉引用):
#   value/ 价值回归个股 · bottom/ 寻底 · supply/ 解禁减持
#   pentad/ 全天候策略+数据字典完整子系统(https://gitee.com/hwang-chan/pentad 原样迁入, 策略代码不改):
#       自有 SQLite(~/.etf-monitor/pentad/dailyscope.db, PENTAD_HOME 可覆盖)/调度线程/种子快照(种子 38MB),
#       后端 pentad/integration.py 构建 pentad_app 并 app.mount("/api/pentad", pentad_app) → 外部路径 /api/pentad/api/...;
#       前端 src/pentad/ 经 @pentad 别名迁入, 挂在 /pentad/*(侧边栏个股策略 → Pentad·全天候策略),
#       frontend client.ts 的 API_BASE = `${__APP_BASE__}/api/pentad`; 原 pentad ruff/mypy 风格不纳入主仓门槛(排除了)
#   quad/ 四标的分型择时(510300/510500 估值回归 + 159949/588000 趋势确认, 独立页面 /quad,
#       侧边栏"个股策略"排在价值回归之上; v2 规则: 510500 加10日确认+浮盈保护(10%/12%),
#       159949 确认3日+ATR14追高闸+浮盈保护, 588000 按15%目标波动缩仓; RULES_VERSION=quad-v2;
#       数据源: 腾讯原始价+仿射后复权反推分红/折算 → 自建全收益,
#       乐咕月频 PB, 中证/东财/新浪交叉校验; 定时 16:20 增量 + 17-23 点巡检)
# 注意: K线对比页(EtfDetail/KlineCompare)无专属后端代码,
# 其数据源(/etf/list、/etf/{code}/history、/resonance/trades)均为跨页面共用, 已在 base/api/etf.py 与共振领域
```

规则：

- 新增页面领域：建 `<领域>/` 目录（`analysis/` + `api.py`），从 `api/` 迁入专属代码；共用代码留在/迁入 `base/`。
- 依赖方向：`base/fetch/ → 领域 analysis → base/store → 领域 api`，严禁反向引用；`base/scheduler/` 为编排层，允许依赖各领域 `analysis` 的计算函数（如共振信号回填任务调 `resonance.analysis.composite`）。
- ETF 清单为动态数据：`etfs` 表是真源，`config.ETFS` 只是运行时镜像（由 `etf_repo.load_into_config()` 原地刷新，禁止重新绑定）；镜像必须留在 `config.py`（`base/fetch` 不允许 import `base/store`）。新增依赖在册清单的逻辑时读 `ETFS` 即可，增删会自动生效。
- 策略按标的拆文件：`base/analysis/strategy/<后缀>.py`，统一经 `base/analysis/strategy/router.py` 分派。
- 新任务必须在 `base/scheduler/job_registry.py` 注册（标签/独占/默认参数）并在 `api/data.py` 校验参数；定时任务另在 `scheduled_defs.py` 登记。
- 时间范围参数统一 `start_date`/`end_date`（`YYYY-MM-DD`），`days` 仅作无日期时的回退；日期在 akshare 边界转 `YYYYMMDD`。
- `scripts/` 为直跑脚本：靠 `sys.path.insert` 注入 `backend/`，部分带 `# ruff: noqa` / `# mypy: ignore-errors`，不要纳入包内引用。

### 2.2 前端 `frontend/src/`（按功能域聚合）

| 目录 | 职责 |
|---|---|
| `pages/` | 路由页面组件（每页一文件，超 300 行拆子组件） |
| `components/common/` | 跨域通用（`Layout`、`navConfig`/`SectionLayout`/`SectionTabs` 策略与资料分组 Tab、`EtfSelector`、`chartZoom` 缩放工具） |
| `components/resonance/` | 共振页（`ResonanceChart/Heatmap/Lights/EvidencePanel/MethodNote`、`klineOption`/`macdOption`/`emaOverlay`） |
| `components/monitor/` | 大盘监控（`EtfSignalGrid`、`SignalCard`） |
| `components/kline/` | K线/对比图（`KlineChart`、`CompareKline`、`SignalHistoryChart`、`RangeStatsPanel` 及 option 构建、区间统计/标记工具） |
| `components/portfolio/` | 组合回测（`PortfolioChart`、`TradePopups`） |
| `components/sentiment/` | 市场情绪（`SentimentLineChart`） |
| `components/calendar/` | 交易日历（`MiniMonth`） |
| `components/data/` | 数据管理（`JobsPanel`、`SchedulerPanel`、`SourceCard`、`FlowSteps`、`RecalcCard`） |
| `components/etfmanage/` | ETF 管理（`AddEtfForm` 校验并添加、`EtfTable` 覆盖状态/按标的回填/两步确认硬删除） |
| `hooks/` | React Query 数据 hooks + 图表联动（`useChartSync`、`useAxisPointerBridge`）、`useLocalStorage`/`usePinnedEtfs` 等 |
| `utils/` | 通用工具（`calendar`、`idbCache` 前端历史缓存） |
| `api/` | `client.ts`（全部 HTTP 封装）+ `types.ts`（`types/*.ts` 按领域拆分后的聚合出口） |

- 页面私有子组件就近放 `components/<域>/` 或独立组件文件，禁止在页面文件内堆全部代码。
- 图表 option 构建（数据驱动、无副作用）拆为 `<域>/xxxOption.ts` 纯函数返回 `{ option, dates }`，组件用 `useMemo` 调用并缓存。
- 数据获取统一走 `api/client.ts` + React Query hooks，禁止组件内直接 `fetch()`；新类型就近放 `api/types/<域>.ts` 并从 `types.ts` 聚合出口导出。
- 子路径部署：构建时 `VITE_APP_BASE=/resonance npm run build`，代码中经 `__APP_BASE__` 读取。

## 3. 编码规范

### 3.1 Python

- type hints 全覆盖（含返回类型）；`snake_case` 函数/变量、`UPPER_SNAKE_CASE` 常量、类 `PascalCase`。
- 函数 ≤ 50 行；单函数只做一件事。
- 魔法数字必须提取为命名常量：策略参数放策略文件级常量（附注释依据），系统参数放 `config.py`。
- 网络请求必须设置 timeout；失败优雅降级（返回空/None，不抛异常）。
- 纯函数（analysis/）不得做 I/O；docstring 写明核心认知、历史教训、算法结构（策略文件必写）。

### 3.2 TypeScript

- `strict` 模式；函数组件 + hooks；禁止 `any`（唯一例外：ECharts option 对象）。
- 类型定义集中在 `api/types/`（经 `types.ts` 聚合），禁止组件内散落重复类型。
- 网络请求统一走 `client.ts`（带超时 + 错误解析），失败时页面优雅降级。
- **ECharts 性能**：数据驱动的 option 必须 `useMemo` 缓存；缩放/拖动类交互不得每帧重建 option（用 `dispatchAction` 同步外部变化，事件回调防抖）。
- **ECharts merge 语义**：条件性标记（`markPoint`/`markLine`/`markArea`）必须**始终定义为对象**、数据为空数组即清除——用 `undefined` 表示"清除"在 merge 模式下会导致旧数据残留（如切换 ETF 后旧买卖点残留）。

## 4. 目录与文件验收

- 新建文件前先确认所属领域目录；若目标文件已接近 300 行，必须新建文件。
- 删除/合并代码时同步清理死代码：无引用的文件、端点、类型、常量必须删除（如 V2/V3/V4/V5 遗留策略清理）。
- 文档与代码同步：本文件、策略文件 docstring、前端说明文案在行为变更时同步更新。

## 5. 代码检查框架（强制）

配置项的有意容忍见第 0 节，勿擅自放开。

### 5.1 后端（Python）

| 工具 | 配置 | 强制要求 |
|---|---|---|
| ruff | `backend/ruff.toml` | lint + format 零错误 |
| mypy | `backend/mypy.ini` | 类型检查零错误 |
| pytest | `backend/tests/`（`pytest.ini` 设 `pythonpath=.`） | 关键计算逻辑（策略/信号/组合）必须有测试 |

验收命令（提交前必须通过，在 `backend/` 下执行）：

```bash
ruff check . && ruff format --check . && mypy .
pytest -q
```

### 5.2 前端（TypeScript / React）

| 工具 | 配置 | 强制要求 |
|---|---|---|
| tsc | `frontend/tsconfig.json`（strict + noUnused*） | `npm run build` 内 `tsc` 零错误 |
| eslint | `frontend/eslint.config.js` | lint 零 **error**（warning 可接受） |

验收命令（提交前必须通过，在 `frontend/` 下执行）：

```bash
npm run lint
npm run build   # tsc && vite build
```

### 5.3 提交门槛

- 任何改动提交前必须通过上述对应检查；检查失败必须先修复再提交，禁止跳过（`--no-verify` 类绕过）。
- 涉及跨层/跨文件改动时，两端检查都要跑。

## 6. 数据与拉取规范（防远端封禁）

- **新鲜度判断**：拉取前先查库，已覆盖目标交易日则跳过远端（参考 `job_backfill_etf_daily` 的 skip 与"已是最新"提示）。
- **内存 TTL 缓存**：`KLINE_CACHE_TTL_SEC` 内重复调用不触网；失败也冷却（`KLINE_FAIL_COOLDOWN_SEC`），防止失败重试风暴。
- **批量限速**：相邻请求加间隔（`FETCH_SLEEP_SEC`），连续失败暂停（`SHARES_FAIL_PAUSE_SEC`），空结果重试（`SHARES_RETRY`）。
- **upsert 不得用 NULL 覆盖已有值**：新数据缺字段时用 `COALESCE(excluded.x, 原值)`（参考 `daily_repo.upsert_daily`，曾因回填日度清空全部份额）。
- **按标的补齐粒度**：份额等回填只写缺失的 ETF，不影响其他标的（`_missing_share_etfs`）。
- **边拉边写**：逐日任务每拉到一天立即入库（`on_row` 回调），中断不丢已拉数据；重跑自动跳过已完成日期。
- **渐进式分批回填**：带 `start_date` 的日度/份额回填按 `chunk_days`（默认 10）个交易日一批处理并上报进度；区间完整覆盖才跳过（`_range_covered`，后向扩展免强制重拉），逐日跳过已入库日期，重跑只补缺失段（`_seed_one_etf`）。
- **交易日历即填充槽（数据槽位台账）**：交易日历定义"哪天应该有数据"——`trade_calendar` 带四源覆盖属性（`etf_daily_ok`/`shares_ok`/`turnover_ok`/`margin_ok`），由 `refresh_calendar_slots` 刷新（三个回填任务结束时自动刷新）；数据起始日期设置（`settings.data_slot_start`）控制系统应有数据的"总量"（槽位 = 起始日至今的交易日），缺口 = 槽位−实际，由 `_missing_etf_ranges`/`backfill_missing_*` 定位补全；交易日历页按覆盖着色（绿=四源全/黄=部分/红=槽位无数据），数据管理页可调起始日期并一键刷新台账。
- **K线历史拉取**：腾讯接口单次 limit 上限约 640 根，更早历史必须用日期区间（`KLINE_URL_RANGE` + `fetch_kline(start_date=…, end_date=…)`）；前端 `KLINE_DAYS` 与 `/etf/{code}/history` 上限需同步放大才能看到更长历史。
- **非交易日不拉取**：回溯跳过周末，目标日期用 `get_last_trading_day`。
- 手动刷新接口限速（`REFRESH_MIN_INTERVAL_SEC`）。

## 7. 量化策略开发规范

- 每只 ETF 独立策略文件：`base/analysis/strategy/<后缀>.py`，含 `<CODE>_CODE` 常量；在 `base/analysis/strategy/router.py` 的 `compute_trades` 中按代码分派接入（K线类策略需注入 `_tp`/`_mp` 分位数据），页面「共振买卖点」与「组合回测」共用该入口。
- 所有阈值/窗口/冷却期为文件级 UPPER_SNAKE_CASE 常量，附注释说明依据。
- 策略输出结构固定：`{code, trades, metrics, holding}`；`trades` 每项含 `date/action/price/reason`，reason 写明触发路径。
- 文件 docstring 必须写明：核心认知（资产特征）、历史教训（买太早/卖太早/假反弹的实际案例）、算法结构。
- 回测用真实库数据跑全历史（`scripts/backtest_portfolio.py` 或内联脚本），核对每轮买卖点与收益，并检查"买入后 10 日最大回撤"。

### 三槽位策略架构（正式版 / Beta / 波段）

`base/analysis/strategy/router.py` 内三个注册表，`list_strategy_versions()` 汇总给前端控制按钮；`compute_trades(..., version=...)` 取 `"stable"|"beta"|"band"`，未注册即回退正式版：

- **STABLE_STRATEGIES（正式版）**：所有 ETF 的生产算法，给人用；未注册的走 `_run_default` 通用多指标共振。
- **BETA_STRATEGIES（Beta）**：**代码层面手动注册才有**；未注册的 ETF 无 Beta，前端 Beta 按钮自动禁用（`/api/resonance/trades/versions` 驱动）。
- **BAND_STRATEGIES（波段）**：独立于牛熊持有的波段策略槽位，同样手动注册（当前仅 512100）。

**工作流（算法优化内建验收基准）**：

1. 决定调试某 ETF → 写 beta 策略（改现文件，或新建 `<后缀>_beta.py`）→ 在 `BETA_STRATEGIES` 注册一行。
2. 页面切到该 ETF → Beta 按钮自动亮起 → 所有人可对比两版买卖点。
3. **自动比对（每次改 Beta 必跑）**：`python3 scripts/compare_strategy_versions.py <code> [--base YYYY-MM-DD]`——逐笔比对基准日（默认 2024-10-08，正式版 TRADE_START）后的买卖点，确认 Beta 未漏正式版买点且全历史累计收益 ≥ 正式版；退出码 0=通过、1=漏笔、2=Beta 跑输。
4. **验收门槛**：beta 回测必须**优于正式版**才值得发布——连自己都判断不出优于正式版，就没有发布价值。
5. 升级：beta 优于 stable → 把 beta 实现移入 STABLE 槽位、删 BETA 注册（旧正式版可存档 `<后缀>_stable.py` 或丢弃）。
6. 放弃：beta 无优势 → 直接删除注册，不留垃圾。

**当前槽位状态**（以 `router.py` 注册表与各策略文件 docstring 为唯一事实来源，收益数字均摘自代码注释）：

- 沪深300 `510300`：stable=`hs300.py` 牛熊分治（2019 起；恐慌底/强承接底/绝望底 + 牛市四路径 + 顶部确认卖，全历史约 +440%）；beta=`hs300_beta.py`（同规则数据延至 2014，验证槽位不升级）。
- 中证1000 `512100`：stable=`zz.py` 右侧量价记忆（`zz_params.TRADE_START=2019-01-01`，2026-08-16 由 beta 升级）；beta=`zz_beta.py`（延至 2006 验证）；band=`band.py` 波段 v3（2014 起，注册在 `BAND_STRATEGIES`）。
- 科创综指 `589680`：stable=`kc.py`；beta=`kc_beta.py`（高位散户顶/加速赶顶/洗盘回买）。
- 科创50 `588000`：stable=`kc50.py` 独立买卖点（不复用科创综指；2020-12 起 +628.2%，2026-10-18 由 beta 升级，旧版复用综指日期 +117.7% 已删）；无 beta。
- 科创芯片 `588200`：stable=`chip.py` 复用 588000 买卖点日期（2022-12 起 +726.2% vs 买入持有 +177.3%，588200↔588000 日收益 beta 1.18/相关 0.957）；自身不产信号，需调用方注入 `kc50_rows`；无 beta。
- 其余仅 stable：`div`(515080)、`sh50`(510050)、`sc50`(159780)、`zz500_v2`(510500)、`a500`(159352，复用 510300 买卖点)。

### 分位传递和离线验算

- 路由只向实际产出信号的行情注入一次成交额和融资分位。515080 直接读取注入后的行情，159352 和 588200 分别使用 510300 和 588000 的带分位参考行情，按目标价格映射，缺价不补造交易。
- 离线研究使用 [冻结回放说明](docs/strategy_research.md) 和 `scripts/strategy_research/run.py`。其中双周期突破与波动率仓位仅作实验，不接入正式版或 Beta。录入新快照需同步记录行情来源、权益事件、覆盖缺口与 SHA-256。
- [ETF-D30-v1](docs/etf_d30.md) 是独立的组合研究版本，使用 `scripts/strategy_research/champion.py` 回放，`optimize.py` 执行截断筛选与复核。禁止把复核期表现反馈到同一版本的选择过程。主假设将份额和融资数据滞后一个交易日。
- [ETF 限持研究](docs/etf_focus.md) 使用 long-v4 双源快照。逐只、滚动与限持对照走 `scripts/strategy_research/focus.py`，固定三只复核走 `shortlist.py`。共用资金引擎位于 `portfolio/analysis/focus/`，按前收盘预留整手买单资金，不在同一开盘复用卖款。保持离线，未接入页面。
- [三只 ETF 十年分阶段研究](docs/etf_decade.md) 用 `scripts/strategy_research/decade.py` 和三只独立快照 `decade-v5.json.gz` 离线重放。窗口从 2016-12-15 开始，共同期从 2022-01-04 开始。保留份额缺失、上市前空仓、跨年持仓和申赎延迟检验，分开输出训练筛选、事后对照与逐年重选，不接入生产。
- [三只 ETF 持仓结构与成立日起算](docs/etf_structure.md) 在离线包运行 `scripts/strategy_research/lookthrough.py . replay.json`。输入为 `decade-v5.json.gz`、`facts-v6.json.gz` 和 `long-v4.json.gz`，合同生效日至上市前留现金，季报只可在公告次日起使用。半年持仓重合度与事后外推结果不用于交易。
- [三只 ETF 独立预热与连续账户](docs/etf_continuous.md) 使用 `scripts/strategy_research/continuous_account.py . replay.json`、`decade-v5.json.gz` 和 `long-v4.json.gz`。从最早可运行日持续记账。旧起点只用于归档复现，重启现金只作对照。分单、科创短周期和空仓补位均为离线实验。
- [份额时效、续单和闲钱融出研究](docs/etf_resilience.md) 运行 `scripts/strategy_research/resilience.py . replay.json`，使用 `decade-v5.json.gz` 和 `repo-v8.json.gz`。原信号日期、信息到齐日和成交日分离，回购本金、费用与已交收利息单独核对。仅限离线，不假设实际券商能在次日开盘前解冻。
- [境内场内基金跨资产研究](docs/etf_domestic.md) 在离线包运行 `scripts/strategy_research/domestic.py . replay.json`，使用 `decade-v5.json.gz`、`domestic-v9.json.gz`。只模拟上交所人民币基金，闲钱不计息，跨境基金单列。主对照与事后剔除黄金大单、波动缓冲实验分离，不接入正式版或 Beta。 `scripts/strategy_research/share_evidence.py observations` 离线查看有时间戳的上交所份额证据，显式采样才会先查库再拉取，禁止把首次观测倒填到经济日。
- [境内五基金最终候选](docs/etf_final.md) 在离线包用 `python -B -X utf8 scripts/strategy_research/final_portfolio.py . replay.json`。沿用第九轮两份快照，2024 年末截断筛选 72 组后锁定，再用完整连续账户检验。连续账本上浮限价默认仍为 5%，其他档只作压力测试。不得把后段诊断用于同轮重选，未接入正式版或 Beta。
- [Pentad 跟投与回测](docs/pentad_follow.md) 挂在 /pentad/follow。后端 pentad/follow/ 只读正式日表，官方毛回放、次日模拟和手工回单分开。前端 src/pentad/features/follow/ 本机保存账本。过期、缺原价、数据降级或未核对时禁止提供可执行计划。回归时单跑 pytest pentad/tests -q。
- [五基金策略 V10 工作台](docs/v10_workbench.md) 在个股策略中替换原寻底入口。现仅保留原跟投账本 `/v10/accounts/v10`，旧 `/bottom` 跳转，新归档地址 `/bottom/archive`。共用锁定研究引擎，在 `backend/portfolio/v10/` 校验并回放冻结输入与追加日记录，只对次日开盘前完整数据生成模拟委托和个人试算。历史账本初始 100 万元。跟投账户独立纯现金起算，保留策略日历。跟投页可见时按需补缺，配置和回单由浏览器本机保存，POST 重放不落库。模拟与确认回单两账分离，禁止以模拟替代缺失回单。无券商连接，不更改单只 ETF 正式版或 Beta。

- [双宽基与黄金 R22](docs/r22_workbench.md) 与五基金 V10 共用收盘增量。R22 使用 512100、588000、518880，追加仓分账，共享申报容量。510300 和 510500 只参与评分。原账户仅在 `/v10/accounts/r22` 核对和恢复。禁止跨策略回单导入。交易日按北京时间 08:50、16:50、19:50、21:50、23:50 和服务启动时补查，后台、手动共用写锁和冷却。新研究不直接接入。

- [R32-I 国债防守](docs/r32_workbench.md) 是 `/v10` 唯一可回测和新建跟投的策略。最后有效开盘后、判断追加前清理过期买入目标。旧账未带 `expiry_after` 时保持旧顺序，用户确认后仅改切换日之后的收盘排单。与 R22、V10 隔离账户，复用定时行情校验。国债实收卖款只用于后续排单，禁止同一开盘复用。历史账户默认回测分析，个人账户默认次日计划。委托按执行年、轮次按首次买入年筛选。成交账的券商现金和可卖份数只供页面核对，按六位代码汇总，不改批次委托，不持久化或上传。冻结回归见 `backend/tests/test_r32.py`。

- [Pentad P15 研究版](docs/pentad_p15.md) 用 `python -B scripts/pentad_p15/replay.py` 重放六时钟净额承接与原券保留。输入仅限冻结研究数据，禁止将模拟委托当作跟投回单。

### 波段遗漏审计

策略设计后必须审计每轮持仓期内的"可交易波段"（顶→底回撤 ≥8% 且底→反弹 ≥8%）：若存在遗漏波段，判断是"信号缺失"（如温和顶无 DISTRIBUTE）还是"持有哲学"（趋势持有故意不做波段）。信号缺失才考虑加规则，且必须用真实案例验证不甩飞牛市主升（2024-06-26 +26.1% 类长牛）。

## 8. 金融量化算法推演流程（核心方法论）

为某只 ETF 设计/重构买卖点策略时，严格按以下顺序：

1. **数据先行**：读取该 ETF 完整历史（注意份额回填范围），列出全部非 NEUTRAL 信号日（日期/收盘/涨跌/量比/pp/方向/份额），并查看关键底部/顶部区段的逐日数据。
2. **识别资产特征**：波动率、暴跌集群形态（几日内几个 ACCUMULATE）、DISTRIBUTE 集群长短、份额信号强度（弱 ±0.1 亿 还是强 ±10 亿+），与已上线策略的 ETF 对比差异。
3. **复盘历史教训**：从数据中找出"买太早 / 卖太早 / 假反弹 / 卖飞"的真实案例，**每条规则必须对应至少一个历史案例**；记录案例日期与价格作为验收基准。
4. **规则设计**：
   - 买入路径化：P1 单日极端恐慌（左侧）、P2 低位孤立吸筹（下跌末期）、P3 暴跌集群右侧（等反弹确认 + 破前低作废）等；集群中禁止左侧。
   - 卖出：趋势破位（MA 深度破位）/ 双确认（次数 + 份额流出）/ 顶部观察（延迟卖出 + 破位离场），按资产特征选型。
   - 全部参数命名化；份额数据缺失历史时，份额条件须可降级（`sd is None or sd > 0`）。
5. **回测验证**：跑全历史，逐轮核对与案例一致（买入日、卖出日、收益）；检查买入后 10 日回撤 ≈ 0；保留历史赢家轮次不被破坏。
6. **防过拟合纪律**：
   - 不引入无案例支撑的规则；不为单轮最优收益调参。
   - 统计规律用 `scripts/event_study.py` 做事件分布检验（池化全部事件 + 前向收益 + bootstrap + 参数平台），而非个案 fit。
   - 诚实汇报 trade-off（如横盘顶延迟卖出的 1% 代价 vs 真延迟顶的 4-7% 收益）。
   - "错过行情"是允许的，系统不追求抓住所有轮次。
7. **接入与同步**：`strategy/router.py` 分派接入 → 前端共振图自动生效；策略文件 docstring 与文档保持同步。

### 策略入口与跟投验收

参见 [策略使用与回归检查](docs/strategy_workspace.md)。默认首页为 /v10。Pentad 策略入口使用原版今日与记录，旧跟投账本保留独立路径。切换代码禁止沿用前一标的占位数据，缺失信号不能当作无需操作。跨页更新账本后须重新核对。Windows 下 Pentad SQL 基线比较统一使用 POSIX 相对路径。

## 9. 部署与生产同步（本地开发完毕 → 线上）

生产：`47.93.237.127`（阿里云，root 免密 SSH）。代码 `/root/Resonance`（origin/main）；前端产物 `/var/www/apps/resonance`；后端 systemd `resonance.service`（uvicorn :8001）；DB `/root/.etf-monitor/etf_monitor.db`；部署中心 `/ops/`（`/root/deploy-center`，登录口令不入库）；nginx 配置由独立仓库 `ng_conf` 维护。

**本地开发完毕后，增量同步三步：**

0. **先后端、后前端**：接口新增字段/端点时，必须先重启后端再构建/重启前端；反向顺序会让新前端读到旧接口响应（字段缺失）而白屏。前端已加 `ErrorBoundary` + 可选字段降级，但仍按此顺序执行。本地自检：`curl /api/quad/backtest` 确认新字段已返回，再刷新页面。

1. **上传代码**：`git push origin main`（本机 GitHub SSH 走本地代理 `127.0.0.1:7897`，需先启动代理，否则 `Proxy connection failed`）。
2. **/ops 执行重新部署**：登录 `http://47.93.237.127/ops/` 对 `resonance` 一键部署（内部 = `git pull origin main` → `cd frontend && VITE_APP_BASE=/resonance npm run build` → rsync `dist` → `systemctl restart resonance`）。前端**必须在服务器带 `VITE_APP_BASE=/resonance` 构建**，禁止直接 scp 本地 dist（base 路径不同）。
3. **数据增量同步至生产 DB**：只同步新增/缺失标的的 `etf_daily` 行（主键 `(date, code)`，用 `INSERT OR REPLACE`，不覆盖其他标的）：
   - 本地显式列名导出 → `scp` 至服务器；
   - 服务器 `systemctl stop resonance`（WAL 模式须先停写）→ 备份 DB → 导入 → `systemctl start resonance`；
   - 验证 DB 行数与 `/api/etf/<code>/history`。
   - 或让服务器自行增量回填：`POST /api/data/jobs`（`backfill_etf_daily` / `backfill_shares` / `refresh_calendar_slots`）。

铁律：DB 永不进 git（`.gitignore` 已排除 `*.db`）；覆盖整库前必须先备份 server DB。
