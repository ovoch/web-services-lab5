import os
import uuid

import httpx
import pytest

E2E_BASE_URL = os.getenv("E2E_BASE_URL", "").rstrip("/")
E2E_EXPECTED_ENV = os.getenv("E2E_EXPECTED_ENV", "")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "AdminPassword123!")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not E2E_BASE_URL,
        reason="Set E2E_BASE_URL (e.g. http://127.0.0.1:8001) to run live E2E tests",
    ),
]


@pytest.mark.asyncio
async def test_e2e_health_and_public_access():
    async with httpx.AsyncClient(base_url=E2E_BASE_URL, timeout=10.0) as client:
        health = await client.get("/health")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert body["db"] == "connected"
        if E2E_EXPECTED_ENV:
            assert body["app_env"] == E2E_EXPECTED_ENV

        pub = await client.get("/api/test/all")
        assert pub.status_code == 200

        unauth = await client.get("/api/test/user")
        assert unauth.status_code == 401
        assert unauth.json()["code"] == "MISSING_TOKEN"


@pytest.mark.asyncio
async def test_e2e_full_auth_flow_and_variant15():
    suffix = uuid.uuid4().hex[:8]
    username = f"e2e_user_{suffix}"
    email = f"e2e_{suffix}@example.com"

    async with httpx.AsyncClient(base_url=E2E_BASE_URL, timeout=10.0) as client:
        # 1. Signup
        signup = await client.post(
            "/api/auth/signup",
            json={"username": username, "email": email, "password": "E2ePassword1!"},
        )
        assert signup.status_code == 201
        assert signup.json()["username"] == username
        assert signup.json()["roles"] == ["user"]

        # 2. Failed signin (also increments 4xx metrics)
        bad_login = await client.post(
            "/api/auth/signin",
            json={"username": username, "password": "WrongPassword!"},
        )
        assert bad_login.status_code == 401
        assert bad_login.json()["code"] == "INVALID_CREDENTIALS"

        # 3. Valid signin & RBAC checks
        login = await client.post(
            "/api/auth/signin",
            json={"username": username, "password": "E2ePassword1!"},
        )
        assert login.status_code == 200
        access_token = login.json()["access_token"]
        refresh_token = login.json()["refresh_token"]
        headers = {"Authorization": f"Bearer {access_token}"}

        user_area = await client.get("/api/test/user", headers=headers)
        assert user_area.status_code == 200
        assert username in user_area.json()["message"]

        admin_denied = await client.get("/api/test/admin", headers=headers)
        assert admin_denied.status_code == 403
        assert admin_denied.json()["code"] == "FORBIDDEN"

        # 4. Single-use refresh token rotation & replay protection
        refreshed = await client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
        assert refreshed.status_code == 200
        new_access = refreshed.json()["access_token"]
        new_refresh = refreshed.json()["refresh_token"]
        assert new_refresh != refresh_token

        replay = await client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
        assert replay.status_code == 401
        assert replay.json()["code"] == "REFRESH_TOKEN_INVALID"

        # 5. Variant 15: change password & forbid reusing last 3 passwords
        chg1 = await client.post(
            "/api/auth/change-password",
            json={"current_password": "E2ePassword1!", "new_password": "E2ePassword2!"},
            headers={"Authorization": f"Bearer {new_access}"},
        )
        assert chg1.status_code == 200

        # Refresh token must be revoked after password change
        revoked_after_pwd = await client.post("/api/auth/refresh", json={"refresh_token": new_refresh})
        assert revoked_after_pwd.status_code == 401

        login2 = await client.post(
            "/api/auth/signin",
            json={"username": username, "password": "E2ePassword2!"},
        )
        assert login2.status_code == 200
        access2 = login2.json()["access_token"]
        refresh2 = login2.json()["refresh_token"]

        reused = await client.post(
            "/api/auth/change-password",
            json={"current_password": "E2ePassword2!", "new_password": "E2ePassword1!"},
            headers={"Authorization": f"Bearer {access2}"},
        )
        assert reused.status_code == 400
        assert reused.json()["code"] == "PASSWORD_REUSED"

        # 6. Logout revokes refresh token
        logout = await client.post(
            "/api/auth/logout",
            headers={"Authorization": f"Bearer {access2}"},
        )
        assert logout.status_code == 200

        after_logout = await client.post("/api/auth/refresh", json={"refresh_token": refresh2})
        assert after_logout.status_code == 401


@pytest.mark.asyncio
async def test_e2e_seeded_admin_rbac_and_metrics():
    async with httpx.AsyncClient(base_url=E2E_BASE_URL, timeout=10.0) as client:
        # Proves FastAPI lifespan seeded admin user into real PostgreSQL
        admin_login = await client.post(
            "/api/auth/signin",
            json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
        )
        assert admin_login.status_code == 200
        admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

        admin_area = await client.get("/api/test/admin", headers=admin_headers)
        assert admin_area.status_code == 200
        assert "admin" in admin_area.json()["roles"]

        # Proves MetricsMiddleware collects real traffic & errors
        metrics = await client.get("/metrics")
        assert metrics.status_code == 200
        data = metrics.json()
        assert data["total_requests"] >= 3
        assert data["errors_4xx"] >= 1
        assert data["avg_latency_ms"] >= 0.0
        assert "200" in data["status_codes"]
        if E2E_EXPECTED_ENV:
            assert data["app_env"] == E2E_EXPECTED_ENV
