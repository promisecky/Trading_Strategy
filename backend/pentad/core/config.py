"""系统级常量：路径、数据源 URL、超时与限速参数。"""

from __future__ import annotations

import os
from pathlib import Path

# 集成到 TradingSystem 后默认数据目录放在 ~/.etf-monitor/pentad(与主库同根目录, 仍在 git 之外)
_PROJECT_DATA = Path.home() / ".etf-monitor" / "pentad"
HOME = Path(os.environ.get("PENTAD_HOME") or os.environ.get("DAILYSCOPE_HOME") or _PROJECT_DATA)
DB_PATH = HOME / "dailyscope.db"
ENABLE_SCHEDULER = os.environ.get("PENTAD_ENABLE_SCHEDULER", "1").lower() not in {"0", "false", "no", "off"}

# 定时分类任务只从环境变量读取模型密钥；允许运维在进程外放置私有 env 文件（600 权限）。
_DEFAULT_AGENT_ENV_FILE = Path.home() / ".config" / "pentad" / "agent.env"
_AGENT_ENV_KEYS = frozenset(
    {"DEEPSEEK_API_KEY", "PENTAD_AGENT_API_KEY", "DEEPSEEK_MODEL", "DEEPSEEK_BASE_URL"}
)


def agent_env_file() -> Path:
    """返回 Agent 私有环境变量文件路径：PENTAD_AGENT_ENV_FILE 优先，否则 ~/.config/pentad/agent.env。"""
    raw = str(os.environ.get("PENTAD_AGENT_ENV_FILE") or "").strip()
    return Path(raw).expanduser() if raw else _DEFAULT_AGENT_ENV_FILE


def load_agent_env(path: Path | None = None) -> tuple[str, ...]:
    """把本机 Agent 私有 env 文件加载进进程环境，只补未设置的允许键。

    只接受 DEEPSEEK_* 与 PENTAD_AGENT_* 白名单键（忽略注释/空行/未知键与非法行），
    不覆盖已存在环境变量，不打印或返回密钥内容。文件不存在时返回空元组；返回值仅
    为本次实际写入的环境变量名，供启动与测试观察是否加载成功。
    """
    target = path or agent_env_file()
    if not target.is_file():
        return ()
    loaded: list[str] = []
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ()
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key not in _AGENT_ENV_KEYS or not value:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1].strip()
        if not value or key in os.environ:
            continue
        os.environ[key] = value
        loaded.append(key)
    return tuple(loaded)

HTTP_TIMEOUT = 15
AKSHARE_TIMEOUT = 30

KLINE_LIMIT = 60
# 腾讯两个等价入口(参数格式一致): web.ifzq 批量抓取数百请求后会 501(IP 限流),
# proxy.finance 仍可用, 故按顺序互为备份。
KLINE_URLS = (
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param={symbol},day,,,{limit},{fq}",
    "http://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{limit},{fq}",
)
KLINE_URLS_RANGE = (
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param={symbol},day,{start},{end},{limit},{fq}",
    "http://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{start},{end},{limit},{fq}",
)
SINA_KLINE_URL = "https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_/CN_MarketDataService.getKLineData?symbol={symbol}&scale=240&ma=no&datalen={limit}"

KLINE_CACHE_TTL_SEC = 60
KLINE_FAIL_COOLDOWN_SEC = 30
QUOTE_BATCH_SIZE = 100  # 腾讯实时行情实测可稳定返回 100+ 标的(500 亦可达), 留一半余量
QUOTE_BATCH_WORKERS = 4  # 盘中全市场预选需拉 1400+ 标的, 分批并发把串行 12s 压到 3s 内
QUOTE_CACHE_TTL_SEC = 5  # 短缓存: 合并并发请求，不跨 60 秒盘中快照批次复用
QUOTE_FAIL_COOLDOWN_SEC = 30  # 上游失败后的熔断窗口: 覆盖一轮前端轮询, 防止 SSL/限流时反复打满腾讯
SNAPSHOT_INTERVAL_SEC = 60  # 盘中快照统一 60 秒一轮：行情、宏观、排名与策略 preview 同批写入
FETCH_WORKERS = 6  # 并发抓取线程数; 请求实际发送受 kline.REQUEST_INTERVAL_SEC 全局节流

SHARES_RETRY = 2
SHARES_RETRY_BACKOFF_SEC = 5

BACKFILL_START_DATE = "2015-01-01"  # 份额回填起点(数据源 2015 起)
KLINE_START_DATE = "2004-01-01"  # 日K全历史起点(最早一批 ETF 2005 年上市, 腾讯有全历史)
DAILY_FINAL_TIME = (16, 15)  # 当日K线终值时刻: 腾讯收盘后约 16:14 才刷出最终价, 此前拉到的是盘中快照
# raw_close 覆盖达标前允许整段回退 qfq; 达标后置 False, 缺 raw 的窗口不再混用。
RAW_PRICE_FALLBACK = True

# 中证官方指数日线(含全历史与市盈率/成分数): 腾讯/新浪只能给最近 650~1023 根, 且不支持中证自编指数。
CSINDEX_PERF_URL = (
    "https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode={code}&startDate={start}&endDate={end}"
)
CSINDEX_START_DATE = "1990-01-01"  # 上证指数最早 1990-12-19 起, 其余指数各自基准日起
CSINDEX_REFERER = "https://www.csindex.com.cn/"
INDEX_FETCH_SLEEP_SEC = 0.5  # 指数数量少, 只做温和间隔
# 宽基/风格基准: 回测截面对比的锚, 不是 ETF 跟踪指数全集(track_index 仍为空, 映射待建)
INDEX_CODES = (
    "000001",  # 上证指数
    "000016",  # 上证50
    "000300",  # 沪深300
    "000688",  # 科创50
    "000852",  # 中证1000
    "000905",  # 中证500
    "000906",  # 中证800
    "000922",  # 中证红利
    "000932",  # 中证800消费
    "000985",  # 中证全指
    "932000",  # 中证2000
)
