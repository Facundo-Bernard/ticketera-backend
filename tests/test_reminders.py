from datetime import date, datetime, timezone
import time
import uuid
import pytest
from starlette.testclient import TestClient

from src.main import app
from src.modules.reminders.model import Reminder, ReminderRule
from src.modules.reminders.schedule_utils import AR_TZ, compute_next_schedule
from tests.conftest import create_operator_headers, login_admin_headers


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def _create_operator_headers(client: TestClient) -> dict[str, str]:
    return create_operator_headers(client, prefix="rem_op")


def test_schedule_utils_business_day_holidays_and_intraday_repeat():
    # 2026-11-28 es Sábado -> con habil_anterior debe caer Viernes 2026-11-27
    # Si además Viernes 2026-11-27 es feriado -> debe correr a Jueves 2026-11-26
    holidays = {date(2026, 11, 27)}
    now_utc = datetime(2026, 11, 10, 15, 0, tzinfo=timezone.utc)

    rem = Reminder.model_construct(
        titulo="Cobranzas mes",
        estado="pendiente",
        horario_inicio="09:00",
        horario_fin="18:00",
        repetir_cada_minutos=30,
        regla=ReminderRule(
            tipo="mensual_dia",
            dia_mes=28,
            ajuste_habil="habil_anterior",
            dias_aviso_previo=[0],
        ),
        alerta_activa=False,
    )

    target_str, fire_utc = compute_next_schedule(rem, now_utc=now_utc, holidays=holidays)
    assert target_str == "2026-11-26"
    assert fire_utc is not None
    assert fire_utc.astimezone(AR_TZ).strftime("%Y-%m-%d %H:%M") == "2026-11-26 09:00"

    # Cuando alerta_activa=True a las 17:45 AR, repetir cada 30m cruza 18:00 y pasa al día siguiente 09:00 AR
    rem.alerta_activa = True
    rem.ciclo_completado_para = None
    late_now = datetime(2026, 11, 26, 17, 45, tzinfo=AR_TZ).astimezone(timezone.utc)
    _, next_fire = compute_next_schedule(rem, now_utc=late_now, holidays=holidays)
    assert next_fire is not None
    assert next_fire.astimezone(AR_TZ).strftime("%Y-%m-%d %H:%M") == "2026-11-27 09:00"


def test_reminders_and_holidays_end_to_end(client: TestClient, silence_push_notifications_in_tests):
    assert client.get("/api/v1/reminders/").status_code == 401
    op_headers = _create_operator_headers(client)

    # 1. Operador crea recordatorio mensual día 28 (2026-11-28 es Sábado -> Viernes 2026-11-27)
    create_res = client.post(
        "/api/v1/reminders/",
        headers=op_headers,
        json={
            "titulo": "Mandar lista a cobrar",
            "descripcion": "Enviar rendición mensual",
            "asignados": ["cobranzas@coopya.com"],
            "horario_inicio": "09:00",
            "horario_fin": "18:00",
            "repetir_cada_minutos": 30,
            "regla": {
                "tipo": "mensual_dia",
                "dia_mes": 28,
                "ajuste_habil": "habil_anterior",
                "dias_aviso_previo": [0],
            },
        },
    )
    assert create_res.status_code == 201, create_res.text
    created = create_res.json()
    rem_id = created["id"]
    first_target = created["fecha_objetivo_actual"]

    # 2. Agregar esa fecha objetivo como feriado recalcula automáticamente los recordatorios pendientes
    h_res = client.post(
        "/api/v1/holidays/",
        headers=op_headers,
        json={"fecha": first_target, "nombre": "Feriado Puente Test"},
    )
    assert h_res.status_code == 201, h_res.text
    holiday_id = h_res.json()["id"]

    list_res = client.get("/api/v1/reminders/", headers=op_headers)
    assert list_res.status_code == 200
    recalculated = next(r for r in list_res.json() if r["id"] == rem_id)
    assert recalculated["fecha_objetivo_actual"] < first_target

    # 3. Crear un recordatorio único con vencimiento inmediato y dispararlo vía process_due_reminders
    today_ar = datetime.now(AR_TZ).date().isoformat()
    due_res = client.post(
        "/api/v1/reminders/",
        headers=op_headers,
        json={
            "titulo": "Recordatorio inmediato",
            "descripcion": "Debe disparar ahora",
            "asignados": [],
            "horario_inicio": "00:00",
            "horario_fin": "23:59",
            "repetir_cada_minutos": 15,
            "regla": {
                "tipo": "unico",
                "fecha_unica": today_ar,
                "ajuste_habil": "ninguno",
                "dias_aviso_previo": [0],
            },
        },
    )
    assert due_res.status_code == 201, due_res.text
    due_id = due_res.json()["id"]

    # Esperar brevemente a que el scheduler despierte por evento y procese el vencimiento
    time.sleep(0.4)
    due_list = client.get("/api/v1/reminders/", headers=op_headers).json()
    fired_due = next(r for r in due_list if r["id"] == due_id)
    assert fired_due["alerta_activa"] is True
    assert fired_due["ultimo_disparo_en"] is not None
    assert silence_push_notifications_in_tests.called

    # Verificar posponer y completar vía endpoints
    snooze_res = client.post(
        f"/api/v1/reminders/{due_id}/snooze",
        headers=op_headers,
        json={"minutes": 45},
    )
    assert snooze_res.status_code == 200
    assert snooze_res.json()["pospuesto_hasta"] is not None

    complete_res = client.post(
        f"/api/v1/reminders/{due_id}/complete",
        headers=op_headers,
    )
    assert complete_res.status_code == 200
    assert complete_res.json()["estado"] == "completado"
    assert complete_res.json()["alerta_activa"] is False

    # Completar ciclo de mensual avanza al mes siguiente manteniéndose pendiente
    comp_monthly = client.post(
        f"/api/v1/reminders/{rem_id}/complete",
        headers=op_headers,
    )
    assert comp_monthly.status_code == 200
    assert comp_monthly.json()["estado"] == "pendiente"
    assert comp_monthly.json()["fecha_objetivo_actual"] > recalculated["fecha_objetivo_actual"]

    # Limpieza
    assert client.delete(f"/api/v1/reminders/{rem_id}", headers=op_headers).status_code == 204
    assert client.delete(f"/api/v1/reminders/{due_id}", headers=op_headers).status_code == 204
    assert client.delete(f"/api/v1/holidays/{holiday_id}", headers=op_headers).status_code == 204


def test_reminder_categories_rbac_crud_and_delete_guard(client: TestClient):
    admin_headers = login_admin_headers(client)
    op_headers = _create_operator_headers(client)
    # Operador no puede crear categorías
    forbidden_res = client.post(
        "/api/v1/reminder-categories/",
        headers=op_headers,
        json={"nombre": "No permitido", "color": "#2563eb"},
    )
    assert forbidden_res.status_code == 403

    # Admin crea dos categorías
    cat1_res = client.post(
        "/api/v1/reminder-categories/",
        headers=admin_headers,
        json={"nombre": "Impuestos", "color": "#dc2626"},
    )
    assert cat1_res.status_code == 201, cat1_res.text
    cat1 = cat1_res.json()
    assert cat1["nombre"] == "Impuestos"
    assert cat1["visible"] is True
    assert cat1["reminder_count"] == 0

    cat2_res = client.post(
        "/api/v1/reminder-categories/",
        headers=admin_headers,
        json={"nombre": "Servidores", "color": "#0891b2"},
    )
    assert cat2_res.status_code == 201, cat2_res.text
    cat2 = cat2_res.json()

    # Operador puede listarlas
    list_res = client.get("/api/v1/reminder-categories/", headers=op_headers)
    assert list_res.status_code == 200
    assert [c["id"] for c in list_res.json()] == [cat1["id"], cat2["id"]]

    # Operador no puede reordenar ni editar ni borrar
    assert (
        client.patch(
            "/api/v1/reminder-categories/reorder",
            headers=op_headers,
            json={"category_ids": [cat2["id"], cat1["id"]]},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/reminder-categories/{cat1['id']}",
            headers=op_headers,
            json={"visible": False},
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/reminder-categories/{cat1['id']}", headers=op_headers).status_code == 403

    # Admin reordena
    reorder_res = client.patch(
        "/api/v1/reminder-categories/reorder",
        headers=admin_headers,
        json={"category_ids": [cat2["id"], cat1["id"]]},
    )
    assert reorder_res.status_code == 200
    assert [c["id"] for c in reorder_res.json()] == [cat2["id"], cat1["id"]]

    # Crear recordatorio asociado a cat1
    rem_res = client.post(
        "/api/v1/reminders/",
        headers=op_headers,
        json={
            "titulo": "Presentar DDJJ",
            "descripcion": "Categorizado",
            "categoria_id": cat1["id"],
            "horario_inicio": "10:00",
            "regla": {"tipo": "mensual_dia", "dia_mes": 25, "dias_aviso_previo": [0]},
        },
    )
    assert rem_res.status_code == 201, rem_res.text
    rem = rem_res.json()
    assert rem["categoria_id"] == cat1["id"]

    # El conteo de cat1 debe ser 1
    list_after = client.get("/api/v1/reminder-categories/", headers=op_headers).json()
    counts = {c["id"]: c["reminder_count"] for c in list_after}
    assert counts[cat1["id"]] == 1
    assert counts[cat2["id"]] == 0

    # Borrar categoría con recordatorio asociado queda bloqueado (409 Conflict)
    blocked_del = client.delete(f"/api/v1/reminder-categories/{cat1['id']}", headers=admin_headers)
    assert blocked_del.status_code == 409

    # En su lugar se puede ocultar
    hide_res = client.patch(
        f"/api/v1/reminder-categories/{cat1['id']}",
        headers=admin_headers,
        json={"visible": False, "nombre": "Impuestos Mensuales"},
    )
    assert hide_res.status_code == 200
    assert hide_res.json()["visible"] is False
    assert hide_res.json()["nombre"] == "Impuestos Mensuales"
    assert hide_res.json()["reminder_count"] == 1

    # Quitar la categoría del recordatorio y verificar que permite borrar luego
    unassign_res = client.patch(
        f"/api/v1/reminders/{rem['id']}",
        headers=op_headers,
        json={"categoria_id": None},
    )
    assert unassign_res.status_code == 200
    assert unassign_res.json()["categoria_id"] is None

    assert client.delete(f"/api/v1/reminder-categories/{cat1['id']}", headers=admin_headers).status_code == 204
    assert client.delete(f"/api/v1/reminder-categories/{cat2['id']}", headers=admin_headers).status_code == 204
    assert client.delete(f"/api/v1/reminders/{rem['id']}", headers=op_headers).status_code == 204
