from typing import List, Optional
from beanie import PydanticObjectId
from pydantic import BaseModel, ConfigDict, Field, field_validator


HEX_COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"


class ColumnCreate(BaseModel):
    titulo: str = Field(..., min_length=2, max_length=60, description="Nombre visible de la columna")
    color: str = Field(default="#002B5E", pattern=HEX_COLOR_PATTERN, description="Color hex (#RRGGBB)")
    visible: bool = Field(default=True, description="Si se muestra en la vista principal del tablero")
    permite_frecuencia: bool = Field(default=False, description="Si habilita campos de frecuencia periódica")

    @field_validator("titulo", mode="before")
    @classmethod
    def _strip_titulo(cls, v: str) -> str:
        return str(v).strip()


class ColumnUpdate(BaseModel):
    titulo: Optional[str] = Field(None, min_length=2, max_length=60)
    color: Optional[str] = Field(None, pattern=HEX_COLOR_PATTERN)
    visible: Optional[bool] = None
    permite_frecuencia: Optional[bool] = None
    orden: Optional[int] = Field(None, ge=0)

    @field_validator("titulo", mode="before")
    @classmethod
    def _strip_titulo(cls, v: Optional[str]) -> Optional[str]:
        return str(v).strip() if v is not None else None


class ColumnReorderInput(BaseModel):
    column_ids: List[int] = Field(..., min_length=1, description="Orden deseado de column_id")


class ColumnResponse(BaseModel):
    id: PydanticObjectId
    column_id: int
    titulo: str
    color: str
    orden: int
    visible: bool
    permite_frecuencia: bool
    ticket_count: int = 0

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )
