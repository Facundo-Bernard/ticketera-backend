from io import BytesIO
import uuid
import pytest
from openpyxl import Workbook
from starlette.testclient import TestClient

from src.main import app
from tests.conftest import create_operator_headers, login_admin_headers


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def _create_user_headers(
    client: TestClient,
    *,
    acceso_tickets: bool = True,
    acceso_recordatorios: bool = True,
) -> dict[str, str]:
    return create_operator_headers(
        client,
        prefix="cal_op",
        acceso_tickets=acceso_tickets,
        acceso_recordatorios=acceso_recordatorios,
    )


def _build_sample_xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["producto", "ente - digito", "fecha de cobro", "fecha impacto", "fecha present TOPE"])
    ws.append(["CRONOGRAMA", "ips 0 -3", "27/11/2026", "26/11/2026", "24/11/2026"])
    ws.append([None, "ips 4- 9", "30/11/2026", "27/11/2026", "25/11/2026"])
    ws.append([None, "policia", "2/12/2026", "1/12/2026", "27/11/2026"])
    ws.merge_cells("A2:A4")
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def test_module_rbac_reminders_only_operator(client: TestClient):
    admin_headers = login_admin_headers(client)

    # No se permite habilitar operador sin ningún módulo activo
    bad_user = client.put(
        f"/api/v1/auth/users/none_{uuid.uuid4().hex[:6]}/permissions",
        headers=admin_headers,
        json={
            "nombre": "Sin Acceso",
            "rol": "operador",
            "activo": True,
            "acceso_tickets": False,
            "acceso_recordatorios": False,
        },
    )
    assert bad_user.status_code == 400

    # Operadora con acceso exclusivo a Recordatorios y Calendario
    rem_only_headers = _create_user_headers(
        client,
        acceso_tickets=False,
        acceso_recordatorios=True,
    )

    # Bloqueada en módulo Tickets / Columnas / Códigos
    assert client.get("/api/v1/tickets/", headers=rem_only_headers).status_code == 403
    assert client.get("/api/v1/columns/", headers=rem_only_headers).status_code == 403
    assert client.get("/api/v1/requester/codes", headers=rem_only_headers).status_code == 403

    # Permitida en Recordatorios, Feriados, lectura de Categorías y Plantillas
    assert client.get("/api/v1/reminders/", headers=rem_only_headers).status_code == 200
    assert client.get("/api/v1/holidays/", headers=rem_only_headers).status_code == 200
    assert client.get("/api/v1/reminder-categories/", headers=rem_only_headers).status_code == 200
    assert client.get("/api/v1/reminder-templates/", headers=rem_only_headers).status_code == 200

    # No puede mutar plantillas ni categorías (solo Admin)
    assert (
        client.post(
            "/api/v1/reminder-templates/",
            headers=rem_only_headers,
            json={"nombre": "Intento Operadora"},
        ).status_code
        == 403
    )

    # Sí puede crear un recordatorio propio
    created = client.post(
        "/api/v1/reminders/",
        headers=rem_only_headers,
        json={
            "titulo": "Carga de operadora recordatorios",
            "horario_inicio": "09:30",
            "regla": {"tipo": "unico", "fecha_unica": "2026-12-10", "dias_aviso_previo": [0]},
        },
    )
    assert created.status_code == 201, created.text
    rem_id = created.json()["id"]
    assert client.delete(f"/api/v1/reminders/{rem_id}", headers=rem_only_headers).status_code == 204


def test_calendar_templates_excel_import_and_move_date(client: TestClient):
    admin_headers = login_admin_headers(client)
    rem_only_headers = _create_user_headers(
        client,
        acceso_tickets=False,
        acceso_recordatorios=True,
    )

    # 1. Admin crea categoría y plantilla con palabra clave "ips"
    cat_res = client.post(
        "/api/v1/reminder-categories/",
        headers=admin_headers,
        json={"nombre": "Cronogramas", "color": "#dc2626"},
    )
    assert cat_res.status_code == 201, cat_res.text
    cat_id = cat_res.json()["id"]

    tpl_res = client.post(
        "/api/v1/reminder-templates/",
        headers=admin_headers,
        json={
            "nombre": "Cronograma IPS",
            "categoria_id": cat_id,
            "color": "#ef4444",
            "horario_inicio": "08:30",
            "horario_fin": "17:00",
            "repetir_cada_minutos": 45,
            "ajuste_habil": "habil_anterior",
            "dias_aviso_previo": [1, 0],
            "palabras_clave": ["IPS"],
        },
    )
    assert tpl_res.status_code == 201, tpl_res.text
    tpl = tpl_res.json()
    assert tpl["palabras_clave"] == ["ips"]

    # 2. Operadora solo-recordatorios previsualiza archivo .xlsx con celdas combinadas
    xlsx_bytes = _build_sample_xlsx()
    preview_res = client.post(
        "/api/v1/calendar/import/preview",
        headers=rem_only_headers,
        files={
            "file": (
                "cronograma.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        data={"date_column": "tope"},
    )
    assert preview_res.status_code == 200, preview_res.text
    preview = preview_res.json()
    assert preview["valid_count"] == 3
    assert preview["error_count"] == 0
    rows = preview["rows"]
    assert rows[0]["titulo"] == "CRONOGRAMA · ips 0 -3"
    assert rows[0]["fecha_original"] == "2026-11-24"
    assert rows[0]["template_id"] == tpl["id"]
    assert rows[0]["categoria_id"] == cat_id
    assert "Cobro: 27/11/2026" in rows[0]["descripcion"]
    assert "Impacto: 26/11/2026" in rows[0]["descripcion"]
    # Verificar forward-fill de la celda combinada CRONOGRAMA
    assert rows[1]["titulo"] == "CRONOGRAMA · ips 4- 9"
    assert rows[2]["titulo"] == "CRONOGRAMA · policia"
    assert rows[2]["fecha_original"] == "2026-11-27"

    # 3. También funciona pegando texto TSV directo desde Excel
    pasted = (
        "producto\tente - digito\tfecha de cobro\tfecha impacto\tfecha present TOPE\n"
        "CRONOGRAMA\tips 0 -3\t27/11/2026\t26/11/2026\t24/11/2026\n"
        "\tips 4- 9\t30/11/2026\t27/11/2026\t25/11/2026\n"
    )
    paste_preview = client.post(
        "/api/v1/calendar/import/preview",
        headers=rem_only_headers,
        data={"pasted_text": pasted, "date_column": "tope"},
    )
    assert paste_preview.status_code == 200, paste_preview.text
    assert paste_preview.json()["valid_count"] == 2
    assert paste_preview.json()["rows"][1]["producto"] == "CRONOGRAMA"

    # 4. Commit de las 3 filas
    commit_items = [
        {
            "titulo": r["titulo"],
            "descripcion": r["descripcion"],
            "fecha": r["fecha_original"],
            "categoria_id": r["categoria_id"],
            "asignados": r["asignados"],
            "horario_inicio": r["horario_inicio"],
            "horario_fin": r["horario_fin"],
            "repetir_cada_minutos": r["repetir_cada_minutos"],
            "ajuste_habil": r["ajuste_habil"],
            "dias_aviso_previo": r["dias_aviso_previo"],
        }
        for r in rows
    ]
    commit_res = client.post(
        "/api/v1/calendar/import/commit",
        headers=rem_only_headers,
        json={"items": commit_items, "skip_duplicates": True},
    )
    assert commit_res.status_code == 201, commit_res.text
    commit_data = commit_res.json()
    assert commit_data["created_count"] == 3
    assert commit_data["skipped_duplicates"] == 0

    # Re-importar los mismos con skip_duplicates=True omite los 3
    dup_res = client.post(
        "/api/v1/calendar/import/commit",
        headers=rem_only_headers,
        json={"items": commit_items, "skip_duplicates": True},
    )
    assert dup_res.status_code == 201
    assert dup_res.json()["created_count"] == 0
    assert dup_res.json()["skipped_duplicates"] == 3

    # 5. Mover fecha desde el calendario (drag & drop / edición rápida)
    first_id = commit_data["created"][0]["id"]
    move_res = client.patch(
        f"/api/v1/calendar/reminders/{first_id}/move-date",
        headers=rem_only_headers,
        json={"target_date": "2026-11-26"},
    )
    assert move_res.status_code == 200, move_res.text
    moved = move_res.json()
    assert moved["regla"]["fecha_unica"] == "2026-11-26"
    assert moved["fecha_objetivo_actual"] == "2026-11-26"

    # Limpieza
    for created_item in commit_data["created"]:
        assert client.delete(f"/api/v1/reminders/{created_item['id']}", headers=rem_only_headers).status_code == 204
    assert client.delete(f"/api/v1/reminder-templates/{tpl['id']}", headers=admin_headers).status_code == 204
    assert client.delete(f"/api/v1/reminder-categories/{cat_id}", headers=admin_headers).status_code == 204
