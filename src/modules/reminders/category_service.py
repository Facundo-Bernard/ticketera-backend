from datetime import datetime, timezone
import re
from typing import Dict, List, Optional
from beanie import PydanticObjectId
from fastapi import HTTPException, status
from ...core.exceptions import BadRequestException, NotFoundException
from ...core.sse_manager import sse_manager
from .model import Reminder, ReminderCategory
from .schemas import (
    ReminderCategoryCreate,
    ReminderCategoryReorderInput,
    ReminderCategoryResponse,
    ReminderCategoryUpdate,
)


class ReminderCategoryService:
    async def _get_reminder_counts(self) -> Dict[str, int]:
        pipeline = [
            {"$match": {"categoria_id": {"$ne": None}}},
            {"$group": {"_id": "$categoria_id", "count": {"$sum": 1}}},
        ]
        cursor = await Reminder.get_pymongo_collection().aggregate(pipeline)
        rows = await cursor.to_list(length=None)
        return {str(r["_id"]): int(r.get("count", 0)) for r in rows if r.get("_id")}

    def _to_response(self, cat: ReminderCategory, counts: Dict[str, int]) -> ReminderCategoryResponse:
        cat_id_str = str(cat.id)
        return ReminderCategoryResponse(
            id=cat.id,
            nombre=cat.nombre,
            color=cat.color,
            orden=cat.orden,
            visible=cat.visible,
            reminder_count=counts.get(cat_id_str, 0),
            creado_en=cat.creado_en,
        )

    async def _broadcast_updated(self) -> None:
        try:
            await sse_manager.broadcast(
                "categorias_recordatorios_actualizadas",
                {"ts": datetime.now(timezone.utc).isoformat()},
            )
        except Exception:
            pass

    async def ensure_category_exists(self, category_id: Optional[str]) -> Optional[str]:
        if category_id is None:
            return None
        clean = category_id.strip()
        if not clean:
            return None
        try:
            obj_id = PydanticObjectId(clean)
        except Exception:
            raise BadRequestException("ID de categoría inválido.")
        doc = await ReminderCategory.get(obj_id)
        if not doc:
            raise BadRequestException("La categoría seleccionada no existe.")
        return str(doc.id)

    async def list_categories(self) -> List[ReminderCategoryResponse]:
        docs = await ReminderCategory.find_all().sort("orden", "nombre").to_list()
        counts = await self._get_reminder_counts()
        return [self._to_response(doc, counts) for doc in docs]

    async def create_category(self, data: ReminderCategoryCreate) -> ReminderCategoryResponse:
        existing = await ReminderCategory.find_one(
            {"nombre": {"$regex": f"^{re.escape(data.nombre)}$", "$options": "i"}}
        )
        if existing:
            raise BadRequestException(f"Ya existe una categoría llamada '{existing.nombre}'.")

        all_cats = await ReminderCategory.find_all().to_list()
        next_order = max((c.orden for c in all_cats), default=-1) + 1

        doc = ReminderCategory(
            nombre=data.nombre,
            color=data.color,
            orden=next_order,
            visible=data.visible,
            creado_en=datetime.now(timezone.utc),
        )
        await doc.insert()
        await self._broadcast_updated()
        return self._to_response(doc, {})

    async def update_category(
        self,
        category_id: str,
        data: ReminderCategoryUpdate,
    ) -> ReminderCategoryResponse:
        try:
            obj_id = PydanticObjectId(category_id)
        except Exception:
            raise BadRequestException("ID de categoría inválido.")

        doc = await ReminderCategory.get(obj_id)
        if not doc:
            raise NotFoundException("Categoría no encontrada.")

        if data.nombre is not None:
            dup = await ReminderCategory.find_one(
                {
                    "_id": {"$ne": doc.id},
                    "nombre": {"$regex": f"^{re.escape(data.nombre)}$", "$options": "i"},
                }
            )
            if dup:
                raise BadRequestException(f"Ya existe otra categoría llamada '{dup.nombre}'.")
            doc.nombre = data.nombre

        if data.color is not None:
            doc.color = data.color
        if data.visible is not None:
            doc.visible = data.visible
        if data.orden is not None:
            doc.orden = data.orden

        await doc.save()
        await self._broadcast_updated()
        counts = await self._get_reminder_counts()
        return self._to_response(doc, counts)

    async def reorder_categories(
        self,
        payload: ReminderCategoryReorderInput,
    ) -> List[ReminderCategoryResponse]:
        all_cats = await ReminderCategory.find_all().sort("orden", "nombre").to_list()
        by_id = {str(c.id): c for c in all_cats}

        ordered: List[ReminderCategory] = []
        seen = set()
        for cid in payload.category_ids:
            if cid in by_id and cid not in seen:
                ordered.append(by_id[cid])
                seen.add(cid)

        for cat in all_cats:
            if str(cat.id) not in seen:
                ordered.append(cat)

        for idx, cat in enumerate(ordered):
            if cat.orden != idx:
                cat.orden = idx
                await cat.save()

        await self._broadcast_updated()
        return await self.list_categories()

    async def delete_category(self, category_id: str) -> None:
        try:
            obj_id = PydanticObjectId(category_id)
        except Exception:
            raise BadRequestException("ID de categoría inválido.")

        doc = await ReminderCategory.get(obj_id)
        if not doc:
            raise NotFoundException("Categoría no encontrada.")

        reminder_count = await Reminder.find(Reminder.categoria_id == str(doc.id)).count()
        if reminder_count > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"No se puede eliminar la categoría porque tiene {reminder_count} recordatorio(s) asociado(s). Podés ocultarla si no querés verla.",
            )

        await doc.delete()
        await self._broadcast_updated()
