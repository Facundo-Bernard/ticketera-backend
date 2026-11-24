from typing import List
from fastapi import APIRouter, Depends, Response, status
from ..auth import User, get_current_user
from .schemas import (
    HolidayCreate,
    HolidayResponse,
    ReminderCreate,
    ReminderResponse,
    ReminderSnoozeInput,
    ReminderUpdate,
)
from .service import ReminderService

router = APIRouter(tags=["Reminders & Holidays"])


@router.get(
    "/reminders/",
    response_model=List[ReminderResponse],
    summary="Listar recordatorios (Operador / Admin)",
)
async def list_reminders(
    service: ReminderService = Depends(),
    current_user: User = Depends(get_current_user),
):
    return await service.list_reminders()


@router.post(
    "/reminders/",
    response_model=ReminderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear recordatorio dinámico (Operador / Admin)",
)
async def create_reminder(
    payload: ReminderCreate,
    service: ReminderService = Depends(),
    current_user: User = Depends(get_current_user),
):
    return await service.create_reminder(payload, creator_email=str(current_user.email))


@router.patch(
    "/reminders/{reminder_id}",
    response_model=ReminderResponse,
    summary="Actualizar recordatorio (Operador / Admin)",
)
async def update_reminder(
    reminder_id: str,
    payload: ReminderUpdate,
    service: ReminderService = Depends(),
    current_user: User = Depends(get_current_user),
):
    return await service.update_reminder(reminder_id, payload)


@router.post(
    "/reminders/{reminder_id}/complete",
    response_model=ReminderResponse,
    summary="Marcar ciclo actual como completado y recalcular próximo aviso (Operador / Admin)",
)
async def complete_reminder(
    reminder_id: str,
    service: ReminderService = Depends(),
    current_user: User = Depends(get_current_user),
):
    return await service.complete_cycle(reminder_id)


@router.post(
    "/reminders/{reminder_id}/snooze",
    response_model=ReminderResponse,
    summary="Posponer alerta por X minutos (Operador / Admin)",
)
async def snooze_reminder(
    reminder_id: str,
    payload: ReminderSnoozeInput,
    service: ReminderService = Depends(),
    current_user: User = Depends(get_current_user),
):
    return await service.snooze_reminder(reminder_id, payload.minutes)


@router.delete(
    "/reminders/{reminder_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar recordatorio (Operador / Admin)",
)
async def delete_reminder(
    reminder_id: str,
    service: ReminderService = Depends(),
    current_user: User = Depends(get_current_user),
):
    await service.delete_reminder(reminder_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/holidays/",
    response_model=List[HolidayResponse],
    summary="Listar feriados cargados (Operador / Admin)",
)
async def list_holidays(
    service: ReminderService = Depends(),
    current_user: User = Depends(get_current_user),
):
    return await service.list_holidays()


@router.post(
    "/holidays/",
    response_model=HolidayResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Agregar o actualizar un feriado y recalcular recordatorios (Operador / Admin)",
)
async def upsert_holiday(
    payload: HolidayCreate,
    service: ReminderService = Depends(),
    current_user: User = Depends(get_current_user),
):
    return await service.add_holiday(payload)


@router.delete(
    "/holidays/{holiday_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar feriado y recalcular recordatorios (Operador / Admin)",
)
async def delete_holiday(
    holiday_id: str,
    service: ReminderService = Depends(),
    current_user: User = Depends(get_current_user),
):
    await service.delete_holiday(holiday_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
