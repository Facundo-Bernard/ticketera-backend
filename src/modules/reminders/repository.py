from typing import List, Optional
from ...repositories.base_repository import BaseRepository
from .model import Holiday, Reminder
from .schemas import HolidayCreate, ReminderCreate, ReminderUpdate


class HolidayRepository(BaseRepository[Holiday, HolidayCreate, HolidayCreate]):
    def __init__(self):
        super().__init__(model=Holiday)

    async def get_all_ordered(self) -> List[Holiday]:
        return await self.model.find_all().sort("fecha").to_list()

    async def get_by_fecha(self, fecha: str) -> Optional[Holiday]:
        return await self.model.find_one(self.model.fecha == fecha)


class ReminderRepository(BaseRepository[Reminder, ReminderCreate, ReminderUpdate]):
    def __init__(self):
        super().__init__(model=Reminder)

    async def get_all_ordered(self) -> List[Reminder]:
        docs = await self.model.find_all().sort("proximo_disparo", "-creado_en").to_list()
        # Alertas activas primero, luego pendientes ordenados por proximo_disparo, luego completados/pausados
        def sort_key(doc: Reminder):
            if doc.estado == "pendiente" and doc.alerta_activa:
                group = 0
            elif doc.estado == "pendiente":
                group = 1
            elif doc.estado == "pausado":
                group = 2
            else:
                group = 3
            ts = doc.proximo_disparo.timestamp() if doc.proximo_disparo else float("inf")
            return (group, ts)

        docs.sort(key=sort_key)
        return docs
