import os
import sys
from typing import Dict, List, Optional
from unittest.mock import AsyncMock, patch
import uuid

import pytest
from pymongo import MongoClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Aislar siempre los tests en una base dedicada local para no tocar datos reales
TEST_DB_NAME = "tickets_db_test"
TEST_MONGO_URI = f"mongodb://127.0.0.1:27017/{TEST_DB_NAME}"

from src.config.settings import settings  # noqa: E402
from src.modules.auth.coopya_client import CoopyaAuthResult, CoopyaCentralUser  # noqa: E402

settings.MONGO_DB_NAME = TEST_DB_NAME
settings.MONGO_URI = TEST_MONGO_URI
settings.MASTER_ADMIN_EMAIL = "admin_test@sistemas.com"
settings.MASTER_ADMIN_PASSWORD = "TestAdminPassword123!"
settings.COOPYA_BOOTSTRAP_ADMINS = ["admin_test", "fbernard", "nmonti"]
settings.JWT_SECRET_KEY = "test_secret_key_for_pytest_only_32chars_long"
if "admin_test@sistemas.com" not in settings.ADMIN_EMAILS:
    settings.ADMIN_EMAILS.append("admin_test@sistemas.com")

from tests.coopya_mock import (  # noqa: E402
    MOCK_CENTRAL_DIRECTORY,
    MOCK_CENTRAL_PASSWORDS,
    register_mock_central_user,
)


@pytest.fixture(scope="session", autouse=True)
def isolated_test_database():
    """Limpia la base de pruebas local antes y después de la corrida completa."""
    client = MongoClient(TEST_MONGO_URI, serverSelectionTimeoutMS=3000)
    client.drop_database(TEST_DB_NAME)
    yield
    client.drop_database(TEST_DB_NAME)
    client.close()


@pytest.fixture(autouse=True)
def reset_ip_rate_limit():
    """Evita que el rate limit en memoria por IP bloquee tests independientes en TestClient."""
    from src.services.rate_limit_service import _ip_requests

    _ip_requests.clear()
    yield
    _ip_requests.clear()


@pytest.fixture(autouse=True)
def silence_push_notifications_in_tests():
    """Silencia el envío de notificaciones Web Push reales durante los tests."""
    with patch(
        "src.modules.notifications.service.NotificationService.broadcast",
        new_callable=AsyncMock,
    ) as mock_broadcast:
        mock_broadcast.return_value = 0
        yield mock_broadcast


@pytest.fixture(autouse=True)
def mock_coopya_central_in_tests():
    """Simula CoopYa Central en los tests para validar credenciales y listar padrón sin red externa."""

    async def _fake_validate(self, usuario: str, password: str) -> Optional[CoopyaAuthResult]:
        clean = (usuario or "").strip().lower()
        expected = MOCK_CENTRAL_PASSWORDS.get(clean)
        if expected and password == expected:
            return CoopyaAuthResult(usuario=clean, token=f"mock-central-token-{clean}")
        return None

    async def _fake_list_users(
        self,
        central_token: str,
        busqueda: Optional[str] = None,
        estado: str = "TODOS",
    ) -> List[CoopyaCentralUser]:
        if not central_token or not central_token.startswith("mock-central-token-"):
            from src.core.exceptions import UnauthorizedException

            raise UnauthorizedException("Token central inválido en test")
        return list(MOCK_CENTRAL_DIRECTORY)

    with (
        patch(
            "src.modules.auth.coopya_client.CoopyaCentralClient.validate_credentials",
            new=_fake_validate,
        ),
        patch(
            "src.modules.auth.coopya_client.CoopyaCentralClient.list_users",
            new=_fake_list_users,
        ),
    ):
        yield


def login_admin_headers(client) -> Dict[str, str]:
    """Helper compartido para autenticar el cliente de pruebas como admin sin dejar cookies residuales."""
    res = client.post(
        "/api/v1/auth/login",
        json={
            "usuario": "admin_test",
            "password": settings.MASTER_ADMIN_PASSWORD,
        },
    )
    assert res.status_code == 200, f"Error en login de test: {res.text}"
    token = res.json()["access_token"]
    client.cookies.clear()
    return {"Authorization": f"Bearer {token}"}


def create_operator_headers(
    client,
    *,
    prefix: str = "op",
    acceso_tickets: bool = True,
    acceso_recordatorios: bool = True,
    nombre: Optional[str] = None,
    with_email: bool = True,
) -> Dict[str, str]:
    uid = uuid.uuid4().hex[:6]
    username = f"{prefix}_{uid}"
    email = f"{username}@coopya.com" if with_email else None
    password = "OperatorPassword123!"

    central_user = register_mock_central_user(username, mail=email, password=password)
    admin_headers = login_admin_headers(client)

    perm_res = client.put(
        f"/api/v1/auth/users/{username}/permissions",
        headers=admin_headers,
        json={
            "coopya_user_id": central_user.id,
            "nombre": nombre or f"Operador {uid}",
            "email": email,
            "rol": "operador",
            "activo": True,
            "acceso_tickets": acceso_tickets,
            "acceso_recordatorios": acceso_recordatorios,
        },
    )
    assert perm_res.status_code == 200, perm_res.text

    login_res = client.post(
        "/api/v1/auth/login",
        json={"usuario": username, "password": password},
    )
    assert login_res.status_code == 200, login_res.text
    token = login_res.json()["access_token"]
    client.cookies.clear()
    return {"Authorization": f"Bearer {token}"}
