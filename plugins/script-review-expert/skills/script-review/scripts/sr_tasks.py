"""Local FIFO and paid request ledger. Never persist input text or credentials."""
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB = Path.home() / ".script-review" / "tasks.sqlite3"
BJ = timezone(timedelta(hours=8))


class Blocked(RuntimeError):
    pass


@contextmanager
def transaction():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS queue(
                id INTEGER PRIMARY KEY, fingerprint TEXT, pid INTEGER, created REAL, state TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS calls(
                id INTEGER PRIMARY KEY, fingerprint TEXT, rid TEXT, route TEXT, started REAL,
                state TEXT, expires REAL, first REAL, input INTEGER DEFAULT 0,
                cached INTEGER DEFAULT 0, output INTEGER DEFAULT 0)""")
            db.execute("CREATE INDEX IF NOT EXISTS recent_calls ON calls(fingerprint, expires)")
            yield db
    finally:
        db.close()


def recover(alive):
    with transaction() as db:
        owners = db.execute("SELECT id,pid FROM queue WHERE state IN ('waiting','running')").fetchall()
    for row in owners:
        if not alive(row["pid"]):
            with transaction() as db:
                db.execute("UPDATE queue SET state='interrupted' WHERE id=? AND state IN ('waiting','running')",
                           (row["id"],))


def enqueue(key):
    with transaction() as db:
        other = db.execute("SELECT id FROM queue WHERE fingerprint=? AND state IN ('waiting','running')",
                           (key,)).fetchone()
        if other:
            raise Blocked(f"这份材料已在本机任务 #{other[0]} 中，未重复送审。")
        return db.execute("INSERT INTO queue(fingerprint,pid,created,state) VALUES(?,?,?,'waiting')",
                          (key, os.getpid(), time.time())).lastrowid


def position(job):
    with transaction() as db:
        ahead = db.execute("SELECT count(*) FROM queue WHERE id<? AND state IN ('waiting','running')",
                           (job,)).fetchone()[0]
        if not ahead and not db.execute(
                "UPDATE queue SET state='running' WHERE id=? AND state IN ('waiting','running')",
                (job,)).rowcount:
            raise Blocked("任务已失效，本次未提交。")
        return ahead


def finish(job, state):
    with transaction() as db:
        db.execute("UPDATE queue SET state=? WHERE id=?", (state, job))


@contextmanager
def turn(key, alive, say):
    recover(alive)
    job = enqueue(key)
    state = "interrupted"
    try:
        previous = None
        while True:
            count = position(job)
            if not count:
                break
            if count != previous:
                say(f"[排队] 本机任务 #{job}，前面还有 {count} 份。请保持会话开启，无需重复提交。")
                previous = count
            time.sleep(3)
            recover(alive)
        say(f"[排队] 轮到本机任务 #{job}，正在检查材料。")
        yield job
        state = "done"
    finally:
        finish(job, state)


def _cooldown(db, route):
    rows = db.execute("SELECT state,started,expires FROM calls WHERE route=? ORDER BY id DESC LIMIT 2",
                      (route,)).fetchall()
    if len(rows) == 2 and all(r["state"] == "unknown" for r in rows):
        return max(0, rows[0]["expires"] - 300 - time.time())
    return 0


def cooldown(route):
    with transaction() as db:
        return _cooldown(db, route)


def reserve(key, rid, route, seconds):
    with transaction() as db:
        now = time.time()
        if db.execute("""SELECT 1 FROM calls WHERE fingerprint=? AND state IN ('pending','unknown')
                         AND expires>?""", (key, now)).fetchone():
            raise Blocked("同一请求尚未确认结果，可能已扣费，暂不重复提交。")
        delay = _cooldown(db, route)
        if delay:
            raise Blocked(f"连续两次响应异常，暂停新请求约 {int(delay)+1} 秒。请先核对用量。")
        return db.execute("""INSERT INTO calls(fingerprint,rid,route,started,state,expires)
                           VALUES(?,?,?,?,'pending',?)""", (key, rid, route, now, now+seconds)).lastrowid


def settle(job, state, usage, first):
    with transaction() as db:
        db.execute("""UPDATE calls SET state=?,expires=?,first=?,input=?,cached=?,output=?
                      WHERE id=? AND state='pending'""",
                   (state, time.time()+600, first, int(usage.get("prompt_tokens") or 0),
                    int(usage.get("cached_tokens") or 0), int(usage.get("completion_tokens") or 0), job))


def wait_limit(route, base):
    with transaction() as db:
        data = db.execute("""SELECT first FROM calls WHERE route=? AND started>? AND first IS NOT NULL
                             AND state='ok' ORDER BY id DESC LIMIT 5""", (route, time.time()-3600)).fetchall()
    return max(base, 900) if sum(r[0] >= 300 for r in data) >= 2 else base


def summary():
    today = datetime.now(BJ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    with transaction() as db:
        rows = db.execute("SELECT * FROM calls WHERE started>=? ORDER BY id", (today,)).fetchall()
        queue = db.execute("SELECT id,state FROM queue ORDER BY id DESC LIMIT 10").fetchall()
    return dict(input=sum(r["input"] for r in rows), cached=sum(r["cached"] for r in rows),
                output=sum(r["output"] for r in rows), calls=rows, queue=queue)
