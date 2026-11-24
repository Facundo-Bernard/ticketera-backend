from typing import List, Optional
from ...repositories.base_repository import BaseRepository
from .model import BoardColumn
from .schemas import ColumnCreate, ColumnUpdate


class ColumnRepository(BaseRepository[BoardColumn, ColumnCreate, ColumnUpdate]):
    def __init__(self):
        super().__init__(model=BoardColumn)

    async def get_all_ordered(self) -> List[BoardColumn]:
        return await self.model.find_all().sort("orden", "column_id").to_list()

    async def get_by_column_id(self, column_id: int) -> Optional[BoardColumn]:
        return await self.model.find_one(self.model.column_id == column_id)
