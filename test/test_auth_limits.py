"""Isolated ASGI requests: attackers cannot lock an account globally by email."""
import os
import unittest
from uuid import uuid4
import httpx

os.environ.setdefault("KRIKBUZZ_TEST_MODE", "1")
os.environ.setdefault("DATABASE_PATH", ":memory:")


class LoginLimits(unittest.IsolatedAsyncioTestCase):
    async def test_login_failures_are_scoped_to_ip_and_email(self):
        import app

        email = f"authlimit-{uuid4().hex}@example.test"
        good = {"email": email, "password": "test-password-123"}
        bad = {"email": email, "password": "incorrect-password"}
        # Distinct ASGI client addresses; no spoofed forwarding headers or live DB.
        attack_transport = httpx.ASGITransport(app=app.app, client=("192.0.2.10", 1234))
        owner_transport = httpx.ASGITransport(app=app.app, client=("192.0.2.11", 1234))
        async with httpx.AsyncClient(transport=attack_transport, base_url="http://test") as attacker, httpx.AsyncClient(transport=owner_transport, base_url="http://test") as owner:
            signup = await owner.post("/api/auth/signup", json={**good, "name": "Auth Test"})
            self.assertEqual(signup.status_code, 201, signup.text)
            for _ in range(8):
                result = await attacker.post("/api/auth/login", json=bad)
                self.assertEqual(result.status_code, 401)
            self.assertEqual((await attacker.post("/api/auth/login", json=bad)).status_code, 429)
            # The attacker's own pair is throttled; another IP can still log in.
            own = await owner.post("/api/auth/login", json=good)
            self.assertEqual(own.status_code, 200, own.text)
            self.assertEqual(own.json()["user"]["email"], email)
            for _ in range(9):
                self.assertEqual((await owner.post("/api/auth/login", json=good)).status_code, 200)
