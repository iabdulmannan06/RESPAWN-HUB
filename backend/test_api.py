from datetime import date, timedelta
from unittest.mock import patch

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from backend.main import (
    Settings,
    create_app,
    migrate_owner_arena_schema,
    migrate_user_avatar_schema,
    migrate_user_phone_schema,
    migrate_user_token_version_schema,
    normalize_database_url,
)


@pytest.fixture
def api():
    sent_codes: list[str] = []
    app = create_app(
        database_url="sqlite://",
        jwt_secret_key="test-signing-key-with-at-least-thirty-two-characters",
        email_sender=lambda _email, _name, code: sent_codes.append(code),
    )
    with TestClient(app) as client:
        yield client, sent_codes
    app.state.engine.dispose()


def register_user(client: TestClient, sent_codes: list[str], email: str, role: str = "player"):
    response = client.post(
        "/api/auth/register",
        json={
            "name": "Test Gamer",
            "email": email,
            "phone": "+923001234567",
            "password": "SecurePass123",
            "role": role,
            "area": "Gulberg" if role == "player" else None,
        },
    )
    assert response.status_code == 200
    challenge_id = response.json()["challenge_id"]
    response = client.post(
        "/api/auth/verify",
        json={"challenge_id": challenge_id, "code": sent_codes[-1]},
    )
    assert response.status_code == 200
    return response.json()


def create_owner_arena(client: TestClient, headers: dict, name: str = "Test Arena"):
    response = client.post(
        "/api/owner/arena",
        headers=headers,
        json={
            "name": name,
            "address": "123 Test Street",
            "lat": 31.521,
            "lng": 74.359,
        },
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize(
    "database_url",
    [
        "postgres://user:secret@db.example/respawn_hub",
        "postgresql://user:secret@db.example/respawn_hub",
    ],
)
def test_postgresql_urls_use_psycopg(database_url):
    normalized = normalize_database_url(database_url)
    assert normalized.startswith("postgresql+psycopg://")
    assert "user:secret@db.example/respawn_hub" in normalized
    app = create_app(
        database_url=database_url,
        jwt_secret_key="test-signing-key-with-at-least-thirty-two-characters",
    )
    assert app.state.engine.url.drivername == "postgresql+psycopg"
    app.state.engine.dispose()


def test_registration_verification_and_protected_profile(api):
    client, sent_codes = api
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}

    arenas = client.get("/api/arenas", params={"area": "Gulberg"})
    assert arenas.status_code == 200
    assert [arena["id"] for arena in arenas.json()] == ["a1", "a2", "a3"]

    result = register_user(client, sent_codes, "gamer@example.test")
    profile = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {result['access_token']}"},
    )
    assert profile.status_code == 200
    assert profile.json()["email"] == "gamer@example.test"
    assert profile.json()["role"] == "player"
    assert profile.json()["avatar_data"] is None
    assert profile.json()["created_at"]


@pytest.mark.parametrize("phone", ["03001234567", "+92-300-12", "++923001234567", "+1234567"])
def test_registration_rejects_invalid_phone_numbers(api, phone):
    client, _ = api
    response = client.post(
        "/api/auth/register",
        json={
            "name": "Test Gamer",
            "email": "invalid-phone@example.test",
            "phone": phone,
            "password": "SecurePass123",
            "role": "player",
            "area": "Gulberg",
        },
    )
    assert response.status_code == 422


def test_registration_requires_phone_number(api):
    client, _ = api
    response = client.post(
        "/api/auth/register",
        json={
            "name": "Test Gamer",
            "email": "missing-phone@example.test",
            "password": "SecurePass123",
            "role": "player",
            "area": "Gulberg",
        },
    )
    assert response.status_code == 422


def test_registration_sends_whatsapp_otp_with_waha_chat_id_and_api_key():
    settings = Settings(
        whatsapp_otp_enabled=True,
        waha_base_url="https://waha.example/",
        waha_api_key="test-waha-key",
        waha_session="test-session",
    )
    upstream = httpx.Response(
        200,
        request=httpx.Request("POST", "https://waha.example/api/sendText"),
    )
    sent_codes: list[str] = []
    with patch("backend.main.Settings", return_value=settings), patch(
        "backend.main.httpx.post", return_value=upstream
    ) as waha_request:
        app = create_app(
            database_url="sqlite://",
            jwt_secret_key="test-signing-key-with-at-least-thirty-two-characters",
            email_sender=lambda _email, _name, code: sent_codes.append(code),
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/auth/register",
                json={
                    "name": "Test Gamer",
                    "email": "waha@example.test",
                    "phone": "+92 300-123 4567",
                    "password": "SecurePass123",
                    "role": "player",
                    "area": "Gulberg",
                },
            )
        app.state.engine.dispose()

    assert response.status_code == 200
    assert response.json()["whatsapp_sent"] is True
    assert sent_codes
    assert waha_request.call_args.args[0] == "https://waha.example/api/sendText"
    assert waha_request.call_args.kwargs["headers"]["X-Api-Key"] == "test-waha-key"
    assert waha_request.call_args.kwargs["json"]["session"] == "test-session"
    assert waha_request.call_args.kwargs["json"]["chatId"] == "923001234567@c.us"
    assert sent_codes[-1] in waha_request.call_args.kwargs["json"]["text"]


def test_resending_signup_otp_sends_email_and_whatsapp_again():
    settings = Settings(
        whatsapp_otp_enabled=True,
        waha_base_url="http://waha.test",
        waha_api_key="test-waha-key",
    )
    upstream = httpx.Response(
        200,
        request=httpx.Request("POST", "http://waha.test/api/sendText"),
    )
    sent_codes: list[str] = []
    with patch("backend.main.Settings", return_value=settings), patch(
        "backend.main.httpx.post", return_value=upstream
    ) as waha_request:
        app = create_app(
            database_url="sqlite://",
            jwt_secret_key="test-signing-key-with-at-least-thirty-two-characters",
            email_sender=lambda _email, _name, code: sent_codes.append(code),
        )
        with TestClient(app) as client:
            registration = client.post(
                "/api/auth/register",
                json={
                    "name": "Test Gamer",
                    "email": "waha-resend@example.test",
                    "phone": "+923001234567",
                    "password": "SecurePass123",
                    "role": "player",
                    "area": "Gulberg",
                },
            )
            with app.state.engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE otp_challenges SET last_sent_at = '2000-01-01 00:00:00' "
                        "WHERE id = :challenge_id"
                    ),
                    {"challenge_id": registration.json()["challenge_id"]},
                )
            resent = client.post(
                "/api/auth/resend",
                json={"challenge_id": registration.json()["challenge_id"]},
            )
        app.state.engine.dispose()

    assert registration.status_code == 200
    assert resent.status_code == 200
    assert registration.json()["whatsapp_sent"] is True
    assert resent.json()["whatsapp_sent"] is True
    assert len(sent_codes) == 2
    assert waha_request.call_count == 2
    assert sent_codes[-1] in waha_request.call_args.kwargs["json"]["text"]


def test_waha_unavailable_does_not_break_email_signup(caplog):
    settings = Settings(
        whatsapp_otp_enabled=True,
        waha_base_url="http://waha.test",
        waha_api_key="test-waha-key",
    )
    sent_codes: list[str] = []
    with patch("backend.main.Settings", return_value=settings), patch(
        "backend.main.httpx.post", side_effect=httpx.ConnectError("offline")
    ):
        app = create_app(
            database_url="sqlite://",
            jwt_secret_key="test-signing-key-with-at-least-thirty-two-characters",
            email_sender=lambda _email, _name, code: sent_codes.append(code),
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/auth/register",
                json={
                    "name": "Test Gamer",
                    "email": "waha-offline@example.test",
                    "phone": "+923001234567",
                    "password": "SecurePass123",
                    "role": "player",
                    "area": "Gulberg",
                },
            )
        app.state.engine.dispose()

    assert response.status_code == 200
    assert response.json()["whatsapp_sent"] is False
    assert sent_codes
    assert "WAHA WhatsApp OTP request failed" in caplog.text


def test_player_can_update_profile_and_avatar(api):
    client, sent_codes = api
    result = register_user(client, sent_codes, "profile@example.test")
    headers = {"Authorization": f"Bearer {result['access_token']}"}
    avatar_data = (
        "data:image/png;base64,"
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j6y8AAAAASUVORK5CYII="
    )

    updated = client.patch(
        "/api/profile",
        headers=headers,
        json={
            "name": "Profile Gamer",
            "area": "DHA",
            "avatar_data": avatar_data,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Profile Gamer"
    assert updated.json()["area"] == "DHA"
    assert updated.json()["avatar_data"] == avatar_data
    assert updated.json()["email"] == "profile@example.test"

    invalid_avatar = client.patch(
        "/api/profile",
        headers=headers,
        json={
            "name": "Profile Gamer",
            "area": "DHA",
            "avatar_data": "data:image/jpeg;base64," + avatar_data.split(",", 1)[1],
        },
    )
    assert invalid_avatar.status_code == 422

    cleared = client.patch(
        "/api/profile",
        headers=headers,
        json={"name": "Profile Gamer", "area": "DHA", "avatar_data": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["avatar_data"] is None


def test_player_can_change_password_with_current_password(api):
    client, sent_codes = api
    result = register_user(client, sent_codes, "password-change@example.test")
    signing_key = "test-signing-key-with-at-least-thirty-two-characters"
    legacy_claims = jwt.decode(result["access_token"], signing_key, algorithms=["HS256"])
    legacy_claims.pop("ver")
    legacy_token = jwt.encode(legacy_claims, signing_key, algorithm="HS256")
    login_headers = {"Authorization": f"Bearer {legacy_token}"}
    wrong_current = client.patch(
        "/api/profile/password",
        headers=login_headers,
        json={"current_password": "WrongPass123", "new_password": "NewSecure123"},
    )
    assert wrong_current.status_code == 400

    changed = client.patch(
        "/api/profile/password",
        headers=login_headers,
        json={"current_password": "SecurePass123", "new_password": "NewSecure123"},
    )
    assert changed.status_code == 200
    assert changed.json() == {"status": "password_updated"}
    revoked_session = client.get("/api/auth/me", headers=login_headers)
    assert revoked_session.status_code == 401

    old_password = client.post(
        "/api/auth/login",
        json={
            "email": "password-change@example.test",
            "password": "SecurePass123",
            "role": "player",
        },
    )
    new_password = client.post(
        "/api/auth/login",
        json={
            "email": "password-change@example.test",
            "password": "NewSecure123",
            "role": "player",
        },
    )
    assert old_password.status_code == 401
    assert new_password.status_code == 200
    verified = client.post(
        "/api/auth/verify",
        json={
            "challenge_id": new_password.json()["challenge_id"],
            "code": sent_codes[-1],
        },
    )
    assert verified.status_code == 200
    refreshed_headers = {"Authorization": f"Bearer {verified.json()['access_token']}"}
    assert client.get("/api/auth/me", headers=refreshed_headers).status_code == 200


def test_owner_cannot_update_player_profile_or_password(api):
    client, sent_codes = api
    owner = register_user(client, sent_codes, "profile-owner@example.test", "admin")
    headers = {"Authorization": f"Bearer {owner['access_token']}"}

    profile = client.patch(
        "/api/profile",
        headers=headers,
        json={"name": "Owner Name", "area": "Gulberg", "avatar_data": None},
    )
    password = client.patch(
        "/api/profile/password",
        headers=headers,
        json={"current_password": "SecurePass123", "new_password": "NewSecure123"},
    )
    assert profile.status_code == 403
    assert password.status_code == 403


def test_booking_conflicts_and_owner_access(api):
    client, sent_codes = api
    first = register_user(client, sent_codes, "first@example.test")
    second = register_user(client, sent_codes, "second@example.test")
    owner = register_user(client, sent_codes, "owner@example.test", "admin")
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
    arena = create_owner_arena(client, owner_headers)
    console = client.post(
        "/api/owner/consoles",
        headers=owner_headers,
        json={"name": "Owner PS5", "type": "PlayStation 5"},
    )
    assert console.status_code == 200
    booking = {
        "console_id": console.json()["id"],
        "date": (date.today() + timedelta(days=1)).isoformat(),
        "hour": 22,
    }

    headers = {"Authorization": f"Bearer {first['access_token']}"}
    response = client.post("/api/bookings", json=booking, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "confirmed"

    second_headers = {"Authorization": f"Bearer {second['access_token']}"}
    conflict = client.post("/api/bookings", json=booking, headers=second_headers)
    assert conflict.status_code == 409

    forbidden = client.get("/api/owner/dashboard", headers=second_headers)
    assert forbidden.status_code == 403
    dashboard = client.get("/api/owner/dashboard", headers=owner_headers)
    assert dashboard.status_code == 200
    assert dashboard.json()["stats"]["players"] == 1
    assert [item["id"] for item in dashboard.json()["arenas"]] == [arena["id"]]
    assert len(dashboard.json()["bookings"]) == 1


def test_owner_onboarding_allows_only_one_arena(api):
    client, sent_codes = api
    owner = register_user(client, sent_codes, "single-arena@example.test", "admin")
    headers = {"Authorization": f"Bearer {owner['access_token']}"}

    before = client.get("/api/owner/dashboard", headers=headers)
    assert before.status_code == 200
    assert before.json()["needs_arena"] is True
    assert before.json()["arenas"] == []

    arena = create_owner_arena(client, headers)
    assert arena["owner_id"] == owner["user"]["id"]
    assert arena["area"] == "Gulberg"
    assert arena["lat"] == 31.521
    assert arena["lng"] == 74.359

    updated_arena = client.patch(
        "/api/owner/arena",
        headers=headers,
        json={
            "name": "Updated Arena",
            "address": "456 Updated Road",
            "lat": 31.47,
            "lng": 74.41,
        },
    )
    assert updated_arena.status_code == 200
    assert updated_arena.json()["name"] == "Updated Arena"
    assert updated_arena.json()["address"] == "456 Updated Road"
    assert updated_arena.json()["area"] == "DHA"
    assert updated_arena.json()["lat"] == 31.47
    assert updated_arena.json()["lng"] == 74.41
    owner_dashboard = client.get("/api/owner/dashboard", headers=headers)
    assert owner_dashboard.status_code == 200
    assert owner_dashboard.json()["arenas"] == [{
        "id": arena["id"],
        "name": "Updated Arena",
        "area": "DHA",
        "address": "456 Updated Road",
        "lat": 31.47,
        "lng": 74.41,
    }]

    second_arena = client.post(
        "/api/owner/arena",
        headers=headers,
        json={
            "name": "Second Arena",
            "address": "456 Test Road",
            "lat": 31.47,
            "lng": 74.41,
        },
    )
    assert second_arena.status_code == 409
    assert client.get("/api/owner/dashboard", headers=headers).json()["needs_arena"] is False
    invalid_location = client.post(
        "/api/owner/arena",
        headers=headers,
        json={
            "name": "Invalid Arena",
            "address": "789 Test Road",
            "lat": 91,
            "lng": 74.3,
        },
    )
    assert invalid_location.status_code == 422


def test_login_warns_and_locks_on_third_bad_password(api):
    client, sent_codes = api
    register_user(client, sent_codes, "lockout@example.test")
    payload = {
        "email": "lockout@example.test",
        "password": "WrongPassword123",
        "role": "player",
    }

    first = client.post("/api/auth/login", json=payload)
    second = client.post("/api/auth/login", json=payload)
    third = client.post("/api/auth/login", json=payload)
    fourth = client.post("/api/auth/login", json=payload)

    assert first.status_code == 401
    assert second.status_code == 401
    assert third.status_code == 429
    assert "Too many failed attempts" in third.json()["detail"]
    assert fourth.status_code == 429


@pytest.mark.parametrize(
    ("role", "email"),
    [("player", "remember-player@example.test"), ("admin", "remember-owner@example.test")],
)
def test_remember_me_trusts_browser_after_first_otp(api, role, email):
    client, sent_codes = api
    register_user(client, sent_codes, email, role)
    payload = {
        "email": email,
        "password": "SecurePass123",
        "role": role,
        "remember": True,
    }

    first_login = client.post("/api/auth/login", json=payload)
    assert first_login.status_code == 200
    assert first_login.json()["challenge_id"]
    first_code = sent_codes[-1]
    verified = client.post(
        "/api/auth/verify",
        json={"challenge_id": first_login.json()["challenge_id"], "code": first_code},
    )
    assert verified.status_code == 200
    cookie_header = verified.headers["set-cookie"].lower()
    assert "rh_trusted_device=" in cookie_header
    assert "httponly" in cookie_header
    assert "samesite=lax" in cookie_header
    assert "max-age=2592000" in cookie_header

    sent_count = len(sent_codes)
    remembered_login = client.post("/api/auth/login", json=payload)
    assert remembered_login.status_code == 200
    assert remembered_login.json()["user"]["role"] == role
    assert remembered_login.json()["remember"] is True
    assert "access_token" in remembered_login.json()
    assert "challenge_id" not in remembered_login.json()
    assert len(sent_codes) == sent_count

    unremembered_login = client.post("/api/auth/login", json={**payload, "remember": False})
    assert unremembered_login.status_code == 200
    assert "challenge_id" in unremembered_login.json()
    assert len(sent_codes) == sent_count + 1


def test_email_only_existing_user_can_login_and_trust_device(api):
    client, sent_codes = api
    email = "legacy-no-phone@example.test"
    register_user(client, sent_codes, email)
    with client.app.state.engine.begin() as connection:
        connection.execute(
            text("UPDATE users SET phone = NULL WHERE email = :email"),
            {"email": email},
        )

    login_payload = {
        "email": email,
        "password": "SecurePass123",
        "role": "player",
        "remember": True,
    }
    challenge = client.post("/api/auth/login", json=login_payload)
    assert challenge.status_code == 200
    assert challenge.json()["challenge_id"]
    assert sent_codes[-1]

    verified = client.post(
        "/api/auth/verify",
        json={"challenge_id": challenge.json()["challenge_id"], "code": sent_codes[-1]},
    )
    assert verified.status_code == 200
    assert "rh_trusted_device=" in verified.headers["set-cookie"]
    remembered = client.post("/api/auth/login", json=login_payload)
    assert remembered.status_code == 200
    assert remembered.json()["remember"] is True
    assert "challenge_id" not in remembered.json()


def test_password_change_revokes_trusted_device(api):
    client, sent_codes = api
    email = "remember-revoke@example.test"
    register_user(client, sent_codes, email)
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "SecurePass123", "role": "player", "remember": True},
    )
    verified = client.post(
        "/api/auth/verify",
        json={"challenge_id": login.json()["challenge_id"], "code": sent_codes[-1]},
    )
    headers = {"Authorization": f"Bearer {verified.json()['access_token']}"}

    changed = client.patch(
        "/api/profile/password",
        headers=headers,
        json={"current_password": "SecurePass123", "new_password": "NewSecure123"},
    )
    assert changed.status_code == 200
    assert "rh_trusted_device=" in changed.headers["set-cookie"]
    assert "max-age=0" in changed.headers["set-cookie"].lower()

    sent_count = len(sent_codes)
    relogin = client.post(
        "/api/auth/login",
        json={"email": email, "password": "NewSecure123", "role": "player", "remember": True},
    )
    assert relogin.status_code == 200
    assert "challenge_id" in relogin.json()
    assert len(sent_codes) == sent_count + 1


def test_owner_console_controls_and_cancelled_slot_can_be_rebooked(api):
    client, sent_codes = api
    owner = register_user(client, sent_codes, "manager@example.test", "admin")
    first_player = register_user(client, sent_codes, "first-player@example.test")
    second_player = register_user(client, sent_codes, "second-player@example.test")
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
    first_headers = {"Authorization": f"Bearer {first_player['access_token']}"}
    second_headers = {"Authorization": f"Bearer {second_player['access_token']}"}
    create_owner_arena(client, owner_headers)

    created = client.post(
        "/api/owner/consoles",
        headers=owner_headers,
        json={"name": "Test console", "type": "PC"},
    )
    assert created.status_code == 200
    console_id = created.json()["id"]
    maintenance = client.patch(
        f"/api/owner/consoles/{console_id}",
        headers=owner_headers,
        json={"status": "maintenance"},
    )
    assert maintenance.status_code == 200
    unavailable = client.post(
        "/api/bookings",
        headers=first_headers,
        json={
            "console_id": console_id,
            "date": (date.today() + timedelta(days=1)).isoformat(),
            "hour": 22,
        },
    )
    assert unavailable.status_code == 409

    active = client.patch(
        f"/api/owner/consoles/{console_id}",
        headers=owner_headers,
        json={"status": "active"},
    )
    assert active.status_code == 200
    booking = {
        "console_id": console_id,
        "date": (date.today() + timedelta(days=1)).isoformat(),
        "hour": 21,
    }
    created_booking = client.post("/api/bookings", headers=first_headers, json=booking)
    assert created_booking.status_code == 200
    cancelled = client.post(
        f"/api/owner/bookings/{created_booking.json()['id']}/cancel",
        headers=owner_headers,
    )
    assert cancelled.status_code == 200
    rebooked = client.post("/api/bookings", headers=second_headers, json=booking)
    assert rebooked.status_code == 200

    player_cancelled = client.delete(
        f"/api/bookings/{rebooked.json()['id']}",
        headers=second_headers,
    )
    assert player_cancelled.status_code == 200
    deleted = client.delete(f"/api/owner/consoles/{console_id}", headers=owner_headers)
    assert deleted.status_code == 200


def test_owner_dashboard_and_mutations_are_scoped_to_their_arena(api):
    client, sent_codes = api
    first_owner = register_user(client, sent_codes, "first-owner@example.test", "admin")
    second_owner = register_user(client, sent_codes, "second-owner@example.test", "admin")
    player = register_user(client, sent_codes, "venue-player@example.test")
    first_headers = {"Authorization": f"Bearer {first_owner['access_token']}"}
    second_headers = {"Authorization": f"Bearer {second_owner['access_token']}"}
    player_headers = {"Authorization": f"Bearer {player['access_token']}"}

    first_arena = create_owner_arena(client, first_headers, "First Venue")
    second_arena = create_owner_arena(client, second_headers, "Second Venue")
    first_console = client.post(
        "/api/owner/consoles",
        headers=first_headers,
        json={"name": "First PS5", "type": "PlayStation 5"},
    ).json()
    second_console = client.post(
        "/api/owner/consoles",
        headers=second_headers,
        json={"arena_id": first_arena["id"], "name": "Second PC", "type": "PC"},
    ).json()

    assert first_console["arena_id"] == first_arena["id"]
    assert second_console["arena_id"] == second_arena["id"]

    booking = client.post(
        "/api/bookings",
        headers=player_headers,
        json={
            "console_id": first_console["id"],
            "date": (date.today() + timedelta(days=1)).isoformat(),
            "hour": 21,
        },
    )
    assert booking.status_code == 200

    first_dashboard = client.get("/api/owner/dashboard", headers=first_headers).json()
    second_dashboard = client.get("/api/owner/dashboard", headers=second_headers).json()
    assert [item["id"] for item in first_dashboard["arenas"]] == [first_arena["id"]]
    assert [item["id"] for item in second_dashboard["arenas"]] == [second_arena["id"]]
    assert [item["id"] for item in first_dashboard["consoles"]] == [first_console["id"]]
    assert [item["id"] for item in second_dashboard["consoles"]] == [second_console["id"]]
    assert len(first_dashboard["bookings"]) == 1
    assert second_dashboard["bookings"] == []

    foreign_console_update = client.patch(
        f"/api/owner/consoles/{first_console['id']}",
        headers=second_headers,
        json={"status": "maintenance"},
    )
    second_arena_update = client.patch(
        "/api/owner/arena",
        headers=second_headers,
        json={
            "name": "Attempted edit",
            "address": "999 Other Street",
            "lat": 31.47,
            "lng": 74.41,
        },
    )
    assert second_arena_update.status_code == 200
    assert second_arena_update.json()["id"] == second_arena["id"]
    assert client.get("/api/owner/dashboard", headers=first_headers).json()["arenas"][0]["name"] == "First Venue"
    foreign_console_delete = client.delete(
        f"/api/owner/consoles/{first_console['id']}",
        headers=second_headers,
    )
    foreign_booking_cancel = client.post(
        f"/api/owner/bookings/{booking.json()['id']}/cancel",
        headers=second_headers,
    )
    assert foreign_console_update.status_code == 404
    assert foreign_console_delete.status_code == 404
    assert foreign_booking_cancel.status_code == 404


def test_owner_arena_migration_preserves_existing_arenas(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        connection.execute(
            text(
                "CREATE TABLE arenas ("
                "id VARCHAR(36) PRIMARY KEY, name VARCHAR(100) NOT NULL, "
                "area VARCHAR(40) NOT NULL, lat FLOAT NOT NULL, lng FLOAT NOT NULL, "
                "address VARCHAR(200) NOT NULL)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO arenas (id, name, area, lat, lng, address) "
                "VALUES ('legacy-arena', 'Legacy Arena', 'Gulberg', 31.52, 74.35, 'Existing address')"
            )
        )

    migrate_owner_arena_schema(engine)

    inspector = inspect(engine)
    assert "owner_id" in {column["name"] for column in inspector.get_columns("arenas")}
    assert any(
        foreign_key["constrained_columns"] == ["owner_id"]
        and foreign_key["referred_table"] == "users"
        for foreign_key in inspector.get_foreign_keys("arenas")
    )
    assert any(
        index["column_names"] == ["owner_id"] and index["unique"]
        for index in inspector.get_indexes("arenas")
    )
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM arenas")) == 1
        assert connection.scalar(text("SELECT name FROM arenas WHERE id = 'legacy-arena'")) == "Legacy Arena"
    engine.dispose()


def test_user_avatar_migration_preserves_existing_users(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy-users.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"))
        connection.execute(text("INSERT INTO users (id, name) VALUES (1, 'Existing Gamer')"))

    migrate_user_avatar_schema(engine)
    migrate_user_avatar_schema(engine)

    columns = {column["name"] for column in inspect(engine).get_columns("users")}
    assert "avatar_data" in columns
    with engine.connect() as connection:
        assert connection.execute(
            text("SELECT id, name, avatar_data FROM users WHERE id = 1")
        ).one() == (1, "Existing Gamer", None)
    engine.dispose()


def test_user_token_version_migration_preserves_existing_users(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy-token-users.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"))
        connection.execute(text("INSERT INTO users (id, name) VALUES (1, 'Existing Gamer')"))

    migrate_user_token_version_schema(engine)
    migrate_user_token_version_schema(engine)

    columns = {column["name"] for column in inspect(engine).get_columns("users")}
    assert "token_version" in columns
    with engine.connect() as connection:
        assert connection.execute(
            text("SELECT id, name, token_version FROM users WHERE id = 1")
        ).one() == (1, "Existing Gamer", 0)
    engine.dispose()


def test_user_phone_migration_preserves_existing_signup_data(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy-phone.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"))
        connection.execute(text("INSERT INTO users (id, name) VALUES (1, 'Existing Gamer')"))
        connection.execute(
            text("CREATE TABLE otp_challenges (id VARCHAR(36) PRIMARY KEY, email VARCHAR(254) NOT NULL)")
        )
        connection.execute(
            text("INSERT INTO otp_challenges (id, email) VALUES ('legacy-challenge', 'legacy@example.test')")
        )

    migrate_user_phone_schema(engine)
    migrate_user_phone_schema(engine)

    assert "phone" in {column["name"] for column in inspect(engine).get_columns("users")}
    assert "phone" in {
        column["name"] for column in inspect(engine).get_columns("otp_challenges")
    }
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT phone FROM users WHERE id = 1")) is None
        assert connection.scalar(
            text("SELECT phone FROM otp_challenges WHERE id = 'legacy-challenge'")
        ) is None
    engine.dispose()


def test_emailjs_server_side_block_returns_actionable_message():
    settings = Settings(
        emailjs_service_id="service_test",
        emailjs_template_id="template_test",
        emailjs_public_key="public_test",
        emailjs_private_key="private_test",
    )
    upstream = httpx.Response(
        403,
        text=(
            "API access from server-side environments is disabled. "
            "Enable it in your security settings."
        ),
        request=httpx.Request("POST", "https://api.emailjs.com/api/v1.0/email/send"),
    )
    with patch("backend.main.Settings", return_value=settings), patch(
        "backend.main.httpx.post", return_value=upstream
    ):
        app = create_app(
            database_url="sqlite://",
            jwt_secret_key="test-signing-key-with-at-least-thirty-two-characters",
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/auth/register",
                json={
                    "name": "Test Gamer",
                    "email": "emailjs@example.test",
                    "phone": "+923001234567",
                    "password": "SecurePass123",
                    "role": "player",
                    "area": "Gulberg",
                },
            )
        app.state.engine.dispose()

    assert response.status_code == 503
    assert "server-side sending is disabled" in response.json()["detail"]
    assert "enable API access" in response.json()["detail"]


def test_emailjs_private_key_is_sent_as_access_token():
    settings = Settings(
        emailjs_service_id="service_test",
        emailjs_template_id="template_test",
        emailjs_public_key="public_test",
        emailjs_private_key="private_test",
    )
    upstream = httpx.Response(
        200,
        text="OK",
        request=httpx.Request("POST", "https://api.emailjs.com/api/v1.0/email/send"),
    )
    with patch("backend.main.Settings", return_value=settings), patch(
        "backend.main.httpx.post", return_value=upstream
    ) as email_request:
        app = create_app(
            database_url="sqlite://",
            jwt_secret_key="test-signing-key-with-at-least-thirty-two-characters",
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/auth/register",
                json={
                    "name": "Test Gamer",
                    "email": "emailjs-success@example.test",
                    "phone": "+923001234567",
                    "password": "SecurePass123",
                    "role": "player",
                    "area": "Gulberg",
                },
            )
        app.state.engine.dispose()

    assert response.status_code == 200
    assert email_request.call_args.kwargs["json"]["accessToken"] == "private_test"
    assert email_request.call_args.kwargs["json"]["user_id"] == "public_test"


def test_server_side_email_requires_private_key():
    settings = Settings(
        emailjs_service_id="service_test",
        emailjs_template_id="template_test",
        emailjs_public_key="public_test",
        emailjs_private_key="",
    )
    with patch("backend.main.Settings", return_value=settings):
        app = create_app(
            database_url="sqlite://",
            jwt_secret_key="test-signing-key-with-at-least-thirty-two-characters",
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/auth/register",
                json={
                    "name": "Test Gamer",
                    "email": "missing-key@example.test",
                    "phone": "+923001234567",
                    "password": "SecurePass123",
                    "role": "player",
                    "area": "Gulberg",
                },
            )
        app.state.engine.dispose()

    assert response.status_code == 503
    assert "EMAILJS_PRIVATE_KEY" in response.json()["detail"]
