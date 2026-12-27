"""Readiness and idle simulation regressions, using an isolated local DB."""
import asyncio
import os
import time
import unittest
from unittest.mock import patch
from storage import StorageUnavailable

os.environ.setdefault("KRIKBUZZ_TEST_MODE", "1")
os.environ.setdefault("DATABASE_PATH", ":memory:")


class ResilienceTests(unittest.IsolatedAsyncioTestCase):
    async def test_health_fails_when_storage_unavailable(self):
        import app
        with patch.object(app.db, "execute", side_effect=StorageUnavailable("offline")):
            response = await app.health()
            self.assertEqual(response.status_code, 503)
        self.assertEqual(await app.health(), {"status": "ok"})

    async def test_no_viewers_no_writes_then_resume_and_pause(self):
        import app
        with patch.object(app, "clients", set()), patch.object(app, "last_viewer_departure", None), patch.object(app, "last_match_read", None):
            with patch.object(app, "last_ball", return_value=None) as last:
                self.assertIsNone(await app.tick(only_when_viewed=True))
                last.assert_not_called()
            q = asyncio.Queue()
            app.clients.add(q)
            self.assertTrue(app.simulation_active())
            app.remove_client(q)
            self.assertTrue(app.simulation_active())
            with patch.object(app, "last_viewer_departure", time.monotonic() - app.IDLE_GRACE - 1):
                with patch.object(app, "last_ball", return_value=None) as last:
                    self.assertIsNone(await app.tick(only_when_viewed=True))
                    last.assert_not_called()



    async def test_rest_observation_starts_and_expires(self):
        import app
        with patch.object(app, "clients", set()), patch.object(app, "last_viewer_departure", None), patch.object(app, "last_match_read", None):
            self.assertFalse(app.simulation_active())
            app.note_match_observation()
            self.assertTrue(app.simulation_active())
            with patch.object(app, "last_match_read", time.monotonic() - app.HTTP_OBSERVER_GRACE - 1):
                self.assertFalse(app.simulation_active())
