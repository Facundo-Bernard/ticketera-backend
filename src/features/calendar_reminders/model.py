from datetime import datetime, timezone
from typing import List, Optional
from beanie import Document
from pydantic import Field
from pymongo import ASCENDING
from ...modules.reminders.model import BusinessDayAdjustment


class ReminderTemplate(Document):
    """
    Plantilla / Tag reutilizable para carga rápida en el calendario y
    matcheo automático de filas al importar desde Excel/CSV.
    """

    nombre: str = Field(..., min_length=2, max_length=80)
    categoria_id: Optional[str] = None
    color: str = Field(default="#3b82f6", min_length=4, max_length=20)
    horario_inicio: str = Field(default="09:00")
    horario_fin: Optional[str] = Field(default="18:00")
    repetir_cada_minutos: Optional[int] = Field(default=30, ge=5, le=1440)
    ajuste_habil: BusinessDayAdjustment = "habil_anterior"
    dias_aviso_previo: List[int] = Field(default_factory=lambda: [0])
    asignados: List[str] = Field(default_factory=list)
    palabras_clave: List[str] = Field(default_factory=list)
    orden: int = Field(default=0, ge=0)
    creado_en: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    class Settings:
        name = "reminder_templates"
        indexes = [
            [("orden", ASCENDING)],
        ]
