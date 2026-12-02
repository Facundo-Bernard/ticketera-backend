from datetime import datetime, timezone
from typing import List, Literal, Optional
from beanie import PydanticObjectId
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_serializer, model_validator


class UserUpdate(BaseModel):
    """
    Esquema para actualizar nombre visible, email opcional, rol o permisos de un usuario.
    """

    nombre: Optional[str] = Field(None, min_length=2, max_length=120)
    email: Optional[EmailStr] = None
    rol: Optional[Literal["admin", "operador"]] = None
    activo: Optional[bool] = None
    acceso_tickets: Optional[bool] = None
    acceso_recordatorios: Optional[bool] = None
    asignable_tickets: Optional[bool] = None
    asignable_recordatorios: Optional[bool] = None


class UserPermissionsUpsert(BaseModel):
    """
    Esquema para asignar o actualizar permisos locales en Ticketera para un usuario de CoopYa Central.
    """

    coopya_user_id: Optional[int] = None
    nombre: Optional[str] = Field(None, min_length=2, max_length=120)
    email: Optional[EmailStr] = None
    rol: Literal["admin", "operador"] = "operador"
    activo: bool = True
    acceso_tickets: bool = True
    acceso_recordatorios: bool = True
    asignable_tickets: bool = True
    asignable_recordatorios: bool = True


class UserLogin(BaseModel):
    """
    Credenciales contra CoopYa Central (acepta 'usuario' o alias 'email').
    """

    usuario: Optional[str] = Field(None, min_length=1, max_length=120)
    email: Optional[str] = Field(None, min_length=1, max_length=120)
    password: str = Field(..., min_length=1, description="Contraseña en CoopYa Central")

    @model_validator(mode="after")
    def _ensure_login_identifier(self) -> "UserLogin":
        raw = (self.usuario or self.email or "").strip()
        if not raw:
            raise ValueError("Ingresá tu usuario de CoopYa.")
        self.usuario = raw
        return self


class UserResponse(BaseModel):
    """
    Esquema de respuesta pública de un usuario en Ticketera.
    """

    id: PydanticObjectId
    coopya_user_id: Optional[int] = None
    coopya_username: Optional[str] = None
    email: Optional[str] = None
    nombre: str
    rol: str
    activo: bool
    acceso_tickets: bool = True
    acceso_recordatorios: bool = True
    asignable_tickets: bool = True
    asignable_recordatorios: bool = True
    fechaCreacion: datetime
    ultimoLogin: Optional[datetime] = None

    @field_serializer("fechaCreacion", "ultimoLogin", when_used="json")
    def serialize_datetime(self, dt: Optional[datetime]) -> Optional[str]:
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat().replace("+00:00", "Z")

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )


class CentralDirectoryUserResponse(BaseModel):
    """
    Usuario obtenido de CoopYa Central cruzado con sus permisos locales en Ticketera.
    """

    coopya_user_id: Optional[int] = None
    coopya_username: str
    mail: Optional[str] = None
    central_activo: bool = True
    central_roles: str = ""
    ultimo_acceso_central: Optional[str] = None
    local_id: Optional[PydanticObjectId] = None
    nombre: str
    rol: str = "operador"
    activo: bool = False
    acceso_tickets: bool = False
    acceso_recordatorios: bool = False
    asignable_tickets: bool = False
    asignable_recordatorios: bool = False
    registrado_en_ticketera: bool = False


class TokenResponse(BaseModel):
    """
    Esquema de respuesta tras autenticación exitosa contra CoopYa Central.
    """

    access_token: str
    token_type: str = "bearer"
    user: UserResponse
