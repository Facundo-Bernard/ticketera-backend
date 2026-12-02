from datetime import datetime, timezone
from typing import List, Optional
from beanie import PydanticObjectId
from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator
from .model import ReminderRule, ReminderStatus


def _serialize_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


class HolidayCreate(BaseModel):
    fecha: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    nombre: str = Field(..., min_length=2, max_length=120)

    @field_validator("nombre", mode="before")
    @classmethod
    def _clean_nombre(cls, v: str) -> str:
        return str(v).strip()


class HolidayResponse(BaseModel):
    id: PydanticObjectId
    fecha: str
    nombre: str
    anio: int
    creado_en: datetime

    @field_serializer("creado_en", when_used="json")
    def serialize_dt(self, dt: Optional[datetime]) -> Optional[str]:
        return _serialize_utc(dt)

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


HEX_COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"


class ReminderCategoryCreate(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=60)
    color: str = Field(default="#002B5E", pattern=HEX_COLOR_PATTERN)
    visible: bool = Field(default=True)

    @field_validator("nombre", mode="before")
    @classmethod
    def _clean_cat_nombre(cls, v: str) -> str:
        return str(v or "").strip()


class ReminderCategoryUpdate(BaseModel):
    nombre: Optional[str] = Field(None, min_length=2, max_length=60)
    color: Optional[str] = Field(None, pattern=HEX_COLOR_PATTERN)
    visible: Optional[bool] = None
    orden: Optional[int] = Field(None, ge=0)

    @field_validator("nombre", mode="before")
    @classmethod
    def _clean_cat_nombre(cls, v: Optional[str]) -> Optional[str]:
        return str(v).strip() if v is not None else None


class ReminderCategoryReorderInput(BaseModel):
    category_ids: List[str] = Field(..., min_length=1)


class ReminderCategoryResponse(BaseModel):
    id: PydanticObjectId
    nombre: str
    color: str
    orden: int
    visible: bool
    reminder_count: int = 0
    creado_en: datetime

    @field_serializer("creado_en", when_used="json")
    def serialize_dt(self, dt: Optional[datetime]) -> Optional[str]:
        return _serialize_utc(dt)

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class ReminderCreate(BaseModel):
    titulo: str = Field(..., min_length=2, max_length=150)
    descripcion: str = Field(default="", max_length=2000)
    categoria_id: Optional[str] = None
    asignados: List[str] = Field(default_factory=list)
    horario_inicio: str = Field(default="09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    horario_fin: Optional[str] = Field(default="18:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    repetir_cada_minutos: Optional[int] = Field(default=30, ge=5, le=1440)
    regla: ReminderRule

    @field_validator("titulo", "descripcion", mode="before")
    @classmethod
    def _clean_text(cls, v: str) -> str:
        return str(v or "").strip()


class ReminderUpdate(BaseModel):
    titulo: Optional[str] = Field(None, min_length=2, max_length=150)
    descripcion: Optional[str] = Field(None, max_length=2000)
    categoria_id: Optional[str] = None
    asignados: Optional[List[str]] = None
    estado: Optional[ReminderStatus] = None
    horario_inicio: Optional[str] = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    horario_fin: Optional[str] = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    repetir_cada_minutos: Optional[int] = Field(None, ge=5, le=1440)
    regla: Optional[ReminderRule] = None


class ReminderSnoozeInput(BaseModel):
    minutes: int = Field(..., ge=5, le=10080, description="Minutos a posponer (5 min a 7 días)")


class ReminderResponse(BaseModel):
    id: PydanticObjectId
    titulo: str
    descripcion: str
    categoria_id: Optional[str] = None
    asignados: List[str]
    estado: ReminderStatus
    horario_inicio: str
    horario_fin: Optional[str] = None
    repetir_cada_minutos: Optional[int] = None
    regla: ReminderRule
    fecha_objetivo_actual: Optional[str] = None
    alerta_activa: bool = False
    ciclo_completado_para: Optional[str] = None
    proximo_disparo: Optional[datetime] = None
    ultimo_disparo_en: Optional[datetime] = None
    pospuesto_hasta: Optional[datetime] = None
    ultimo_completado_en: Optional[datetime] = None
    creado_por: str
    creado_en: datetime
    actualizado_en: datetime

    @field_serializer(
        "proximo_disparo",
        "ultimo_disparo_en",
        "pospuesto_hasta",
        "ultimo_completado_en",
        "creado_en",
        "actualizado_en",
        when_used="json",
    )
    def serialize_dts(self, dt: Optional[datetime]) -> Optional[str]:
        return _serialize_utc(dt)

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
