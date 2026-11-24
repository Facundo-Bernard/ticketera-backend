import uuid
import pytest
from starlette.testclient import TestClient

from src.main import app
from tests.conftest import login_admin_headers


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def _create_operator_headers(client: TestClient) -> dict[str, str]:
    uid = uuid.uuid4().hex[:6]
    email = f"col_op_{uid}@coopya.com"
    admin_headers = login_admin_headers(client)
    res = client.post(
        "/api/v1/auth/users",
        headers=admin_headers,
        json={
            "email": email,
            "nombre": "Operador Columnas",
            "password": "OperatorPassword123!",
            "rol": "operador",
        },
    )
    assert res.status_code == 201, res.text
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "OperatorPassword123!"},
    )
    assert login_res.status_code == 200, login_res.text
    token = login_res.json()["access_token"]
    client.cookies.clear()
    return {"Authorization": f"Bearer {token}"}


def test_default_columns_seed_and_rbac(client: TestClient):
    assert client.get("/api/v1/columns/").status_code == 401

    op_headers = _create_operator_headers(client)
    res = client.get("/api/v1/columns/", headers=op_headers)
    assert res.status_code == 200
    cols = res.json()
    assert len(cols) >= 4
    col4 = next(c for c in cols if c["column_id"] == 4)
    assert col4["permite_frecuencia"] is True

    # Operador no puede crear, editar, reordenar ni eliminar columnas
    assert client.post("/api/v1/columns/", headers=op_headers, json={"titulo": "Nueva"}).status_code == 403
    assert client.patch("/api/v1/columns/2", headers=op_headers, json={"titulo": "Edit"}).status_code == 403
    assert client.patch("/api/v1/columns/reorder", headers=op_headers, json={"column_ids": [1, 2, 3, 4]}).status_code == 403
    assert client.delete("/api/v1/columns/2", headers=op_headers).status_code == 403


def test_admin_column_crud_dynamic_ticket_and_delete_guard(client: TestClient):
    admin_headers = login_admin_headers(client)
    uid = uuid.uuid4().hex[:6]

    # 1. Crear columna 5+ con permite_frecuencia=True
    create_res = client.post(
        "/api/v1/columns/",
        headers=admin_headers,
        json={
            "titulo": f"URGENTES {uid}",
            "color": "#9333ea",
            "visible": True,
            "permite_frecuencia": True,
        },
    )
    assert create_res.status_code == 201, create_res.text
    new_col = create_res.json()
    col_id = new_col["column_id"]
    assert col_id >= 5
    assert new_col["permite_frecuencia"] is True

    # 2. Crear ticket en la columna dinámica (valida que se quitó le=4)
    ticket_res = client.post(
        "/api/v1/tickets/",
        headers=admin_headers,
        data={
            "titulo": "Ticket en columna dinámica",
            "descripcion": "Probando columna > 4",
            "correo": f"col_user_{uid}@coopya.com",
            "columna": str(col_id),
        },
    )
    assert ticket_res.status_code == 201, ticket_res.text
    ticket_id = ticket_res.json()["id"]
    assert ticket_res.json()["columna"] == col_id

    # 3. Intentar eliminar la columna mientras tiene un ticket -> 409 Conflict
    blocked_del = client.delete(f"/api/v1/columns/{col_id}", headers=admin_headers)
    assert blocked_del.status_code == 409

    # 4. Ocultar y mostrar columna
    hide_res = client.patch(
        f"/api/v1/columns/{col_id}",
        headers=admin_headers,
        json={"visible": False, "titulo": f"OCULTA {uid}"},
    )
    assert hide_res.status_code == 200
    assert hide_res.json()["visible"] is False
    assert hide_res.json()["ticket_count"] == 1

    # 5. Borrar ticket y luego eliminar la columna vacía -> 204
    assert client.delete(f"/api/v1/tickets/{ticket_id}", headers=admin_headers).status_code == 204
    ok_del = client.delete(f"/api/v1/columns/{col_id}", headers=admin_headers)
    assert ok_del.status_code == 204


def test_reorder_columns(client: TestClient):
    admin_headers = login_admin_headers(client)
    res = client.patch(
        "/api/v1/columns/reorder",
        headers=admin_headers,
        json={"column_ids": [4, 3, 2, 1]},
    )
    assert res.status_code == 200
    ordered_ids = [c["column_id"] for c in res.json()[:4]]
    assert ordered_ids == [4, 3, 2, 1]

    # Restaurar orden estándar para el resto de la suite
    restore = client.patch(
        "/api/v1/columns/reorder",
        headers=admin_headers,
        json={"column_ids": [1, 2, 3, 4]},
    )
    assert restore.status_code == 200
