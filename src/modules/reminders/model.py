from datetime import datetime, timezone
from typing import List, Literal, Optional
from beanie import Document, Indexed
from pydantic import BaseModel, Field
from pymongo import ASCENDING, IndexModel


ReminderType = Literal[
    "unico",
    "semanal",
    "mensual_dia",
    "mensual_ultimo_habil",
    "fechas_puntuales",
    "anual",
]
BusinessDayAdjustment = Literal["ninguno", "habil_anterior", "habil_siguiente"]
ReminderStatus = Literal["pendiente", "pausado", "completado"]


class Holiday(Document):
    """Feriado configurable para ajustar recordatorios a días hábiles."""

    fecha: Indexed(str, unique=True)  # YYYY-MM-DD
    nombre: str = Field(..., min_length=2, max_length=120)
    anio: Indexed(int)
    creado_en: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    class Settings:
        name = "holidays"
        indexes = [
            IndexModel([("anio", ASCENDING), ("fecha", ASCENDING)]),
        ]


class ReminderCategory(Document):
    """Categoría configurable en acordeones para organizar recordatorios."""

    nombre: Indexed(str, unique=True)
    color: str = Field(default="#002B5E", pattern=r"^#[0-9a-fA-F]{6}$")
    orden: int = Field(default=0, ge=0)
    visible: bool = Field(default=True)
    creado_en: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    class Settings:
        name = "reminder_categories"
        indexes = [
            IndexModel([("orden", ASCENDING), ("nombre", ASCENDING)]),
        ]


class ReminderRule(BaseModel):
    tipo: ReminderType = "unico"
    fecha_unica: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    dias_semana: List[int] = Field(default_factory=list, description="0=Lunes .. 6=Domingo")
    dia_mes: Optional[int] = Field(None, ge=1, le=31)
    mes: Optional[int] = Field(None, ge=1, le=12)
    fechas_puntuales: List[str] = Field(default_factory=list)
    ajuste_habil: BusinessDayAdjustment = "habil_anterior"
    dias_aviso_previo: List[int] = Field(default_factory=lambda: [0])


class Reminder(Document):
    """Tarea / recordatorio interno configurable para operadores y administradores."""

    titulo: str = Field(..., min_length=2, max_length=150)
    descripcion: str = Field(default="", max_length=2000)
    categoria_id: Optional[str] = Field(default=None, description="ID de ReminderCategory opcional")
    asignados: List[str] = Field(default_factory=list)
    estado: ReminderStatus = "pendiente"
    horario_inicio: str = Field(default="09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    horario_fin: Optional[str] = Field(default="18:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    repetir_cada_minutos: Optional[int] = Field(default=30, ge=5, le=1440)
    regla: ReminderRule = Field(default_factory=ReminderRule)

    fecha_objetivo_actual: Optional[str] = None
    alerta_activa: bool = False
    ciclo_completado_para: Optional[str] = None
    proximo_disparo: Optional[datetime] = None
    ultimo_disparo_en: Optional[datetime] = None
    pospuesto_hasta: Optional[datetime] = None
    ultimo_completado_en: Optional[datetime] = None

    creado_por: str = Field(default="Sistema")
    creado_en: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    actualizado_en: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    class Settings:
        name = "reminders"
        indexes = [
            IndexModel([("estado", ASCENDING), ("proximo_disparo", ASCENDING)]),
            IndexModel([("alerta_activa", ASCENDING), ("estado", ASCENDING)]),
            IndexModel([("categoria_id", ASCENDING)]),
        ]
