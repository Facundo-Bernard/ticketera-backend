from datetime import date, datetime, timedelta, timezone
from typing import List, Set
from beanie import PydanticObjectId
from fastapi import Depends
from ...core.exceptions import BadRequestException, NotFoundException
from ...core.sse_manager import sse_manager
from .category_service import ReminderCategoryService
from .model import Holiday, Reminder
from .repository import HolidayRepository, ReminderRepository
from .schedule_utils import AR_TZ, compute_next_schedule
from .scheduler import reminder_scheduler
from .schemas import (
    HolidayCreate,
    HolidayResponse,
    ReminderCreate,
    ReminderResponse,
    ReminderUpdate,
)


class ReminderService:
    def __init__(
        self,
        reminder_repo: ReminderRepository = Depends(),
        holiday_repo: HolidayRepository = Depends(),
        category_service: ReminderCategoryService = Depends(),
    ):
        self.reminder_repo = reminder_repo
        self.holiday_repo = holiday_repo
        self.category_service = category_service

    async def _get_holiday_set(self) -> Set[date]:
        docs = await self.holiday_repo.get_all_ordered()
        res: Set[date] = set()
        for d in docs:
            try:
                res.add(date.fromisoformat(d.fecha))
            except ValueError:
                continue
        return res

    async def _broadcast_updated(self, event: str = "recordatorios_actualizados") -> None:
        try:
            await sse_manager.broadcast(event, {"ts": datetime.now(timezone.utc).isoformat()})
        except Exception:
            pass

    async def _recalculate_all_pending(self) -> None:
        holidays = await self._get_holiday_set()
        now = datetime.now(timezone.utc)
        pending = await Reminder.find(Reminder.estado == "pendiente").to_list()
        for doc in pending:
            next_target, next_fire = compute_next_schedule(doc, now_utc=now, holidays=holidays)
            doc.fecha_objetivo_actual = next_target
            doc.proximo_disparo = next_fire
            doc.actualizado_en = now
            await doc.save()
        reminder_scheduler.notify_change()
        await self._broadcast_updated()

    # ---- Feriados ----
    async def list_holidays(self) -> List[HolidayResponse]:
        docs = await self.holiday_repo.get_all_ordered()
        return [HolidayResponse.model_validate(d) for d in docs]

    async def add_holiday(self, data: HolidayCreate) -> HolidayResponse:
        try:
            parsed = date.fromisoformat(data.fecha)
        except ValueError:
            raise BadRequestException("Fecha de feriado inválida (usá YYYY-MM-DD).")

        existing = await self.holiday_repo.get_by_fecha(data.fecha)
        if existing:
            existing.nombre = data.nombre
            existing.anio = parsed.year
            await existing.save()
            await self._recalculate_all_pending()
            return HolidayResponse.model_validate(existing)

        doc = Holiday(fecha=data.fecha, nombre=data.nombre, anio=parsed.year)
        await doc.insert()
        await self._recalculate_all_pending()
        return HolidayResponse.model_validate(doc)

    async def delete_holiday(self, holiday_id: str) -> None:
        try:
            obj_id = PydanticObjectId(holiday_id)
        except Exception:
            raise BadRequestException("ID de feriado inválido.")
        doc = await self.holiday_repo.get(obj_id)
        if not doc:
            raise NotFoundException("Feriado no encontrado.")
        await doc.delete()
        await self._recalculate_all_pending()

    # ---- Recordatorios ----
    async def list_reminders(self) -> List[ReminderResponse]:
        docs = await self.reminder_repo.get_all_ordered()
        return [ReminderResponse.model_validate(d) for d in docs]

    async def create_reminder(self, data: ReminderCreate, creator_email: str) -> ReminderResponse:
        now = datetime.now(timezone.utc)
        holidays = await self._get_holiday_set()
        resolved_categoria_id = await self.category_service.ensure_category_exists(data.categoria_id)
        doc = Reminder(
            titulo=data.titulo,
            descripcion=data.descripcion,
            categoria_id=resolved_categoria_id,
            asignados=[a.strip() for a in data.asignados if a and a.strip()],
            estado="pendiente",
            horario_inicio=data.horario_inicio,
            horario_fin=data.horario_fin,
            repetir_cada_minutos=data.repetir_cada_minutos,
            regla=data.regla,
            creado_por=creator_email.strip().lower(),
            creado_en=now,
            actualizado_en=now,
        )
        next_target, next_fire = compute_next_schedule(doc, now_utc=now, holidays=holidays)
        doc.fecha_objetivo_actual = next_target
        doc.proximo_disparo = next_fire
        await doc.insert()

        reminder_scheduler.notify_change()
        await self._broadcast_updated()
        return ReminderResponse.model_validate(doc)

    async def update_reminder(self, reminder_id: str, data: ReminderUpdate) -> ReminderResponse:
        try:
            obj_id = PydanticObjectId(reminder_id)
        except Exception:
            raise BadRequestException("ID de recordatorio inválido.")

        doc = await self.reminder_repo.get(obj_id)
        if not doc:
            raise NotFoundException("Recordatorio no encontrado.")

        now = datetime.now(timezone.utc)
        rule_changed = data.regla is not None

        if data.titulo is not None:
            doc.titulo = data.titulo.strip()
        if data.descripcion is not None:
            doc.descripcion = data.descripcion.strip()
        if "categoria_id" in data.model_fields_set:
            doc.categoria_id = await self.category_service.ensure_category_exists(data.categoria_id)
        if data.asignados is not None:
            doc.asignados = [a.strip() for a in data.asignados if a and a.strip()]
        if data.horario_inicio is not None:
            doc.horario_inicio = data.horario_inicio
        if "horario_fin" in data.model_fields_set:
            doc.horario_fin = data.horario_fin
        if "repetir_cada_minutos" in data.model_fields_set:
            doc.repetir_cada_minutos = data.repetir_cada_minutos
        if data.regla is not None:
            doc.regla = data.regla
        if data.estado is not None:
            if data.estado == "pendiente" and doc.estado != "pendiente":
                doc.alerta_activa = False
                doc.pospuesto_hasta = None
                doc.ciclo_completado_para = None
                doc.ultimo_disparo_en = None
            doc.estado = data.estado

        if rule_changed:
            doc.alerta_activa = False
            doc.pospuesto_hasta = None
            doc.ciclo_completado_para = None
            doc.ultimo_disparo_en = None

        holidays = await self._get_holiday_set()
        next_target, next_fire = compute_next_schedule(doc, now_utc=now, holidays=holidays)
        doc.fecha_objetivo_actual = next_target
        doc.proximo_disparo = next_fire
        doc.actualizado_en = now
        await doc.save()

        reminder_scheduler.notify_change()
        await self._broadcast_updated()
        return ReminderResponse.model_validate(doc)

    async def complete_cycle(self, reminder_id: str) -> ReminderResponse:
        try:
            obj_id = PydanticObjectId(reminder_id)
        except Exception:
            raise BadRequestException("ID de recordatorio inválido.")

        doc = await self.reminder_repo.get(obj_id)
        if not doc:
            raise NotFoundException("Recordatorio no encontrado.")

        now = datetime.now(timezone.utc)
        today_ar = now.astimezone(AR_TZ).date().isoformat()

        doc.alerta_activa = False
        doc.pospuesto_hasta = None
        doc.ultimo_completado_en = now
        doc.ciclo_completado_para = doc.fecha_objetivo_actual or today_ar
        doc.ultimo_disparo_en = None

        if doc.regla.tipo == "unico":
            doc.estado = "completado"
            doc.proximo_disparo = None
        else:
            holidays = await self._get_holiday_set()
            next_target, next_fire = compute_next_schedule(doc, now_utc=now, holidays=holidays)
            doc.fecha_objetivo_actual = next_target
            doc.proximo_disparo = next_fire
            if next_target is None:
                doc.estado = "completado"

        doc.actualizado_en = now
        await doc.save()

        reminder_scheduler.notify_change()
        await self._broadcast_updated()
        return ReminderResponse.model_validate(doc)

    async def snooze_reminder(self, reminder_id: str, minutes: int) -> ReminderResponse:
        try:
            obj_id = PydanticObjectId(reminder_id)
        except Exception:
            raise BadRequestException("ID de recordatorio inválido.")

        doc = await self.reminder_repo.get(obj_id)
        if not doc:
            raise NotFoundException("Recordatorio no encontrado.")

        now = datetime.now(timezone.utc)
        snooze_until = now + timedelta(minutes=minutes)

        doc.estado = "pendiente"
        doc.alerta_activa = False
        doc.pospuesto_hasta = snooze_until
        doc.proximo_disparo = snooze_until
        doc.actualizado_en = now
        await doc.save()

        reminder_scheduler.notify_change()
        await self._broadcast_updated()
        return ReminderResponse.model_validate(doc)

    async def delete_reminder(self, reminder_id: str) -> None:
        try:
            obj_id = PydanticObjectId(reminder_id)
        except Exception:
            raise BadRequestException("ID de recordatorio inválido.")

        doc = await self.reminder_repo.get(obj_id)
        if not doc:
            raise NotFoundException("Recordatorio no encontrado.")

        await doc.delete()
        reminder_scheduler.notify_change()
        await self._broadcast_updated()
