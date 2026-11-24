import calendar
from datetime import date, datetime, time, timedelta, timezone
from typing import List, Optional, Set, Tuple
from zoneinfo import ZoneInfo
from .model import Reminder, ReminderRule

try:
    AR_TZ = ZoneInfo("America/Argentina/Buenos_Aires")
except Exception:
    AR_TZ = timezone(timedelta(hours=-3))


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_hhmm(value: str, fallback: str = "09:00") -> time:
    raw = (value or fallback).strip()
    parts = raw.split(":")
    try:
        return time(hour=int(parts[0]), minute=int(parts[1]))
    except Exception:
        fb = fallback.split(":")
        return time(hour=int(fb[0]), minute=int(fb[1]))


def combine_ar_to_utc(target_date: date, hhmm: str) -> datetime:
    t = parse_hhmm(hhmm)
    local_dt = datetime.combine(target_date, t, tzinfo=AR_TZ)
    return local_dt.astimezone(timezone.utc)


def is_business_day(day: date, holidays: Set[date]) -> bool:
    return day.weekday() < 5 and day not in holidays


def adjust_for_business_day(
    day: date,
    ajuste: str,
    holidays: Set[date],
) -> date:
    if ajuste == "ninguno":
        return day

    step = -1 if ajuste == "habil_anterior" else 1
    current = day
    for _ in range(30):
        if is_business_day(current, holidays):
            return current
        current = current + timedelta(days=step)
    return day


def _add_months_clamped(year: int, month: int, day_num: int, add_months: int) -> date:
    total_months = (year * 12 + (month - 1)) + add_months
    target_year = total_months // 12
    target_month = (total_months % 12) + 1
    max_day = calendar.monthrange(target_year, target_month)[1]
    return date(target_year, target_month, min(day_num, max_day))


def generate_occurrence_dates(
    regla: ReminderRule,
    today_ar: date,
    holidays: Set[date],
    completed_cycle_date: Optional[date] = None,
) -> List[date]:
    candidates: List[date] = []
    ajuste = regla.ajuste_habil

    if regla.tipo == "unico":
        if regla.fecha_unica:
            try:
                raw_d = date.fromisoformat(regla.fecha_unica)
                candidates.append(adjust_for_business_day(raw_d, ajuste, holidays))
            except ValueError:
                pass

    elif regla.tipo == "fechas_puntuales":
        for raw_str in regla.fechas_puntuales:
            try:
                raw_d = date.fromisoformat(raw_str.strip())
                candidates.append(adjust_for_business_day(raw_d, ajuste, holidays))
            except ValueError:
                continue

    elif regla.tipo == "semanal":
        valid_weekdays = {d for d in regla.dias_semana if 0 <= d <= 6}
        if not valid_weekdays:
            valid_weekdays = {today_ar.weekday()}
        for offset in range(-7, 60):
            d = today_ar + timedelta(days=offset)
            if d.weekday() in valid_weekdays:
                candidates.append(adjust_for_business_day(d, ajuste, holidays))

    elif regla.tipo == "mensual_dia":
        day_num = regla.dia_mes or today_ar.day
        for m_offset in range(-1, 15):
            raw_d = _add_months_clamped(today_ar.year, today_ar.month, day_num, m_offset)
            candidates.append(adjust_for_business_day(raw_d, ajuste, holidays))

    elif regla.tipo == "mensual_ultimo_habil":
        for m_offset in range(-1, 15):
            raw_d = _add_months_clamped(today_ar.year, today_ar.month, 31, m_offset)
            candidates.append(adjust_for_business_day(raw_d, "habil_anterior", holidays))

    elif regla.tipo == "anual":
        month_num = regla.mes or today_ar.month
        day_num = regla.dia_mes or today_ar.day
        for year in (today_ar.year, today_ar.year + 1, today_ar.year + 2):
            max_day = calendar.monthrange(year, month_num)[1]
            raw_d = date(year, month_num, min(day_num, max_day))
            candidates.append(adjust_for_business_day(raw_d, ajuste, holidays))

    unique_sorted = sorted(set(candidates))
    if completed_cycle_date is not None:
        unique_sorted = [d for d in unique_sorted if d > completed_cycle_date]
    return unique_sorted


def _next_intraday_slot(
    now_utc: datetime,
    horario_inicio: str,
    horario_fin: Optional[str],
    interval_minutes: int,
) -> datetime:
    candidate_utc = now_utc + timedelta(minutes=interval_minutes)
    if not horario_fin:
        return candidate_utc

    candidate_ar = candidate_utc.astimezone(AR_TZ)
    end_dt_utc = combine_ar_to_utc(candidate_ar.date(), horario_fin)
    start_today_utc = combine_ar_to_utc(candidate_ar.date(), horario_inicio)

    if candidate_utc < start_today_utc:
        return start_today_utc
    if candidate_utc > end_dt_utc:
        tomorrow_ar = candidate_ar.date() + timedelta(days=1)
        return combine_ar_to_utc(tomorrow_ar, horario_inicio)
    return candidate_utc


def compute_next_schedule(
    reminder: Reminder,
    now_utc: Optional[datetime] = None,
    holidays: Optional[Set[date]] = None,
) -> Tuple[Optional[str], Optional[datetime]]:
    """
    Calcula (fecha_objetivo_actual, proximo_disparo_utc) según regla, feriados,
    avisos previos, ventana horaria y repetición cada X minutos mientras esté activa.
    """
    if reminder.estado != "pendiente":
        return reminder.fecha_objetivo_actual, None

    now = ensure_utc(now_utc or datetime.now(timezone.utc))
    now_ar = now.astimezone(AR_TZ)
    today_ar = now_ar.date()
    holiday_set = holidays or set()

    completed_date: Optional[date] = None
    if reminder.ciclo_completado_para:
        try:
            completed_date = date.fromisoformat(reminder.ciclo_completado_para)
        except ValueError:
            completed_date = None

    occurrences = generate_occurrence_dates(
        reminder.regla,
        today_ar=today_ar,
        holidays=holiday_set,
        completed_cycle_date=completed_date,
    )

    # Buscar ocurrencia vigente hoy/atrasada (solo si aún no fue completada) o próxima futura
    target_d: Optional[date] = None
    for occ in occurrences:
        if occ >= today_ar:
            target_d = occ
            break
        # Si ya venció en días recientes y sigue activa/pendiente (para unico/mensual/anual/puntual)
        if reminder.regla.tipo in ("unico", "mensual_dia", "mensual_ultimo_habil", "anual", "fechas_puntuales"):
            if (today_ar - occ).days <= 7:
                target_d = occ
                break

    if target_d is None:
        return None, None

    target_str = target_d.isoformat()

    # Si fue pospuesta manualmente a una fecha/hora futura
    if reminder.pospuesto_hasta:
        snooze_utc = ensure_utc(reminder.pospuesto_hasta)
        if snooze_utc > now:
            return target_str, snooze_utc

    # Si ya entró en insistencia el día de vencimiento y tiene repetir_cada_minutos
    if reminder.alerta_activa and reminder.repetir_cada_minutos:
        next_slot = _next_intraday_slot(
            now_utc=now,
            horario_inicio=reminder.horario_inicio,
            horario_fin=reminder.horario_fin,
            interval_minutes=reminder.repetir_cada_minutos,
        )
        return target_str, next_slot

    # Calcular disparos por dias_aviso_previo (ej. [2, 0] -> 2 días antes y el mismo día)
    offsets = sorted({max(0, int(d)) for d in (reminder.regla.dias_aviso_previo or [0])}, reverse=True)
    last_fired = ensure_utc(reminder.ultimo_disparo_en) if reminder.ultimo_disparo_en else None

    for offset in offsets:
        notify_date = target_d - timedelta(days=offset)
        fire_utc = combine_ar_to_utc(notify_date, reminder.horario_inicio)
        if last_fired and fire_utc <= last_fired:
            continue
        if notify_date < today_ar and offset > 0:
            # Aviso previo de un día ya pasado: si aún no estamos en target_d, ignorar aviso viejo
            continue
        return target_str, fire_utc

    # Si todos los offsets ya dispararon (ej. repetición desactivada), mantener fecha objetivo sin próximo disparo
    return target_str, None
