"""Isolated real PostgreSQL disconnect and viewer-idle integration regression.

Run only against a freshly created local database named krikbuzz_recovery_test.
PG_TEST_URL=postgresql://postgres:postgres@127.0.0.1:5432/krikbuzz_recovery_test
"""
import asyncio
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
import websockets

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from storage import Connection, StorageUnavailable

URL = "http://127.0.0.1:18745"
WS = "ws://127.0.0.1:18745/ws?matchId=demo&since="


async def ball(ws):
    while True:
        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=12))
        if msg.get("type") == "ball":
            return msg


async def main():
    pg = os.environ["PG_TEST_URL"]
    info = conninfo_to_dict(pg)
    assert info.get("host") in ("localhost", "127.0.0.1", "::1")
    assert info.get("dbname") == "krikbuzz_recovery_test"
    label = "krikbuzz_test_" + uuid.uuid4().hex[:12]
    svc = make_conninfo(pg, application_name=label)
    # Test the write transaction: kill the backend after one insert; the entire
    # transaction must abort. No reconnect or write replay inside the transaction.
    tx_label = label + "_tx"
    conn = Connection(":memory:", make_conninfo(pg, application_name=tx_label))
    table = "recovery_" + uuid.uuid4().hex[:12]
    conn.execute(f"CREATE TABLE {table}(id INTEGER PRIMARY KEY)")
    with psycopg.connect(pg, autocommit=True) as control:
        try:
            try:
                with conn.transaction():
                    conn.execute(f"INSERT INTO {table} VALUES(?)", (1,))
                    control.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name=%s",
                        (tx_label,),
                    )
                    conn.execute(f"INSERT INTO {table} VALUES(?)", (2,))
                raise AssertionError("Interrupted transaction unexpectedly succeeded")
            except StorageUnavailable:
                pass
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
            with conn.transaction():
                conn.execute(f"INSERT INTO {table} VALUES(?)", (3,))
            assert conn.execute(f"SELECT id FROM {table}").fetchall() == [(3,)]
            print("PostgreSQL transaction aborted on connection loss; next transaction recovered.")
        finally:
            control.execute(f"DROP TABLE {table}")
            conn.close()

    env = {**os.environ, "DATABASE_URL": svc, "KRIKBUZZ_TEST_MODE": "0", "LLM_API_KEY": "",
           "BALL_INTERVAL": "0.2", "IDLE_GRACE_SECONDS": "0.4", "HTTP_OBSERVER_GRACE_SECONDS": "0.4", "SIMULATOR_DISABLED": "0",
           "ADMIN_PASSWORD": ""}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1",
         "--port", "18745", "--log-level", "warning"], cwd=ROOT, env=env,
    )
    try:
        async with httpx.AsyncClient(base_url=URL, timeout=12, trust_env=False) as c:
            for _ in range(100):
                try:
                    if (await c.get("/api/health")).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(.1)
            else:
                raise AssertionError("Postgres app failed startup")

            async def seq():
                r = await c.get("/api/storage/status")
                r.raise_for_status()
                return r.json()["lastSeq"]

            a = await seq()
            await asyncio.sleep(1)
            assert await seq() == a, "Simulator wrote deliveries without a viewer"
            async with websockets.connect(WS + str(a), proxy=None) as ws:
                first = await ball(ws)
                assert first["seq"] == a + 1
                # Cut exactly this isolated app's connections (not other sessions).
                with psycopg.connect(pg, autocommit=True) as control:
                    killed = control.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name=%s",
                        (label,),
                    ).fetchall()
                assert killed and all(row[0] for row in killed), killed
                # The next read/replay heals, or the socket closes cleanly and resumes.
                try:
                    next_ball = await ball(ws)
                    assert next_ball["seq"] == first["seq"] + 1
                except websockets.ConnectionClosed:
                    async with websockets.connect(WS + str(first["seq"]), proxy=None) as new_ws:
                        assert (await ball(new_ws))["seq"] == first["seq"] + 1
                for endpoint in ("/api/health", "/api/matches", "/api/matches/demo/leaderboard"):
                    response = await c.get(endpoint)
                    assert response.status_code == 200, (endpoint, response.status_code)
                print("Killed live PostgreSQL session: matches, leaderboard, health and delivery stream recovered.")
                # Query a legal event from the persistent PostgreSQL store; the
                # counterfactual must read but never change the archived score.
                recent = (await c.get("/api/matches/demo/balls", params={"since": max(0, a - 1)})).json()["balls"]
                legal = next((b for b in reversed(recent) if b["legal"]), None)
                if legal is None:
                    async with websockets.connect(WS + str(await seq()), proxy=None) as more:
                        for _ in range(30):
                            candidate = await ball(more)
                            if candidate["legal"]:
                                legal = candidate
                                break
                assert legal is not None
                scenario = await c.get("/api/matches/demo/what-if", params={"seq": legal["seq"], "outcome": "6"})
                assert scenario.status_code == 200, scenario.text
                assert scenario.json()["actual"]["score"] == legal["score"]
                assert scenario.json()["delta"]["runs"] == 6 - legal["runs"]
                print("PostgreSQL counterfactual returned exact historical score and delta.")
            await asyncio.sleep(1)
            before = await seq()
            await asyncio.sleep(1)
            assert await seq() == before
            async with websockets.connect(WS + str(before), proxy=None) as ws:
                assert (await ball(ws))["seq"] == before + 1
            print("No viewers: no delivery writes; reconnect resumed ordered sequence.")
            await asyncio.sleep(1)
            baseline = await seq()
            for _ in range(8):
                await c.get("/api/matches")
                await asyncio.sleep(.15)
            assert await seq() > baseline, "REST-only match readers must also see advancing deliveries"
            await asyncio.sleep(1)
            paused = await seq()
            await asyncio.sleep(1)
            assert await seq() == paused, "Storage monitor must not keep simulator awake"
            print("REST-only polling activated live balls; storage/health monitoring does not.")
    finally:
        proc.terminate()
        proc.wait(timeout=10)


if __name__ == "__main__":
    asyncio.run(main())
