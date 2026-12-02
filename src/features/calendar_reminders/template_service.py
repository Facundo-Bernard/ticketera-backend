from datetime import datetime, timezone
from typing import List, Optional
from beanie import PydanticObjectId
from fastapi import Depends
from ...core.exceptions import BadRequestException, NotFoundException
from ...core.sse_manager import sse_manager
from ...modules.reminders.category_service import ReminderCategoryService
from .model import ReminderTemplate
from .schemas import (
    ReminderTemplateCreate,
    ReminderTemplateResponse,
    ReminderTemplateUpdate,
)


class ReminderTemplateService:
    def __init__(self, category_service: ReminderCategoryService = Depends()):
        self.category_service = category_service

    async def _broadcast_updated(self) -> None:
        try:
            await sse_manager.broadcast(
                "plantillas_recordatorios_actualizadas",
                {"ts": datetime.now(timezone.utc).isoformat()},
            )
        except Exception:
            pass

    async def list_templates(self) -> List[ReminderTemplateResponse]:
        docs = await ReminderTemplate.find_all().sort("+orden", "+creado_en").to_list()
        return [ReminderTemplateResponse.model_validate(d) for d in docs]

    async def get_all_models(self) -> List[ReminderTemplate]:
        return await ReminderTemplate.find_all().sort("+orden", "+creado_en").to_list()

    async def create_template(self, data: ReminderTemplateCreate) -> ReminderTemplateResponse:
        resolved_cat = await self.category_service.ensure_category_exists(data.categoria_id)
        existing = await ReminderTemplate.find_all().to_list()
        next_order = max((d.orden for d in existing), default=-1) + 1

        doc = ReminderTemplate(
            nombre=data.nombre,
            categoria_id=resolved_cat,
            color=data.color,
            horario_inicio=data.horario_inicio,
            horario_fin=data.horario_fin,
            repetir_cada_minutos=data.repetir_cada_minutos,
            ajuste_habil=data.ajuste_habil,
            dias_aviso_previo=data.dias_aviso_previo,
            asignados=[a.strip() for a in data.asignados if a and a.strip()],
            palabras_clave=data.palabras_clave,
            orden=next_order,
        )
        await doc.insert()
        await self._broadcast_updated()
        return ReminderTemplateResponse.model_validate(doc)

    async def update_template(
        self,
        template_id: str,
        data: ReminderTemplateUpdate,
    ) -> ReminderTemplateResponse:
        try:
            obj_id = PydanticObjectId(template_id)
        except Exception:
            raise BadRequestException("ID de plantilla inválido.")

        doc = await ReminderTemplate.get(obj_id)
        if not doc:
            raise NotFoundException("Plantilla de recordatorio no encontrada.")

        if data.nombre is not None:
            doc.nombre = data.nombre
        if "categoria_id" in data.model_fields_set:
            doc.categoria_id = await self.category_service.ensure_category_exists(data.categoria_id)
        if data.color is not None:
            doc.color = data.color
        if data.horario_inicio is not None:
            doc.horario_inicio = data.horario_inicio
        if "horario_fin" in data.model_fields_set:
            doc.horario_fin = data.horario_fin
        if "repetir_cada_minutos" in data.model_fields_set:
            doc.repetir_cada_minutos = data.repetir_cada_minutos
        if data.ajuste_habil is not None:
            doc.ajuste_habil = data.ajuste_habil
        if data.dias_aviso_previo is not None:
            doc.dias_aviso_previo = data.dias_aviso_previo
        if data.asignados is not None:
            doc.asignados = [a.strip() for a in data.asignados if a and a.strip()]
        if data.palabras_clave is not None:
            doc.palabras_clave = data.palabras_clave
        if data.orden is not None:
            doc.orden = data.orden

        await doc.save()
        await self._broadcast_updated()
        return ReminderTemplateResponse.model_validate(doc)

    async def delete_template(self, template_id: str) -> None:
        try:
            obj_id = PydanticObjectId(template_id)
        except Exception:
            raise BadRequestException("ID de plantilla inválido.")

        doc = await ReminderTemplate.get(obj_id)
        if not doc:
            raise NotFoundException("Plantilla de recordatorio no encontrada.")

        await doc.delete()
        await self._broadcast_updated()

    @staticmethod
    def match_template(
        templates: List[ReminderTemplate],
        search_text: str,
        fallback_template_id: Optional[str] = None,
    ) -> Optional[ReminderTemplate]:
        lowered = (search_text or "").lower()
        for tpl in templates:
            for kw in tpl.palabras_clave:
                if kw and kw in lowered:
                    return tpl
        if fallback_template_id:
            for tpl in templates:
                if str(tpl.id) == fallback_template_id:
                    return tpl
        return None
