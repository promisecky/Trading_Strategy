"""次日计划不落库、不下单。只读单次一致性快照。"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Response

from pentad.core.config import DB_PATH

from .ledger import Row
from .market import OPEN
from .service import Request, query

router = APIRouter(prefix="/api/follow", tags=["follow"])
SHANGHAI = timezone(timedelta(hours=8))


@router.post("/replay")
def follow(payload: Request, response: Response) -> Row:
    response.headers["Cache-Control"] = "no-store"
    try:
        with closing(sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as c:
            c.row_factory = sqlite3.Row
            c.execute("BEGIN")
            result = query(c, payload, datetime.now(SHANGHAI))
            plan = result["plan"]
            expires = 0.0
            if plan["next_day"] and not plan["errors"]:
                cutoff = datetime.combine(datetime.fromisoformat(plan["next_day"]).date(), OPEN, tzinfo=SHANGHAI)
                expires = (cutoff - datetime.now(SHANGHAI)).total_seconds()
                if expires <= 0:
                    plan.update(orders=[], errors=["开盘窗口已过，请刷新"], reserve=0, remaining=result["real"]["cash"])
            plan["valid_seconds"] = max(0, int(expires))
            return result
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    except sqlite3.Error as err:
        raise HTTPException(status_code=503, detail="Pentad 数据尚未就绪，请检查数据字典和调度任务") from err
