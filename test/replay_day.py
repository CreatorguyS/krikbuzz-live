"""Exercise a 24-hour-sized replay backlog without waiting a day."""

import asyncio
import json
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import websockets

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import new_ball

N = 34560
PORT = 18743
URL = f"http://127.0.0.1:{PORT}"
WS = f"ws://127.0.0.1:{PORT}/ws?matchId=demo"


def seed(path):
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE balls(seq INTEGER PRIMARY KEY,innings INTEGER NOT NULL,over_num INTEGER NOT NULL,json TEXT NOT NULL)"
    )
    rng = random.Random(99)
    innings = 1
    prev = []
    runs = 0
    for seq in range(1, N + 1):
        b = new_ball(seq, innings, prev, rng)
        b["commentary"] = "Stored delivery"
        b["commentarySource"] = "template"
        b["timestamp"] = seq * 2.5
        db.execute("INSERT INTO balls VALUES(?,?,?,?)", (seq, innings, b["over"], json.dumps(b)))
        runs += b["runs"]
        prev.append(b)
        if b["inningsComplete"]:
            innings += 1
            prev = []
    db.commit()
    db.close()
    return runs


async def check(total):
    async with httpx.AsyncClient(base_url=URL, trust_env=False, timeout=20) as c:
        for _ in range(100):
            try:
                if (await c.get("/api/health")).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.1)
        start = time.perf_counter()
        async with websockets.connect(WS + "&since=0&sync=true&maxReplay=120", proxy=None) as s:
            a = await asyncio.wait_for(s.recv(), 2)
            b = await asyncio.wait_for(s.recv(), 2)
            snapshot = json.loads(a)
            boundary = json.loads(b)
            assert snapshot["type"] == "snapshot"
            assert snapshot["throughSeq"] == N and len(snapshot["recentBalls"]) == 60
            assert boundary["count"] == N and boundary["mode"] == "snapshot"
        elapsed = (time.perf_counter() - start) * 1000
        r = await c.get("/api/matches/demo/recap", params={"since": 0, "until": N})
        d = r.json()
        assert d["deliveries"] == N and d["runs"] == total
        print(
            f"24-hour backlog: {N:,} deliveries -> 2 WS frames, {len(a)+len(b):,} bytes, {elapsed:.1f} ms; recap count and runs exact."
        )
        # Raw contract still replays every requested ball in sequence, not a snapshot.
        async with websockets.connect(WS + f"&since={N-300}", proxy=None) as s:
            seq = [json.loads(await asyncio.wait_for(s.recv(), 2))["seq"] for _ in range(300)]
            assert seq == list(range(N - 299, N + 1))
        result = (await c.get("/api/matches/demo/balls", params={"since": N - 300})).json()
        assert [b["seq"] for b in result["balls"]] == list(range(N - 299, N + 1))
        print("Full contract: 300 exact deliveries across keyset page boundary, WS and HTTP.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        path = d + "/day.sqlite"
        runs = seed(path)
        p = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(PORT),
                "--log-level",
                "warning",
            ],
            cwd=ROOT,
            env={**os.environ, "KRIKBUZZ_TEST_MODE":"1","DATABASE_PATH": path, "SIMULATOR_DISABLED": "1", "LLM_API_KEY": ""},
        )
        try:
            asyncio.run(check(runs))
        finally:
            p.terminate()
            p.wait(timeout=10)
