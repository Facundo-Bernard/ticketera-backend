from typing import List, Optional
from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from ...core.exceptions import BadRequestException
from ...modules.auth import User, get_current_admin, require_reminders_access
from ...modules.reminders.schemas import ReminderResponse
from .import_service import CalendarImportService
from .schemas import (
    CalendarImportCommitRequest,
    CalendarImportCommitResponse,
    CalendarImportPreviewResponse,
    CalendarMoveDateRequest,
    ImportDateColumn,
    ReminderTemplateCreate,
    ReminderTemplateResponse,
    ReminderTemplateUpdate,
)
from .template_service import ReminderTemplateService

MAX_IMPORT_BYTES = 5 * 1024 * 1024  # 5 MB

router = APIRouter(tags=["Calendar & Reminder Templates"])


@router.get(
    "/reminder-templates/",
    response_model=List[ReminderTemplateResponse],
    summary="Listar plantillas/reglas rápidas de recordatorios (Staff Recordatorios)",
)
async def list_reminder_templates(
    service: ReminderTemplateService = Depends(),
    current_user: User = Depends(require_reminders_access),
):
    return await service.list_templates()


@router.post(
    "/reminder-templates/",
    response_model=ReminderTemplateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear una plantilla/regla de recordatorio (Solo Admin)",
)
async def create_reminder_template(
    payload: ReminderTemplateCreate,
    service: ReminderTemplateService = Depends(),
    current_admin: User = Depends(get_current_admin),
):
    return await service.create_template(payload)


@router.patch(
    "/reminder-templates/{template_id}",
    response_model=ReminderTemplateResponse,
    summary="Actualizar una plantilla/regla de recordatorio (Solo Admin)",
)
async def update_reminder_template(
    template_id: str,
    payload: ReminderTemplateUpdate,
    service: ReminderTemplateService = Depends(),
    current_admin: User = Depends(get_current_admin),
):
    return await service.update_template(template_id, payload)


@router.delete(
    "/reminder-templates/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar una plantilla/regla de recordatorio (Solo Admin)",
)
async def delete_reminder_template(
    template_id: str,
    service: ReminderTemplateService = Depends(),
    current_admin: User = Depends(get_current_admin),
):
    await service.delete_template(template_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/calendar/import/preview",
    response_model=CalendarImportPreviewResponse,
    summary="Previsualizar importación de calendario desde Excel (.xlsx/.csv) o texto pegado",
)
async def preview_calendar_import(
    file: Optional[UploadFile] = File(default=None),
    pasted_text: Optional[str] = Form(default=None),
    date_column: ImportDateColumn = Form(default="tope"),
    default_template_id: Optional[str] = Form(default=None),
    service: CalendarImportService = Depends(),
    current_user: User = Depends(require_reminders_access),
):
    file_bytes: Optional[bytes] = None
    filename: Optional[str] = None
    if file is not None and file.filename:
        file_bytes = await file.read()
        if len(file_bytes) > MAX_IMPORT_BYTES:
            raise BadRequestException("El archivo supera el tamaño máximo permitido de 5 MB.")
        filename = file.filename

    return await service.preview_import(
        file_bytes=file_bytes,
        filename=filename,
        pasted_text=pasted_text,
        date_column=date_column,
        default_template_id=default_template_id or None,
    )


@router.post(
    "/calendar/import/commit",
    response_model=CalendarImportCommitResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Confirmar e importar recordatorios validados al calendario",
)
async def commit_calendar_import(
    payload: CalendarImportCommitRequest,
    service: CalendarImportService = Depends(),
    current_user: User = Depends(require_reminders_access),
):
    return await service.commit_import(payload, creator_email=str(current_user.email))


@router.patch(
    "/calendar/reminders/{reminder_id}/move-date",
    response_model=ReminderResponse,
    summary="Mover la fecha de un recordatorio puntual desde el calendario (Staff Recordatorios)",
)
async def move_calendar_reminder_date(
    reminder_id: str,
    payload: CalendarMoveDateRequest,
    service: CalendarImportService = Depends(),
    current_user: User = Depends(require_reminders_access),
):
    return await service.move_reminder_date(reminder_id, payload.target_date)
