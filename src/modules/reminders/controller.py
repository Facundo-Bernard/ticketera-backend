from typing import List
from fastapi import APIRouter, Depends, Response, status
from ..auth import User, get_current_admin, require_reminders_access
from .category_service import ReminderCategoryService
from .schemas import (
    HolidayCreate,
    HolidayResponse,
    ReminderCategoryCreate,
    ReminderCategoryReorderInput,
    ReminderCategoryResponse,
    ReminderCategoryUpdate,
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
    current_user: User = Depends(require_reminders_access),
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
    current_user: User = Depends(require_reminders_access),
):
    return await service.create_reminder(
        payload,
        creator_email=str(current_user.email or current_user.coopya_username or current_user.nombre),
    )


@router.patch(
    "/reminders/{reminder_id}",
    response_model=ReminderResponse,
    summary="Actualizar recordatorio (Operador / Admin)",
)
async def update_reminder(
    reminder_id: str,
    payload: ReminderUpdate,
    service: ReminderService = Depends(),
    current_user: User = Depends(require_reminders_access),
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
    current_user: User = Depends(require_reminders_access),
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
    current_user: User = Depends(require_reminders_access),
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
    current_user: User = Depends(require_reminders_access),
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
    current_user: User = Depends(require_reminders_access),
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
    current_user: User = Depends(require_reminders_access),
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
    current_user: User = Depends(require_reminders_access),
):
    await service.delete_holiday(holiday_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/reminder-categories/",
    response_model=List[ReminderCategoryResponse],
    summary="Listar categorías de recordatorios con conteo (Operador / Admin)",
)
async def list_reminder_categories(
    service: ReminderCategoryService = Depends(),
    current_user: User = Depends(require_reminders_access),
):
    return await service.list_categories()


@router.post(
    "/reminder-categories/",
    response_model=ReminderCategoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear una categoría de recordatorios (Solo Admin)",
)
async def create_reminder_category(
    payload: ReminderCategoryCreate,
    service: ReminderCategoryService = Depends(),
    current_user: User = Depends(get_current_admin),
):
    return await service.create_category(payload)


@router.patch(
    "/reminder-categories/reorder",
    response_model=List[ReminderCategoryResponse],
    summary="Reordenar categorías de recordatorios (Solo Admin)",
)
async def reorder_reminder_categories(
    payload: ReminderCategoryReorderInput,
    service: ReminderCategoryService = Depends(),
    current_user: User = Depends(get_current_admin),
):
    return await service.reorder_categories(payload)


@router.patch(
    "/reminder-categories/{category_id}",
    response_model=ReminderCategoryResponse,
    summary="Actualizar una categoría de recordatorios (Solo Admin)",
)
async def update_reminder_category(
    category_id: str,
    payload: ReminderCategoryUpdate,
    service: ReminderCategoryService = Depends(),
    current_user: User = Depends(get_current_admin),
):
    return await service.update_category(category_id, payload)


@router.delete(
    "/reminder-categories/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar categoría de recordatorios si no tiene recordatorios asociados (Solo Admin)",
)
async def delete_reminder_category(
    category_id: str,
    service: ReminderCategoryService = Depends(),
    current_user: User = Depends(get_current_admin),
):
    await service.delete_category(category_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
