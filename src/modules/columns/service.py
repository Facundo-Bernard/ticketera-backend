from typing import Dict, List
from fastapi import Depends, HTTPException, status
from pymongo import ReturnDocument
from ...core.exceptions import BadRequestException, NotFoundException
from ...core.sse_manager import sse_manager
from ...models.ticket_model import Ticket
from .model import BoardColumn
from .repository import ColumnRepository
from .schemas import ColumnCreate, ColumnReorderInput, ColumnResponse, ColumnUpdate

DEFAULT_COLUMNS = [
    {"column_id": 1, "titulo": "TICKET", "color": "#ef4444", "orden": 0, "visible": True, "permite_frecuencia": False},
    {"column_id": 2, "titulo": "HITOS", "color": "#f59e0b", "orden": 1, "visible": True, "permite_frecuencia": False},
    {"column_id": 3, "titulo": "TAREAS", "color": "#3b82f6", "orden": 2, "visible": True, "permite_frecuencia": False},
    {"column_id": 4, "titulo": "TAREAS PERIÓDICAS", "color": "#10b981", "orden": 3, "visible": True, "permite_frecuencia": True},
]


async def seed_default_columns() -> None:
    """Inicializa las 4 columnas base si la colección aún está vacía."""
    existing_count = await BoardColumn.find_all().count()
    if existing_count > 0:
        return

    for item in DEFAULT_COLUMNS:
        await BoardColumn(**item).insert()

    db = BoardColumn.get_pymongo_collection().database
    await db["counters"].update_one(
        {"_id": "column_seq"},
        {"$set": {"seq": len(DEFAULT_COLUMNS)}},
        upsert=True,
    )


class ColumnService:
    def __init__(self, repository: ColumnRepository = Depends()):
        self.repository = repository

    async def _ensure_seeded(self) -> None:
        await seed_default_columns()

    async def _next_column_id(self) -> int:
        db = BoardColumn.get_pymongo_collection().database
        counter_col = db["counters"]

        existing = await counter_col.find_one({"_id": "column_seq"})
        if not existing:
            cols = await self.repository.get_all_ordered()
            max_id = max((c.column_id for c in cols), default=0)
            await counter_col.update_one(
                {"_id": "column_seq"},
                {"$set": {"seq": max_id}},
                upsert=True,
            )

        counter = await counter_col.find_one_and_update(
            {"_id": "column_seq"},
            {"$inc": {"seq": 1}},
            return_document=ReturnDocument.AFTER,
        )
        return int(counter["seq"])

    async def _get_ticket_counts_by_column(self) -> Dict[int, int]:
        pipeline = [{"$group": {"_id": "$columna", "count": {"$sum": 1}}}]
        cursor = await Ticket.get_pymongo_collection().aggregate(pipeline)
        rows = await cursor.to_list(length=None)
        counts: Dict[int, int] = {}
        for row in rows:
            col_id = row.get("_id")
            if isinstance(col_id, int):
                counts[col_id] = int(row.get("count", 0))
        return counts

    def _to_response(self, col: BoardColumn, counts: Dict[int, int]) -> ColumnResponse:
        return ColumnResponse(
            id=col.id,
            column_id=col.column_id,
            titulo=col.titulo,
            color=col.color,
            orden=col.orden,
            visible=col.visible,
            permite_frecuencia=col.permite_frecuencia,
            ticket_count=counts.get(col.column_id, 0),
        )

    async def _broadcast_columns_updated(self) -> None:
        try:
            items = await self.list_columns()
            await sse_manager.broadcast(
                "columnas_actualizadas",
                {"columns": [item.model_dump(mode="json") for item in items]},
            )
        except Exception:
            pass

    async def ensure_column_exists(self, column_id: int) -> BoardColumn:
        await self._ensure_seeded()
        col = await self.repository.get_by_column_id(column_id)
        if not col:
            raise BadRequestException(f"La columna #{column_id} no existe.")
        return col

    async def list_columns(self) -> List[ColumnResponse]:
        await self._ensure_seeded()
        cols = await self.repository.get_all_ordered()
        counts = await self._get_ticket_counts_by_column()
        return [self._to_response(col, counts) for col in cols]

    async def create_column(self, data: ColumnCreate) -> ColumnResponse:
        await self._ensure_seeded()
        cols = await self.repository.get_all_ordered()
        next_order = max((c.orden for c in cols), default=-1) + 1
        new_id = await self._next_column_id()

        col = BoardColumn(
            column_id=new_id,
            titulo=data.titulo,
            color=data.color,
            orden=next_order,
            visible=data.visible,
            permite_frecuencia=data.permite_frecuencia,
        )
        await col.insert()
        await self._broadcast_columns_updated()
        return self._to_response(col, {})

    async def update_column(self, column_id: int, data: ColumnUpdate) -> ColumnResponse:
        await self._ensure_seeded()
        col = await self.repository.get_by_column_id(column_id)
        if not col:
            raise NotFoundException(f"Columna #{column_id} no encontrada.")

        if data.visible is False and col.visible:
            visible_count = await BoardColumn.find(BoardColumn.visible == True).count()  # noqa: E712
            if visible_count <= 1:
                raise BadRequestException("Debe quedar al menos una columna visible en el tablero.")

        if data.titulo is not None:
            col.titulo = data.titulo
        if data.color is not None:
            col.color = data.color
        if data.visible is not None:
            col.visible = data.visible
        if data.permite_frecuencia is not None:
            col.permite_frecuencia = data.permite_frecuencia
        if data.orden is not None:
            col.orden = data.orden

        await col.save()
        await self._broadcast_columns_updated()
        counts = await self._get_ticket_counts_by_column()
        return self._to_response(col, counts)

    async def reorder_columns(self, payload: ColumnReorderInput) -> List[ColumnResponse]:
        await self._ensure_seeded()
        cols = await self.repository.get_all_ordered()
        by_id = {c.column_id: c for c in cols}

        ordered: List[BoardColumn] = []
        seen = set()
        for cid in payload.column_ids:
            if cid in by_id and cid not in seen:
                ordered.append(by_id[cid])
                seen.add(cid)

        for col in cols:
            if col.column_id not in seen:
                ordered.append(col)

        for idx, col in enumerate(ordered):
            if col.orden != idx:
                col.orden = idx
                await col.save()

        await self._broadcast_columns_updated()
        return await self.list_columns()

    async def delete_column(self, column_id: int) -> None:
        await self._ensure_seeded()
        col = await self.repository.get_by_column_id(column_id)
        if not col:
            raise NotFoundException(f"Columna #{column_id} no encontrada.")

        total_cols = await BoardColumn.find_all().count()
        if total_cols <= 1:
            raise BadRequestException("No se puede eliminar la única columna del tablero.")

        if col.visible:
            visible_count = await BoardColumn.find(BoardColumn.visible == True).count()  # noqa: E712
            if visible_count <= 1:
                raise BadRequestException("Debe quedar al menos una columna visible antes de eliminar esta.")

        ticket_count = await Ticket.find(Ticket.columna == column_id).count()
        if ticket_count > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"No se puede eliminar la columna porque tiene {ticket_count} ticket(s) asociado(s).",
            )

        await col.delete()
        await self._broadcast_columns_updated()
