from datetime import datetime, timezone
from typing import Optional
from beanie import Document
from pydantic import EmailStr, Field
from pymongo import ASCENDING, IndexModel


class User(Document):
    """
    Documento Beanie para la colección 'usuarios'.
    Almacena la identidad vinculada a CoopYa Central y los permisos internos en Ticketera.
    """

    coopya_user_id: Optional[int] = Field(
        default=None,
        description="ID numérico del usuario en CoopYa Central",
    )
    coopya_username: Optional[str] = Field(
        default=None,
        description="Nombre de usuario único en CoopYa Central (en minúsculas)",
    )
    email: Optional[EmailStr] = Field(
        default=None,
        description="Correo opcional sincronizado o de contacto",
    )
    nombre: str = Field(..., min_length=2, max_length=120)
    hashed_password: Optional[str] = Field(
        default=None,
        description="[DEPRECADO] Solo retrocompatibilidad; autenticación delegada a CoopYa Central",
    )
    rol: str = Field(default="operador", description="Rol del usuario ('admin', 'operador')")
    activo: bool = Field(default=True, description="Indica si el usuario tiene acceso al panel de Ticketera")
    acceso_tickets: bool = Field(default=True, description="Permite acceder al módulo de Tickets")
    acceso_recordatorios: bool = Field(default=True, description="Permite acceder al módulo de Recordatorios y Calendario")
    asignable_tickets: bool = Field(default=True, description="Permite que el operador aparezca como asignable en Tickets")
    asignable_recordatorios: bool = Field(default=True, description="Permite que el operador aparezca como asignable en Recordatorios y Calendario")
    fechaCreacion: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    ultimoLogin: Optional[datetime] = None

    @property
    def can_access_tickets(self) -> bool:
        return self.rol == "admin" or bool(self.acceso_tickets)

    @property
    def can_access_reminders(self) -> bool:
        return self.rol == "admin" or bool(self.acceso_recordatorios)

    @property
    def identity_key(self) -> str:
        if self.coopya_username:
            return self.coopya_username.strip().lower()
        if self.email:
            return str(self.email).strip().lower()
        return str(self.id or "")

    class Settings:
        name = "usuarios"
        indexes = [
            IndexModel(
                [("coopya_username", ASCENDING)],
                unique=True,
                partialFilterExpression={"coopya_username": {"$type": "string"}},
            ),
            IndexModel(
                [("email", ASCENDING)],
                unique=True,
                partialFilterExpression={"email": {"$type": "string"}},
            ),
            IndexModel([("rol", ASCENDING)]),
        ]
