import asyncio
import json
from fastapi import APIRouter, Depends, status, UploadFile, File, Form, Query, Request, Response, HTTPException
from fastapi.responses import StreamingResponse
from typing import List, Optional, Union
from datetime import datetime, timezone
from pydantic import EmailStr, BaseModel, Field
from beanie import PydanticObjectId
from ...schemas.ticket_schema import TicketCreate, TicketUpdate, TicketResponse, TicketPagedResponse
from ...models.ticket_model import PrioridadEnum, EstadoEnum, Frecuencia
from ...services.ticket_service import TicketService
from ...services.gridfs_service import GridFSService
from ...core.exceptions import BadRequestException
from ...core.sse_manager import sse_manager
from ...core.ticket_lock_manager import ticket_lock_manager
from ...modules.auth import get_current_user, get_current_admin, require_tickets_access, User
from ...modules.requester.security import append_ticket_to_requester_cookie, extract_requester_context

REMINDER_SSE_EVENTS = frozenset({
    "recordatorio_disparado",
    "recordatorios_actualizados",
    "categorias_recordatorios_actualizadas",
    "plantillas_recordatorios_actualizadas",
})

class LockRequest(BaseModel):
    usuario: str = Field(..., min_length=1, description="Nombre o correo del operador que solicita el bloqueo")

class UnlockRequest(BaseModel):
    usuario: Optional[str] = Field(None, description="Nombre o correo del operador que libera el bloqueo (opcional)")

router = APIRouter(prefix="/tickets", tags=["Tickets"])

@router.post("/", response_model=TicketResponse, status_code=status.HTTP_201_CREATED, summary="Crear un ticket con texto e imágenes opcionales (Público / Blindado)")
async def create_ticket(
    request: Request,
    response: Response,
    titulo: str = Form(..., min_length=3, max_length=150, description="Título del problema"),
    descripcion: str = Form(..., description="Descripción detallada"),
    correo: Optional[EmailStr] = Form(default=None, description="Correo del solicitante (opcional si inició sesión con CoopYa)"),
    prioridad: PrioridadEnum = Form(PrioridadEnum.MEDIA, description="Prioridad del ticket"),
    asignar: Optional[List[str]] = Form(default=None, description="Técnicos asignados (uno o varios valores, JSON array o separados por coma)"),
    columna: Optional[int] = Form(1, description="Columna del ticket (1: Ticket, 2: Hitos, 3: Tareas, 4: Tareas periódicas)"),
    frecuencia: Optional[str] = Form(None, description="Frecuencia periódica en formato JSON: {\"numero\": 1, \"periodo\": \"Semanas\"}"),
    hp_company_field: Optional[str] = Form(None, description="Campo trampa anti-bot (Honeypot)"),
    registrar_seguimiento: bool = Form(default=False, description="Guardar ticket en cookie de seguimiento local del navegador"),
    files: List[UploadFile] = File(default=[], description="Archivos adjuntos permitidos: imágenes estáticas (PNG, JPEG, WebP, GIF, AVIF, BMP) y documentos (PDF, CSV, XLSX, TXT)"),
    service: TicketService = Depends(),
    gridfs_service: GridFSService = Depends()
):
    frecuencia_obj: Optional[Frecuencia] = None
    if frecuencia:
        try:
            if isinstance(frecuencia, str):
                frecuencia_data = json.loads(frecuencia)
            else:
                frecuencia_data = frecuencia
            frecuencia_obj = Frecuencia.model_validate(frecuencia_data)
        except Exception as e:
            raise BadRequestException(f"Formato de frecuencia inválido: {e}")

    ticket_in = TicketCreate(
        titulo=titulo,
        descripcion=descripcion,
        correo=correo,
        prioridad=prioridad,
        asignar=asignar or [],
        columna=columna or 1,
        frecuencia=frecuencia_obj
    )
    is_anonymous_caller = (
        not request.cookies.get("coopya_auth_token")
        and not request.headers.get("authorization")
    )
    requester_ctx = extract_requester_context(request)
    if requester_ctx.coopya_username:
        ticket_in.coopya_username = requester_ctx.coopya_username
        if not ticket_in.correo and requester_ctx.email:
            ticket_in.correo = requester_ctx.email
    elif (is_anonymous_caller or registrar_seguimiento) and requester_ctx.email and ticket_in.correo and str(ticket_in.correo).strip().lower() != requester_ctx.email:
        raise BadRequestException(
            f"Tenés la sesión vinculada a {requester_ctx.email}. Desvinculá tu historial para enviar un ticket con otro correo."
        )

    if not ticket_in.correo and not ticket_in.coopya_username:
        raise BadRequestException("Ingresá tu email o iniciá sesión con tu cuenta de CoopYa.")

    # Filtrar solo archivos válidos con nombre
    valid_files = [f for f in files if getattr(f, "filename", None)]

    # Extraer IP del cliente
    forwarded_for = request.headers.get("x-forwarded-for")
    client_ip = forwarded_for.split(",")[0].strip() if forwarded_for else (request.headers.get("x-real-ip") or (request.client.host if request.client else "127.0.0.1"))

    created = await service.create_ticket_with_rollback(
        ticket_in=ticket_in,
        files=valid_files if valid_files else None,
        gridfs_service=gridfs_service,
        client_ip=client_ip,
        hp_company_field=hp_company_field
    )

    if registrar_seguimiento or is_anonymous_caller:
        append_ticket_to_requester_cookie(request, response, str(created.id))

    return created

@router.get("/stream", summary="Canal en tiempo real (Server-Sent Events) para nuevos tickets (Admin)")
async def ticket_stream(
    request: Request,
    current_user: User = Depends(get_current_user)
):
    """
    Canal continuo SSE para notificaciones en vivo.
    Requiere autenticación de operador o administrador.
    Emite eventos 'nuevo_ticket' y comentarios keep-alive ': ping' cada 15 segundos.
    """
    last_event_id: Optional[int] = None
    raw_last_id = request.headers.get("last-event-id")
    if raw_last_id:
        try:
            last_event_id = int(raw_last_id.strip())
        except ValueError:
            last_event_id = None

    async def event_generator():
        queue = await sse_manager.subscribe(last_event_id=last_event_id)
        try:
            # Confirmación inicial inmediata para evitar buffering en proxies
            yield ": connected\n\n"

            # Emitir inmediatamente al cliente recien conectado todos los bloqueos activos (solo si accede a Tickets)
            if current_user.can_access_tickets:
                active_locks = ticket_lock_manager.get_active_locks()
                for t_id, lock in active_locks.items():
                    expira_segundos = max(0, int((lock.expira_en - datetime.now(timezone.utc)).total_seconds()))
                    payload = {
                        "ticket_id": str(t_id),
                        "usuario": lock.usuario,
                        "expira_en_segundos": expira_segundos
                    }
                    yield f"event: ticket_bloqueado\ndata: {json.dumps(payload)}\n\n"

            while True:
                if await request.is_disconnected():
                    break
                try:
                    # Esperar evento con timeout de 15 segundos para keep-alive ping
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                    event = item.get("event", "nuevo_ticket")
                    if event in REMINDER_SSE_EVENTS:
                        if not current_user.can_access_reminders:
                            continue
                    elif not current_user.can_access_tickets:
                        continue
                    event_id = item.get("id")
                    data_str = json.dumps(item.get("data", {}))
                    id_line = f"id: {event_id}\n" if event_id is not None else ""
                    yield f"{id_line}event: {event}\ndata: {data_str}\n\n"
                except asyncio.TimeoutError:
                    # Keep-alive ping para evitar que proxies cierren la conexión
                    yield ": ping\n\n"
        finally:
            sse_manager.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )

@router.get("/", response_model=TicketPagedResponse, summary="Listar tickets con filtros y paginacion (Admin)")
async def get_tickets(
    fecha_desde: Optional[str] = Query(None, description="Fecha de inicio (ej: 2026-08-01 o 2026-08-01T14:30:00)"),
    fecha_hasta: Optional[str] = Query(None, description="Fecha fin (ej: 2026-08-31 o 2026-08-31T23:59:59)"),
    estado: Optional[EstadoEnum] = Query(None, description="Filtrar por estado del ticket"),
    prioridad: Optional[PrioridadEnum] = Query(None, description="Filtrar por prioridad"),
    asignar: Optional[str] = Query(None, description="Filtrar por tecnico/usuario asignado (busqueda parcial)"),
    columna: Optional[int] = Query(None, ge=1, le=4, description="Filtrar por columna (1-4)"),
    leido: Optional[bool] = Query(None, description="Filtrar por leido (true/false)"),
    q: Optional[str] = Query(None, description="Busqueda libre por titulo o descripcion"),
    incluir_resueltos: bool = Query(False, description="Incluir tickets resueltos/cerrados. False por defecto (tablero activo)."),
    skip: int = Query(0, ge=0, description="Registros a omitir (offset)"),
    limit: int = Query(50, ge=1, le=200, description="Limite de registros por pagina"),
    service: TicketService = Depends(),
    current_user: User = Depends(require_tickets_access)
):
    """
    Lista tickets activos con soporte completo de filtros y paginacion.
    Requiere autenticación de operador o administrador.
    Por defecto excluye tickets en estado **resuelto** y **cerrado**.
    Para traer el historial de resueltos, enviar `incluir_resueltos=true`.
    """
    filters: dict = {}

    if fecha_desde is not None:
        filters["fecha_desde"] = fecha_desde
    if fecha_hasta is not None:
        filters["fecha_hasta"] = fecha_hasta
    if estado is not None:
        filters["estado"] = estado
    if prioridad is not None:
        filters["prioridad"] = prioridad
    if asignar is not None:
        filters["asignar"] = asignar
    if columna is not None:
        filters["columna"] = columna
    if leido is not None:
        filters["leido"] = leido
    if q is not None:
        filters["q"] = q

    # Si se consulta el historial (incluir_resueltos=True), filtrar solo resueltos y cerrados
    # Si es el tablero activo (incluir_resueltos=False), excluir resueltos y cerrados
    if "estado" not in filters:
        if incluir_resueltos:
            filters["estado"] = ["resuelto", "cerrado"]
        else:
            filters["estado_excluir"] = ["resuelto", "cerrado"]

    return await service.get_tickets_paged(
        filters=filters,
        skip=skip,
        limit=limit,
    )

@router.patch("/{id}/read", response_model=TicketResponse, summary="Marcar ticket como leído")
async def mark_ticket_as_read(
    id: PydanticObjectId,
    service: TicketService = Depends(),
    current_user: User = Depends(require_tickets_access)
):
    return await service.mark_as_read(id)

@router.post("/{id}/bloquear", summary="Bloquear ticket para edición exclusiva (evita colisiones concurrentes)")
async def lock_ticket(
    id: PydanticObjectId,
    payload: LockRequest,
    service: TicketService = Depends(),
    current_user: User = Depends(require_tickets_access)
):
    ticket = await service.get_ticket(id)
    success, lock_info = ticket_lock_manager.acquire_lock(str(id), payload.usuario)
    if not success and lock_info:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"El ticket está siendo editado por {lock_info.usuario}",
            headers={"X-Locked-By": lock_info.usuario}
        )

    # Notificar a todas las pantallas vía SSE
    try:
        await sse_manager.broadcast("ticket_bloqueado", {
            "ticket_id": str(id),
            "identificador": getattr(ticket, "identificador", str(id)),
            "usuario": payload.usuario,
            "expira_en_segundos": ticket_lock_manager.ttl_seconds
        })
    except Exception:
        pass

    return {
        "status": "bloqueado",
        "ticket_id": str(id),
        "usuario": payload.usuario,
        "expira_en_segundos": ticket_lock_manager.ttl_seconds
    }

@router.post("/{id}/desbloquear", summary="Liberar bloqueo de edición de un ticket")
async def unlock_ticket(
    id: PydanticObjectId,
    payload: Optional[UnlockRequest] = None,
    service: TicketService = Depends(),
    current_user: User = Depends(require_tickets_access)
):
    usuario = payload.usuario if payload else None
    ticket_lock_manager.release_lock(str(id), usuario)

    # Notificar a todas las pantallas vía SSE
    try:
        await sse_manager.broadcast("ticket_desbloqueado", {
            "ticket_id": str(id)
        })
    except Exception:
        pass

    return {"status": "desbloqueado", "ticket_id": str(id)}

@router.get("/{id}/bloqueo", summary="Consultar estado de bloqueo de un ticket")
async def get_ticket_lock_status(
    id: PydanticObjectId,
    service: TicketService = Depends(),
    current_user: User = Depends(require_tickets_access)
):
    await service.get_ticket(id)
    lock = ticket_lock_manager.is_locked(str(id))
    if not lock:
        return {"bloqueado": False}
    return {
        "bloqueado": True,
        "usuario": lock.usuario,
        "expira_en": lock.expira_en.isoformat()
    }

@router.get("/{id}", response_model=TicketResponse, summary="Obtener ticket por ID")
async def get_ticket(
    id: PydanticObjectId,
    service: TicketService = Depends(),
    current_user: User = Depends(require_tickets_access)
):
    return await service.get_ticket(id)

@router.patch("/{id}", response_model=TicketResponse, summary="Actualizar ticket por ID (PATCH)")
async def update_ticket(
    id: PydanticObjectId,
    ticket_in: TicketUpdate,
    service: TicketService = Depends(),
    current_user: User = Depends(require_tickets_access)
):
    return await service.update_ticket(id, ticket_in)

@router.post("/{id}/images", response_model=TicketResponse, summary="Adjuntar una o varias imágenes a un ticket mediante GridFS")
async def upload_ticket_images(
    id: PydanticObjectId,
    files: List[UploadFile] = File(..., description="Selecciona archivos permitidos (PNG, JPEG, WebP, GIF, AVIF, BMP, PDF, CSV, XLSX, TXT)"),
    ticket_service: TicketService = Depends(),
    gridfs_service: GridFSService = Depends(),
    current_user: User = Depends(require_tickets_access)
):
    file_ids = await gridfs_service.upload_files(files)
    image_urls = [f"/api/v1/files/{fid}" for fid in file_ids]
    return await ticket_service.add_images_to_ticket(id, image_urls)

@router.delete("/{id}/images/{file_id}", response_model=TicketResponse, summary="Eliminar una imagen específica de un ticket y borrarla de GridFS")
async def delete_ticket_image(
    id: PydanticObjectId,
    file_id: str,
    ticket_service: TicketService = Depends(),
    gridfs_service: GridFSService = Depends(),
    current_user: User = Depends(get_current_admin)
):
    return await ticket_service.remove_image_from_ticket(id, file_id, gridfs_service)

@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT, summary="Eliminar ticket por ID y todas sus fotos asociadas")
async def delete_ticket(
    id: PydanticObjectId,
    service: TicketService = Depends(),
    gridfs_service: GridFSService = Depends(),
    current_user: User = Depends(get_current_admin)
):
    await service.delete_ticket(id, gridfs_service)
