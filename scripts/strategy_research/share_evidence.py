"""上交所份额证据。默认只离线核对。--capture 仅在库中未齐、没有完整观测时单次访问。"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from base64 import b64decode, b64encode
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from base.store.share_observation import needs_observation
from portfolio.analysis.focus.domestic.observations import CHINA, TRACKED, decode, endpoint, versions

TIMEOUT = 12  # 单次读取上限，失败后冷却，不在当次重试
COOLDOWN = 600  # 与现有上交所份额接口的长冷却一致


def read(folder: Path) -> list[dict]:
    rows = []
    for path in sorted(folder.glob("*.sse.gz")):
        data = json.loads(gzip.decompress(path.read_bytes()))
        rows.append(decode(data["meta"], b64decode(data["raw"], validate=True)))
    return rows


def preserve(folder: Path, meta: dict, raw: bytes) -> None:
    row = decode(meta, raw)
    encoded = json.dumps({"meta": meta, "raw": b64encode(raw).decode("ascii")}, sort_keys=True).encode()
    path = folder / (row["day"] + "-" + sha256(encoded).hexdigest() + ".sse.gz")
    if path.exists():
        if gzip.decompress(path.read_bytes()) != encoded:
            raise ValueError("已存档的观测记录损坏")
        return
    folder.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as file:
        file.write(gzip.compress(encoded, mtime=0))


def capture(folder: Path, database: Path, day: str) -> None:
    url = endpoint(day)
    now = datetime.now(CHINA)
    if day > now.date().isoformat() or not needs_observation(database, day, TRACKED):
        return
    if day in versions(read(folder), now.isoformat())["complete"]:
        return
    marker = folder / ".sse-last"
    folder.mkdir(parents=True, exist_ok=True)
    if marker.exists() and now.timestamp() - marker.stat().st_mtime < COOLDOWN:
        return
    marker.touch()
    request = Request(url, headers={"Referer": "https://www.sse.com.cn/", "User-Agent": "Mozilla/5.0"})
    try:
        with urlopen(request, timeout=TIMEOUT) as reply:
            raw = reply.read()
            seen = datetime.now(CHINA).isoformat()
            if reply.geturl() != url:
                raise ValueError("接口跳转")
    except OSError as error:
        print("上交所请求失败，未记录", type(error).__name__, file=sys.stderr)
        return
    preserve(folder, {"requested": day, "seen": seen, "source": url, "sha256": sha256(raw).hexdigest()}, raw)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--as-of", help="带时区的截止时刻，默认当前时刻")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--ingest", type=Path, help="导入存有 raw.json 和 observed.json 的观测目录")
    group.add_argument("--capture", help="手动采样单个经济日 YYYY-MM-DD")
    p.add_argument("--database", type=Path)
    a = p.parse_args()
    if a.ingest:
        preserve(a.folder, json.loads((a.ingest / "observed.json").read_bytes()), (a.ingest / "raw.json").read_bytes())
    if a.capture:
        if not a.database:
            p.error("请用 --database 指定本地只读预检库")
        capture(a.folder, a.database, a.capture)
    result = versions(read(a.folder), a.as_of or datetime.now(CHINA).isoformat())
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
