import asyncio
from datetime import date, datetime, timezone
import logging
from typing import Optional, Set
from pymongo import ReturnDocument
from ...core.sse_manager import sse_manager
from ..auth.model import User
from ..notifications import NotificationService
from .model import Holiday, Reminder
from .schedule_utils import AR_TZ, compute_next_schedule, ensure_utc
from .schemas import ReminderResponse

logger = logging.getLogger(__name__)
MAX_SLEEP_SECONDS = 3600 * 12  # Despertar al menos cada 12h como red de seguridad


class ReminderScheduler:
    """
    Motor asíncrono dirigido por eventos (asyncio.Event) que duerme hasta
    el próximo `proximo_disparo` exacto en MongoDB sin hacer polling periódico.
    """

    def __init__(self) -> None:
        self._wake_event: Optional[asyncio.Event] = None
        self._task: Optional[asyncio.Task[None]] = None
        self._stopping: bool = False

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._stopping = False
        self._wake_event = asyncio.Event()
        self._task = asyncio.create_task(self._run_loop())
        logger.info("[Reminders] Scheduler iniciado (modo sleep dinámico por evento)")

    async def stop(self) -> None:
        self._stopping = True
        if self._wake_event is not None:
            self._wake_event.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("[Reminders] Scheduler detenido")

    def notify_change(self) -> None:
        """Despierta inmediatamente el scheduler tras crear/editar/completar/posponer."""
        if self._wake_event is not None:
            self._wake_event.set()

    async def _load_holiday_dates(self) -> Set[date]:
        docs = await Holiday.find_all().to_list()
        result: Set[date] = set()
        for doc in docs:
            try:
                result.add(date.fromisoformat(doc.fecha))
            except ValueError:
                continue
        return result

    async def _get_next_due_timestamp(self) -> Optional[datetime]:
        next_doc = await (
            Reminder.find(
                Reminder.estado == "pendiente",
                Reminder.proximo_disparo != None,  # noqa: E711
            )
            .sort("proximo_disparo")
            .limit(1)
            .first_or_none()
        )
        if not next_doc or not next_doc.proximo_disparo:
            return None
        return ensure_utc(next_doc.proximo_disparo)

    async def _resolve_target_emails(self, asignados: list[str]) -> list[str]:
        if not asignados:
            return []
        active_users = await User.find(User.activo == True).to_list()  # noqa: E712
        by_key: dict[str, str] = {}
        for u in active_users:
            primary_key = u.identity_key
            if u.email:
                email_clean = str(u.email).strip().lower()
                by_key[email_clean] = primary_key
            if u.coopya_username:
                uname_clean = u.coopya_username.strip().lower()
                by_key[uname_clean] = primary_key
                by_key[f"@{uname_clean}"] = primary_key
            name_clean = (u.nombre or "").strip().lower()
            if name_clean:
                by_key[name_clean] = primary_key
                by_key[name_clean.replace(" ", "_")] = primary_key

        resolved: list[str] = []
        seen: set[str] = set()
        for raw in asignados:
            key = str(raw).strip().lower()
            target = by_key.get(key) or (key if "@" in key else None)
            if target and target not in seen:
                seen.add(target)
                resolved.append(target)
        return resolved

    async def _dispatch_notifications(self, reminder: Reminder, is_pre_notice: bool) -> None:
        resp_data = ReminderResponse.model_validate(reminder).model_dump(mode="json")
        try:
            await sse_manager.broadcast(
                "recordatorio_disparado",
                {
                    "reminder": resp_data,
                    "is_pre_notice": is_pre_notice,
                },
            )
        except Exception as exc:
            logger.warning(f"[Reminders] Error enviando SSE: {exc}")

        title_prefix = "Recordatorio próximo" if is_pre_notice else "⏰ Recordatorio pendiente"
        push_body = reminder.descripcion.strip() if reminder.descripcion.strip() else "Requiere atención"
        if reminder.fecha_objetivo_actual and is_pre_notice:
            push_body = f"Para el {reminder.fecha_objetivo_actual} • {push_body}"

        payload = {
            "title": f"{title_prefix}: {reminder.titulo}",
            "body": push_body[:180],
            "url": "/recordatorios",
        }
        try:
            if reminder.asignados:
                target_emails = await self._resolve_target_emails(reminder.asignados)
                for email in target_emails:
                    await NotificationService.broadcast(payload, target_email=email)
            else:
                await NotificationService.broadcast(payload)
        except Exception as exc:
            logger.warning(f"[Reminders] Error enviando Web Push: {exc}")

    async def process_due_reminders(self) -> int:
        """Procesa de forma atómica todos los recordatorios cuyo proximo_disparo <= ahora."""
        now = datetime.now(timezone.utc)
        today_ar = now.astimezone(AR_TZ).date()
        holidays = await self._load_holiday_dates()

        due_docs = await Reminder.find(
            Reminder.estado == "pendiente",
            Reminder.proximo_disparo <= now,
        ).to_list()

        fired_count = 0
        collection = Reminder.get_pymongo_collection()

        for doc in due_docs:
            target_str = doc.fecha_objetivo_actual
            is_pre_notice = False
            if target_str:
                try:
                    target_date = date.fromisoformat(target_str)
                    is_pre_notice = today_ar < target_date
                except ValueError:
                    is_pre_notice = False

            # Clonar en memoria el estado post-disparo para calcular próximo disparo
            doc.ultimo_disparo_en = now
            doc.pospuesto_hasta = None
            if not is_pre_notice:
                doc.alerta_activa = True

            next_target, next_fire = compute_next_schedule(doc, now_utc=now, holidays=holidays)

            claimed = await collection.find_one_and_update(
                {
                    "_id": doc.id,
                    "estado": "pendiente",
                    "proximo_disparo": {"$lte": now},
                },
                {
                    "$set": {
                        "ultimo_disparo_en": now,
                        "pospuesto_hasta": None,
                        "alerta_activa": doc.alerta_activa,
                        "fecha_objetivo_actual": next_target,
                        "proximo_disparo": next_fire,
                        "actualizado_en": now,
                    }
                },
                return_document=ReturnDocument.AFTER,
            )
            if not claimed:
                continue

            doc.fecha_objetivo_actual = next_target
            doc.proximo_disparo = next_fire
            doc.actualizado_en = now
            await self._dispatch_notifications(doc, is_pre_notice=is_pre_notice)
            fired_count += 1

        return fired_count

    async def _run_loop(self) -> None:
        while not self._stopping:
            try:
                await self.process_due_reminders()
                next_due = await self._get_next_due_timestamp()

                if self._wake_event is None:
                    self._wake_event = asyncio.Event()
                self._wake_event.clear()

                if next_due is None:
                    await self._wake_event.wait()
                else:
                    delay = max(0.5, min((next_due - datetime.now(timezone.utc)).total_seconds(), MAX_SLEEP_SECONDS))
                    try:
                        await asyncio.wait_for(self._wake_event.wait(), timeout=delay)
                    except asyncio.TimeoutError:
                        pass
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error(f"[Reminders] Error en loop de scheduler: {exc}")
                await asyncio.sleep(5)


reminder_scheduler = ReminderScheduler()
