from typing import List
from fastapi import APIRouter, Depends, Response, status
from ..auth import User, get_current_admin, require_tickets_access
from .schemas import ColumnCreate, ColumnReorderInput, ColumnResponse, ColumnUpdate
from .service import ColumnService

router = APIRouter(prefix="/columns", tags=["Board Columns"])


@router.get(
    "/",
    response_model=List[ColumnResponse],
    summary="Listar columnas configuradas del tablero (Operador / Admin)",
)
async def list_columns(
    service: ColumnService = Depends(),
    current_user: User = Depends(require_tickets_access),
):
    return await service.list_columns()


@router.post(
    "/",
    response_model=ColumnResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear una nueva columna (Solo Admin)",
)
async def create_column(
    payload: ColumnCreate,
    service: ColumnService = Depends(),
    current_admin: User = Depends(get_current_admin),
):
    return await service.create_column(payload)


@router.patch(
    "/reorder",
    response_model=List[ColumnResponse],
    summary="Reordenar columnas del tablero (Solo Admin)",
)
async def reorder_columns(
    payload: ColumnReorderInput,
    service: ColumnService = Depends(),
    current_admin: User = Depends(get_current_admin),
):
    return await service.reorder_columns(payload)


@router.patch(
    "/{column_id}",
    response_model=ColumnResponse,
    summary="Actualizar configuración de una columna (Solo Admin)",
)
async def update_column(
    column_id: int,
    payload: ColumnUpdate,
    service: ColumnService = Depends(),
    current_admin: User = Depends(get_current_admin),
):
    return await service.update_column(column_id, payload)


@router.delete(
    "/{column_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar columna sin tickets asociados (Solo Admin)",
)
async def delete_column(
    column_id: int,
    service: ColumnService = Depends(),
    current_admin: User = Depends(get_current_admin),
):
    await service.delete_column(column_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
