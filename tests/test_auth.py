import pytest
from starlette.testclient import TestClient

from src.config.settings import settings
from src.main import app
from src.modules.auth.security import decode_access_token
from tests.coopya_mock import register_mock_central_user


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_register_and_manual_create_endpoints_are_disabled(client):
    """Verifica que /register y POST /users (alta manual) estén deshabilitados."""
    res_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "test@coopya.com", "password": "password123", "nombre": "Test"},
    )
    assert res_reg.status_code in [404, 405]

    res_create = client.post(
        "/api/v1/auth/users",
        json={"email": "test@coopya.com", "password": "password123", "nombre": "Test"},
    )
    assert res_create.status_code in [404, 405]


def test_auth_login_and_me_flow(client):
    """Verifica login delegado contra CoopYa Central, cookies HttpOnly, Bearer Token y logout."""
    # 1. Login con contraseña errónea -> 401
    res_bad = client.post(
        "/api/v1/auth/login",
        json={"usuario": "admin_test", "password": "WrongPassword!"},
    )
    assert res_bad.status_code == 401

    # 2. Login con usuario inexistente en CoopYa -> 401
    res_fake = client.post(
        "/api/v1/auth/login",
        json={"usuario": "noexiste", "password": "admin"},
    )
    assert res_fake.status_code == 401

    # 3. Usuario válido en CoopYa pero sin permisos en Ticketera -> 403 bloqueado
    res_blocked = client.post(
        "/api/v1/auth/login",
        json={"usuario": "sinpermisos", "password": "CoopyaPass123!"},
    )
    assert res_blocked.status_code == 403

    # 4. Login exitoso de bootstrap admin -> 200 + cookies HttpOnly (JWT + central token)
    res_login = client.post(
        "/api/v1/auth/login",
        json={
            "usuario": "admin_test",
            "password": settings.MASTER_ADMIN_PASSWORD,
        },
    )
    assert res_login.status_code == 200, res_login.text
    token_resp = res_login.json()
    assert "access_token" in token_resp
    assert token_resp["token_type"] == "bearer"
    assert token_resp["user"]["coopya_username"] == "admin_test"
    assert token_resp["user"]["rol"] == "admin"
    assert "coopya_auth_token" in res_login.cookies
    assert "coopya_central_token" in res_login.cookies
    token = token_resp["access_token"]

    # 5. Consultar /me usando cookie HttpOnly o Bearer Token -> 200
    res_me_cookie = client.get("/api/v1/auth/me")
    assert res_me_cookie.status_code == 200
    assert res_me_cookie.json()["coopya_username"] == "admin_test"

    res_me_bearer = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res_me_bearer.status_code == 200
    assert res_me_bearer.json()["rol"] == "admin"

    # 6. Logout limpia ambas cookies
    res_logout = client.post("/api/v1/auth/logout")
    assert res_logout.status_code == 200

    res_no_token = client.get("/api/v1/auth/me")
    assert res_no_token.status_code in [401, 403]

    # 7. Token inválido -> 401
    res_fake_token = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer token_invalido_123"})
    assert res_fake_token.status_code == 401


def test_default_admin_user_and_token_expiration(client):
    """Valida que la expiración del JWT coincida con ACCESS_TOKEN_EXPIRE_MINUTES."""
    res = client.post(
        "/api/v1/auth/login",
        json={
            "usuario": "admin_test",
            "password": settings.MASTER_ADMIN_PASSWORD,
        },
    )
    assert res.status_code == 200
    token = res.json()["access_token"]

    payload = decode_access_token(token)
    assert "exp" in payload and "iat" in payload
    expiration_duration_seconds = payload["exp"] - payload["iat"]
    assert expiration_duration_seconds == settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60


def test_notifications_endpoints_require_auth(client):
    """Verifica que los endpoints mutantes de Web Push exijan autenticación."""
    client.cookies.clear()
    res_sub = client.post(
        "/api/v1/notifications/subscribe",
        json={"endpoint": "https://example.com/push/1", "keys": {"p256dh": "k1", "auth": "a1"}},
    )
    assert res_sub.status_code == 401

    res_unsub = client.post("/api/v1/notifications/unsubscribe?endpoint=https://example.com/push/1")
    assert res_unsub.status_code == 401

    res_test = client.post(
        "/api/v1/notifications/test",
        json={"title": "Test", "body": "Body"},
    )
    assert res_test.status_code == 401


def test_coopya_directory_permissions_and_rbac_flow(client):
    """Verifica consulta de padrón CoopYa Central, asignación de roles locales y sincronía con asignables."""
    client.cookies.clear()
    assert client.get("/api/v1/auth/users").status_code == 401

    # Login con cookies para conservar coopya_central_token además del Bearer
    login_admin = client.post(
        "/api/v1/auth/login",
        json={"usuario": "admin_test", "password": settings.MASTER_ADMIN_PASSWORD},
    )
    assert login_admin.status_code == 200
    admin_headers = {
        "Authorization": f"Bearer {login_admin.json()['access_token']}",
        "X-Central-Token": "mock-central-token-admin_test",
    }
    client.cookies.clear()

    # 1. Listar usuarios desde CoopYa Central: incluye 'sinpermisos' con registrado_en_ticketera=False
    res_list = client.get("/api/v1/auth/users", headers=admin_headers)
    assert res_list.status_code == 200, res_list.text
    directory = res_list.json()
    admin_entry = next(u for u in directory if u["coopya_username"] == "admin_test")
    assert admin_entry["registrado_en_ticketera"] is True
    assert admin_entry["rol"] == "admin"

    # 2. Registrar otro usuario en el mock central sin mail y habilitarlo en Ticketera
    central_op = register_mock_central_user("laura_g", mail=None, password="ClaveCentral123!")
    res_perm = client.put(
        "/api/v1/auth/users/laura_g/permissions",
        headers=admin_headers,
        json={
            "coopya_user_id": central_op.id,
            "nombre": "Laura Gomez",
            "email": None,
            "rol": "operador",
            "activo": True,
            "acceso_tickets": True,
            "acceso_recordatorios": False,
        },
    )
    assert res_perm.status_code == 200, res_perm.text
    created = res_perm.json()
    op_id = created["id"]
    assert created["coopya_username"] == "laura_g"
    assert created["email"] is None
    assert created["rol"] == "operador"
    assert created["activo"] is True

    # 3. Verificar que aparece en /catalogs/asignables
    res_asig = client.get("/api/v1/catalogs/asignables")
    assert res_asig.status_code == 200
    assert any(a["label"] == "Laura Gomez" for a in res_asig.json())

    # 4. La operadora puede loguearse con credenciales CoopYa pero NO ver padrón Admin (403)
    res_op_login = client.post(
        "/api/v1/auth/login",
        json={"usuario": "laura_g", "password": "ClaveCentral123!"},
    )
    assert res_op_login.status_code == 200
    op_headers = {"Authorization": f"Bearer {res_op_login.json()['access_token']}"}
    client.cookies.clear()
    assert client.get("/api/v1/auth/users", headers=op_headers).status_code == 403
    assert client.get("/api/v1/tickets/", headers=op_headers).status_code == 200
    assert client.get("/api/v1/reminders/", headers=op_headers).status_code == 403

    # 5. Admin deshabilita a Laura -> queda bloqueada para entrar y desaparece de asignables
    res_patch = client.patch(
        f"/api/v1/auth/users/{op_id}",
        json={"nombre": "Laura Gomez Mod", "activo": False},
        headers=admin_headers,
    )
    assert res_patch.status_code == 200
    assert res_patch.json()["activo"] is False

    res_inactive = client.post(
        "/api/v1/auth/login",
        json={"usuario": "laura_g", "password": "ClaveCentral123!"},
    )
    assert res_inactive.status_code == 403
    res_asig_after = client.get("/api/v1/catalogs/asignables")
    assert all(a["label"] != "Laura Gomez Mod" for a in res_asig_after.json())

    # 6. Admin no puede auto-desactivarse ni auto-revocarse
    assert (
        client.patch(
            f"/api/v1/auth/users/{admin_entry['local_id']}",
            json={"activo": False},
            headers=admin_headers,
        ).status_code
        == 400
    )
    assert (
        client.delete(
            f"/api/v1/auth/users/{admin_entry['local_id']}",
            headers=admin_headers,
        ).status_code
        == 400
    )

    # 7. Admin revoca permisos locales de Laura -> vuelve a quedar pendiente en padrón
    assert client.delete(f"/api/v1/auth/users/{op_id}", headers=admin_headers).status_code == 204


def test_assignable_flags_filter_catalogs_by_module(client):
    """Verifica que asignable_tickets y asignable_recordatorios filtren /catalogs/asignables por módulo."""
    res_admin = client.post(
        "/api/v1/auth/login",
        json={"usuario": "admin_test", "password": settings.MASTER_ADMIN_PASSWORD},
    )
    assert res_admin.status_code == 200, res_admin.text
    admin_headers = {"Authorization": f"Bearer {res_admin.json()['access_token']}"}
    client.cookies.clear()

    register_mock_central_user("laura_g")

    res_rec_only = client.put(
        "/api/v1/auth/users/laura_g/permissions",
        json={
            "nombre": "Laura Calendario",
            "rol": "operador",
            "activo": True,
            "acceso_tickets": False,
            "acceso_recordatorios": True,
            "asignable_tickets": False,
            "asignable_recordatorios": True,
        },
        headers=admin_headers,
    )
    assert res_rec_only.status_code == 200, res_rec_only.text
    assert res_rec_only.json()["asignable_tickets"] is False
    assert res_rec_only.json()["asignable_recordatorios"] is True

    res_tkt_only = client.put(
        "/api/v1/auth/users/fbernard/permissions",
        json={
            "nombre": "Facundo Bernard",
            "rol": "admin",
            "activo": True,
            "acceso_tickets": True,
            "acceso_recordatorios": True,
            "asignable_tickets": True,
            "asignable_recordatorios": False,
        },
        headers=admin_headers,
    )
    assert res_tkt_only.status_code == 200, res_tkt_only.text

    tickets_list = client.get("/api/v1/catalogs/asignables?modulo=tickets").json()
    reminders_list = client.get("/api/v1/catalogs/asignables?modulo=recordatorios").json()

    assert all(item["label"] != "Laura Calendario" for item in tickets_list)
    assert any(item["label"] == "Facundo Bernard" for item in tickets_list)

    assert any(item["label"] == "Laura Calendario" for item in reminders_list)
    assert all(item["label"] != "Facundo Bernard" for item in reminders_list)
