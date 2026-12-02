from datetime import date, datetime, timezone
from typing import List, Literal, Optional
from beanie import PydanticObjectId
from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator
from ...modules.reminders.model import BusinessDayAdjustment
from ...modules.reminders.schemas import HEX_COLOR_PATTERN, ReminderResponse

HHMM_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"


def _serialize_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def _clean_keywords(raw: List[str]) -> List[str]:
    seen = set()
    cleaned: List[str] = []
    for item in raw or []:
        token = str(item).strip().lower()
        if token and token not in seen:
            seen.add(token)
            cleaned.append(token)
    return cleaned


def _clean_pre_notice(raw: List[int]) -> List[int]:
    vals = sorted({int(x) for x in (raw or [0]) if 0 <= int(x) <= 60}, reverse=True)
    return vals or [0]


class ReminderTemplateCreate(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=80)
    categoria_id: Optional[str] = None
    color: str = Field(default="#3b82f6", pattern=HEX_COLOR_PATTERN)
    horario_inicio: str = Field(default="09:00", pattern=HHMM_PATTERN)
    horario_fin: Optional[str] = Field(default="18:00", pattern=HHMM_PATTERN)
    repetir_cada_minutos: Optional[int] = Field(default=30, ge=5, le=1440)
    ajuste_habil: BusinessDayAdjustment = "habil_anterior"
    dias_aviso_previo: List[int] = Field(default_factory=lambda: [0])
    asignados: List[str] = Field(default_factory=list)
    palabras_clave: List[str] = Field(default_factory=list)

    @field_validator("nombre", mode="before")
    @classmethod
    def _clean_nombre(cls, v: str) -> str:
        return str(v or "").strip()

    @field_validator("dias_aviso_previo")
    @classmethod
    def _validate_pre_notice(cls, v: List[int]) -> List[int]:
        return _clean_pre_notice(v)

    @field_validator("palabras_clave")
    @classmethod
    def _validate_keywords(cls, v: List[str]) -> List[str]:
        return _clean_keywords(v)


class ReminderTemplateUpdate(BaseModel):
    nombre: Optional[str] = Field(None, min_length=2, max_length=80)
    categoria_id: Optional[str] = None
    color: Optional[str] = Field(None, pattern=HEX_COLOR_PATTERN)
    horario_inicio: Optional[str] = Field(None, pattern=HHMM_PATTERN)
    horario_fin: Optional[str] = Field(None, pattern=HHMM_PATTERN)
    repetir_cada_minutos: Optional[int] = Field(None, ge=5, le=1440)
    ajuste_habil: Optional[BusinessDayAdjustment] = None
    dias_aviso_previo: Optional[List[int]] = None
    asignados: Optional[List[str]] = None
    palabras_clave: Optional[List[str]] = None
    orden: Optional[int] = Field(None, ge=0)

    @field_validator("nombre", mode="before")
    @classmethod
    def _clean_nombre(cls, v: Optional[str]) -> Optional[str]:
        return str(v).strip() if v is not None else None

    @field_validator("dias_aviso_previo")
    @classmethod
    def _validate_pre_notice(cls, v: Optional[List[int]]) -> Optional[List[int]]:
        return _clean_pre_notice(v) if v is not None else None

    @field_validator("palabras_clave")
    @classmethod
    def _validate_keywords(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        return _clean_keywords(v) if v is not None else None


class ReminderTemplateResponse(BaseModel):
    id: PydanticObjectId
    nombre: str
    categoria_id: Optional[str] = None
    color: str
    horario_inicio: str
    horario_fin: Optional[str] = None
    repetir_cada_minutos: Optional[int] = None
    ajuste_habil: BusinessDayAdjustment
    dias_aviso_previo: List[int]
    asignados: List[str]
    palabras_clave: List[str]
    orden: int
    creado_en: datetime

    @field_serializer("creado_en", when_used="json")
    def serialize_dt(self, dt: Optional[datetime]) -> Optional[str]:
        return _serialize_utc(dt)

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


ImportDateColumn = Literal["tope", "impacto", "cobro"]


class CalendarImportPreviewRow(BaseModel):
    row_index: int
    producto: str = ""
    ente: str = ""
    titulo: str
    descripcion: str = ""
    fecha_original: Optional[str] = None
    fecha_final: Optional[str] = None
    fecha_ajustada: bool = False
    fecha_cobro: Optional[str] = None
    fecha_impacto: Optional[str] = None
    fecha_tope: Optional[str] = None
    template_id: Optional[str] = None
    template_nombre: Optional[str] = None
    categoria_id: Optional[str] = None
    horario_inicio: str = "09:00"
    horario_fin: Optional[str] = "18:00"
    repetir_cada_minutos: Optional[int] = 30
    ajuste_habil: BusinessDayAdjustment = "habil_anterior"
    dias_aviso_previo: List[int] = Field(default_factory=lambda: [0])
    asignados: List[str] = Field(default_factory=list)
    is_duplicate: bool = False
    error: Optional[str] = None


class CalendarImportPreviewResponse(BaseModel):
    rows: List[CalendarImportPreviewRow]
    valid_count: int
    duplicate_count: int
    error_count: int


class CalendarImportCommitItem(BaseModel):
    titulo: str = Field(..., min_length=2, max_length=150)
    descripcion: str = Field(default="", max_length=2000)
    fecha: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    categoria_id: Optional[str] = None
    asignados: List[str] = Field(default_factory=list)
    horario_inicio: str = Field(default="09:00", pattern=HHMM_PATTERN)
    horario_fin: Optional[str] = Field(default="18:00", pattern=HHMM_PATTERN)
    repetir_cada_minutos: Optional[int] = Field(default=30, ge=5, le=1440)
    ajuste_habil: BusinessDayAdjustment = "habil_anterior"
    dias_aviso_previo: List[int] = Field(default_factory=lambda: [0])

    @field_validator("fecha")
    @classmethod
    def _validate_iso_date(cls, v: str) -> str:
        date.fromisoformat(v)
        return v

    @field_validator("dias_aviso_previo")
    @classmethod
    def _validate_pre_notice(cls, v: List[int]) -> List[int]:
        return _clean_pre_notice(v)


class CalendarImportCommitRequest(BaseModel):
    items: List[CalendarImportCommitItem] = Field(..., min_length=1, max_length=500)
    skip_duplicates: bool = True


class CalendarImportCommitResponse(BaseModel):
    created_count: int
    skipped_duplicates: int
    created: List[ReminderResponse]


class CalendarMoveDateRequest(BaseModel):
    target_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")

    @field_validator("target_date")
    @classmethod
    def _validate_target_date(cls, v: str) -> str:
        date.fromisoformat(v)
        return v
