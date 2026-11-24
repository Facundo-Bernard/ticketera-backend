from beanie import Document, Indexed
from pydantic import Field
from pymongo import ASCENDING, IndexModel


class BoardColumn(Document):
    """Columna configurable del tablero Kanban."""

    column_id: Indexed(int, unique=True)
    titulo: str = Field(..., min_length=2, max_length=60)
    color: str = Field(default="#002B5E", pattern=r"^#[0-9a-fA-F]{6}$")
    orden: int = Field(default=0, ge=0)
    visible: bool = Field(default=True)
    permite_frecuencia: bool = Field(default=False)

    class Settings:
        name = "board_columns"
        indexes = [
            IndexModel([("orden", ASCENDING), ("column_id", ASCENDING)]),
        ]
