from typing import List, Optional
from pydantic import BaseModel
from ...repositories.base_repository import BaseRepository
from .model import User


class UserRepository(BaseRepository[User, BaseModel, BaseModel]):
    """
    Repositorio de persistencia para la entidad User.
    """

    def __init__(self):
        super().__init__(model=User)

    async def get_by_coopya_username(self, username: str) -> Optional[User]:
        clean = (username or "").strip().lower()
        if not clean:
            return None
        return await self.model.find_one(self.model.coopya_username == clean)

    async def get_by_email(self, email: str) -> Optional[User]:
        clean = (email or "").strip().lower()
        if not clean:
            return None
        return await self.model.find_one(self.model.email == clean)

    async def get_by_identifier(self, identifier: str) -> Optional[User]:
        clean = (identifier or "").strip().lower()
        if not clean:
            return None
        user = await self.get_by_coopya_username(clean)
        if user:
            return user
        if "@" in clean:
            return await self.get_by_email(clean)
        return None

    async def list_all_ordered(self) -> List[User]:
        """Retorna todos los usuarios ordenados por fecha de creación descendente."""
        return await self.model.find_all().sort("-fechaCreacion").to_list()
