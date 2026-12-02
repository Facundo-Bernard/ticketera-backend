from datetime import date, datetime, timezone
from typing import List, Optional, Set, Tuple
from beanie import PydanticObjectId
from fastapi import Depends
from ...core.exceptions import BadRequestException, NotFoundException
from ...core.sse_manager import sse_manager
from ...modules.reminders.category_service import ReminderCategoryService
from ...modules.reminders.model import Reminder, ReminderRule
from ...modules.reminders.repository import HolidayRepository, ReminderRepository
from ...modules.reminders.schedule_utils import adjust_for_business_day, compute_next_schedule
from ...modules.reminders.scheduler import reminder_scheduler
from ...modules.reminders.schemas import ReminderResponse
from .excel_parser import (
    extract_calendar_entries,
    parse_pasted_text,
    parse_spreadsheet_bytes,
)
from .schemas import (
    CalendarImportCommitRequest,
    CalendarImportCommitResponse,
    CalendarImportPreviewResponse,
    CalendarImportPreviewRow,
    ImportDateColumn,
)
from .template_service import ReminderTemplateService


class CalendarImportService:
    def __init__(
        self,
        reminder_repo: ReminderRepository = Depends(),
        holiday_repo: HolidayRepository = Depends(),
        category_service: ReminderCategoryService = Depends(),
        template_service: ReminderTemplateService = Depends(),
    ):
        self.reminder_repo = reminder_repo
        self.holiday_repo = holiday_repo
        self.category_service = category_service
        self.template_service = template_service

    async def _get_holiday_set(self) -> Set[date]:
        docs = await self.holiday_repo.get_all_ordered()
        res: Set[date] = set()
        for d in docs:
            try:
                res.add(date.fromisoformat(d.fecha))
            except ValueError:
                continue
        return res

    async def _get_existing_keys(self) -> Set[Tuple[str, str]]:
        docs = await self.reminder_repo.get_all_ordered()
        keys: Set[Tuple[str, str]] = set()
        for d in docs:
            if d.estado == "pendiente" and d.fecha_objetivo_actual:
                keys.add((d.titulo.strip().lower(), d.fecha_objetivo_actual))
            if d.estado == "pendiente" and d.regla.tipo == "unico" and d.regla.fecha_unica:
                keys.add((d.titulo.strip().lower(), d.regla.fecha_unica))
        return keys

    async def preview_import(
        self,
        *,
        file_bytes: Optional[bytes] = None,
        filename: Optional[str] = None,
        pasted_text: Optional[str] = None,
        date_column: ImportDateColumn = "tope",
        default_template_id: Optional[str] = None,
    ) -> CalendarImportPreviewResponse:
        if file_bytes:
            raw_rows = parse_spreadsheet_bytes(file_bytes, filename or "calendario.xlsx")
        elif pasted_text and pasted_text.strip():
            raw_rows = parse_pasted_text(pasted_text)
        else:
            raise BadRequestException("Subí un archivo Excel/CSV o pegá una tabla para previsualizar.")

        entries = extract_calendar_entries(raw_rows, date_column=date_column)
        templates = await self.template_service.get_all_models()
        holidays = await self._get_holiday_set()
        existing_keys = await self._get_existing_keys()

        preview_rows: List[CalendarImportPreviewRow] = []
        valid_count = 0
        duplicate_count = 0
        error_count = 0

        for entry in entries:
            matched = ReminderTemplateService.match_template(
                templates,
                search_text=f"{entry.producto} {entry.ente} {entry.titulo}",
                fallback_template_id=default_template_id,
            )

            horario_inicio = matched.horario_inicio if matched else "09:00"
            horario_fin = matched.horario_fin if matched else "18:00"
            repetir_min = matched.repetir_cada_minutos if matched else 30
            ajuste_habil = matched.ajuste_habil if matched else "habil_anterior"
            dias_aviso = list(matched.dias_aviso_previo) if matched else [0]
            asignados = list(matched.asignados) if matched else []
            categoria_id = matched.categoria_id if matched else None

            fecha_final: Optional[str] = None
            fecha_ajustada = False
            is_duplicate = False

            if entry.fecha_target_iso and not entry.error:
                raw_dt = date.fromisoformat(entry.fecha_target_iso)
                adjusted_dt = adjust_for_business_day(raw_dt, ajuste_habil, holidays)
                fecha_final = adjusted_dt.isoformat()
                fecha_ajustada = adjusted_dt != raw_dt
                is_duplicate = (entry.titulo.strip().lower(), fecha_final) in existing_keys or (
                    entry.titulo.strip().lower(),
                    entry.fecha_target_iso,
                ) in existing_keys

            if entry.error:
                error_count += 1
            else:
                valid_count += 1
                if is_duplicate:
                    duplicate_count += 1

            preview_rows.append(
                CalendarImportPreviewRow(
                    row_index=entry.row_index,
                    producto=entry.producto,
                    ente=entry.ente,
                    titulo=entry.titulo,
                    descripcion=entry.descripcion,
                    fecha_original=entry.fecha_target_iso,
                    fecha_final=fecha_final,
                    fecha_ajustada=fecha_ajustada,
                    fecha_cobro=entry.fecha_cobro_display,
                    fecha_impacto=entry.fecha_impacto_display,
                    fecha_tope=entry.fecha_tope_display,
                    template_id=str(matched.id) if matched else None,
                    template_nombre=matched.nombre if matched else None,
                    categoria_id=categoria_id,
                    horario_inicio=horario_inicio,
                    horario_fin=horario_fin,
                    repetir_cada_minutos=repetir_min,
                    ajuste_habil=ajuste_habil,
                    dias_aviso_previo=dias_aviso,
                    asignados=asignados,
                    is_duplicate=is_duplicate,
                    error=entry.error,
                )
            )

        return CalendarImportPreviewResponse(
            rows=preview_rows,
            valid_count=valid_count,
            duplicate_count=duplicate_count,
            error_count=error_count,
        )

    async def commit_import(
        self,
        payload: CalendarImportCommitRequest,
        creator_email: str,
    ) -> CalendarImportCommitResponse:
        now = datetime.now(timezone.utc)
        holidays = await self._get_holiday_set()
        existing_keys = await self._get_existing_keys()

        created_docs: List[Reminder] = []
        skipped_duplicates = 0

        for item in payload.items:
            clean_title = item.titulo.strip()
            raw_dt = date.fromisoformat(item.fecha)
            adjusted_iso = adjust_for_business_day(raw_dt, item.ajuste_habil, holidays).isoformat()
            dedup_key = (clean_title.lower(), adjusted_iso)
            raw_key = (clean_title.lower(), item.fecha)

            if payload.skip_duplicates and (dedup_key in existing_keys or raw_key in existing_keys):
                skipped_duplicates += 1
                continue

            resolved_cat = await self.category_service.ensure_category_exists(item.categoria_id)
            doc = Reminder(
                titulo=clean_title,
                descripcion=item.descripcion.strip(),
                categoria_id=resolved_cat,
                asignados=[a.strip() for a in item.asignados if a and a.strip()],
                estado="pendiente",
                horario_inicio=item.horario_inicio,
                horario_fin=item.horario_fin,
                repetir_cada_minutos=item.repetir_cada_minutos,
                regla=ReminderRule(
                    tipo="unico",
                    fecha_unica=item.fecha,
                    ajuste_habil=item.ajuste_habil,
                    dias_aviso_previo=item.dias_aviso_previo,
                ),
                creado_por=creator_email.strip().lower(),
                creado_en=now,
                actualizado_en=now,
            )
            next_target, next_fire = compute_next_schedule(doc, now_utc=now, holidays=holidays)
            doc.fecha_objetivo_actual = next_target
            doc.proximo_disparo = next_fire
            await doc.insert()
            created_docs.append(doc)
            existing_keys.add(dedup_key)
            existing_keys.add(raw_key)

        if created_docs:
            reminder_scheduler.notify_change()
            try:
                await sse_manager.broadcast(
                    "recordatorios_actualizados",
                    {"ts": datetime.now(timezone.utc).isoformat()},
                )
            except Exception:
                pass

        return CalendarImportCommitResponse(
            created_count=len(created_docs),
            skipped_duplicates=skipped_duplicates,
            created=[ReminderResponse.model_validate(d) for d in created_docs],
        )

    async def move_reminder_date(self, reminder_id: str, target_date: str) -> ReminderResponse:
        try:
            obj_id = PydanticObjectId(reminder_id)
        except Exception:
            raise BadRequestException("ID de recordatorio inválido.")

        doc = await self.reminder_repo.get(obj_id)
        if not doc:
            raise NotFoundException("Recordatorio no encontrado.")

        if doc.regla.tipo == "unico":
            doc.regla.fecha_unica = target_date
        elif doc.regla.tipo == "fechas_puntuales":
            current_target = doc.fecha_objetivo_actual
            updated = [f for f in doc.regla.fechas_puntuales if f != current_target]
            if target_date not in updated:
                updated.append(target_date)
            doc.regla.fechas_puntuales = sorted(updated)
        else:
            raise BadRequestException(
                "Solo se pueden mover directamente en el calendario recordatorios de fecha única o fechas puntuales. Editá su regla para cambiar la recurrencia."
            )

        now = datetime.now(timezone.utc)
        doc.alerta_activa = False
        doc.pospuesto_hasta = None
        doc.ciclo_completado_para = None
        doc.ultimo_disparo_en = None
        if doc.estado == "completado":
            doc.estado = "pendiente"

        holidays = await self._get_holiday_set()
        next_target, next_fire = compute_next_schedule(doc, now_utc=now, holidays=holidays)
        doc.fecha_objetivo_actual = next_target
        doc.proximo_disparo = next_fire
        doc.actualizado_en = now
        await doc.save()

        reminder_scheduler.notify_change()
        try:
            await sse_manager.broadcast(
                "recordatorios_actualizados",
                {"ts": datetime.now(timezone.utc).isoformat()},
            )
        except Exception:
            pass

        return ReminderResponse.model_validate(doc)
