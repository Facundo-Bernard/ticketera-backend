from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple
from beanie import PydanticObjectId
from fastapi import Depends
from ...config.settings import settings
from ...core.exceptions import (
    BadRequestException,
    ForbiddenException,
    NotFoundException,
    UnauthorizedException,
)
from .coopya_client import CoopyaCentralClient, CoopyaCentralUser
from .model import User
from .repository import UserRepository
from .schemas import (
    CentralDirectoryUserResponse,
    TokenResponse,
    UserLogin,
    UserPermissionsUpsert,
    UserResponse,
    UserUpdate,
)
from .security import create_access_token


def _bootstrap_admin_set() -> set[str]:
    return {
        u.strip().lower()
        for u in (settings.COOPYA_BOOTSTRAP_ADMINS or [])
        if u and u.strip()
    }


def _display_name_for_central(central: CoopyaCentralUser) -> str:
    if central.mail and "@" in central.mail:
        prefix = central.mail.split("@")[0].replace(".", " ").strip()
        if len(prefix) >= 2:
            return prefix.title()
    return central.usuario


class AuthService:
    """
    Servicio de autenticación delegada contra CoopYa Central y gestión local de permisos.
    """

    def __init__(
        self,
        repository: UserRepository = Depends(),
        coopya_client: CoopyaCentralClient = Depends(),
    ):
        self.repository = repository
        self.coopya_client = coopya_client

    async def _find_central_user_best_effort(
        self,
        central_token: str,
        coopya_username: str,
    ) -> Optional[CoopyaCentralUser]:
        try:
            users = await self.coopya_client.list_users(central_token)
        except (UnauthorizedException, ForbiddenException, BadRequestException):
            return None

        target = coopya_username.strip().lower()
        for item in users:
            if item.usuario.strip().lower() == target:
                return item
        return None

    async def authenticate(self, credentials: UserLogin) -> Tuple[TokenResponse, str]:
        """
        Valida usuario y contraseña contra CoopYa Central y verifica que tenga permisos en Ticketera.
        Retorna (TokenResponse, coopya_central_token).
        """
        raw_identifier = (credentials.usuario or credentials.email or "").strip().lower()
        login_username = raw_identifier

        # Si el usuario ingresó un correo legado vinculado a un usuario CoopYa conocido, resolver username
        if "@" in raw_identifier:
            legacy_user = await self.repository.get_by_email(raw_identifier)
            if legacy_user and legacy_user.coopya_username:
                login_username = legacy_user.coopya_username.strip().lower()

        auth_res = await self.coopya_client.validate_credentials(
            login_username,
            credentials.password,
        )
        if not auth_res:
            raise UnauthorizedException("Usuario o contraseña de CoopYa incorrectos")

        central_info = await self._find_central_user_best_effort(
            auth_res.token,
            auth_res.usuario,
        )

        user = await self.repository.get_by_coopya_username(auth_res.usuario)
        if not user and central_info and central_info.mail:
            user = await self.repository.get_by_email(central_info.mail)

        bootstrap_admins = _bootstrap_admin_set()
        is_bootstrap_admin = auth_res.usuario in bootstrap_admins

        if not user:
            if not is_bootstrap_admin:
                raise ForbiddenException(
                    "Tu usuario de CoopYa es válido, pero no tenés permisos asignados en Ticketera. Solicitá acceso a un administrador."
                )

            display_name = (
                _display_name_for_central(central_info)
                if central_info
                else auth_res.usuario
            )
            user = User(
                coopya_user_id=central_info.id if central_info else None,
                coopya_username=auth_res.usuario,
                email=central_info.mail if central_info else None,
                nombre=display_name,
                rol="admin",
                activo=True,
                acceso_tickets=True,
                acceso_recordatorios=True,
            )
            await user.insert()

        if not user.activo or (
            user.rol != "admin"
            and not user.can_access_tickets
            and not user.can_access_reminders
        ):
            raise ForbiddenException(
                "Tu cuenta se encuentra deshabilitada o sin acceso a módulos en Ticketera."
            )

        # Sincronizar metadatos útiles de CoopYa sin sobreescribir nombre/permisos locales
        if not user.coopya_username:
            user.coopya_username = auth_res.usuario
        if central_info:
            if not user.coopya_user_id and central_info.id:
                user.coopya_user_id = central_info.id
            if not user.email and central_info.mail:
                existing_with_mail = await self.repository.get_by_email(central_info.mail)
                if not existing_with_mail or existing_with_mail.id == user.id:
                    user.email = central_info.mail

        user.ultimoLogin = datetime.now(timezone.utc)
        await user.save()

        token_data = {
            "sub": str(user.id),
            "coopya_username": user.coopya_username,
            "email": user.email,
            "rol": user.rol,
        }
        token = create_access_token(token_data)
        return (
            TokenResponse(
                access_token=token,
                token_type="bearer",
                user=UserResponse.model_validate(user),
            ),
            auth_res.token,
        )

    async def get_user_by_id(self, user_id: PydanticObjectId) -> User:
        user = await self.repository.get(user_id)
        if not user:
            raise NotFoundException("Usuario no encontrado")
        return user

    async def _resolve_central_token(self, central_token: Optional[str]) -> Optional[str]:
        if central_token and central_token.strip():
            return central_token.strip()
        if settings.COOPYA_ADMIN_USERNAME and settings.COOPYA_ADMIN_PASSWORD:
            res = await self.coopya_client.validate_credentials(
                settings.COOPYA_ADMIN_USERNAME,
                settings.COOPYA_ADMIN_PASSWORD,
            )
            if res:
                return res.token
        return None

    async def list_directory_users(
        self,
        central_token: Optional[str],
    ) -> List[CentralDirectoryUserResponse]:
        """
        Lista los usuarios de CoopYa Central combinados con los roles/permisos locales de Ticketera.
        """
        resolved_token = await self._resolve_central_token(central_token)
        if not resolved_token:
            raise UnauthorizedException(
                "Tu sesión en CoopYa Central no está disponible. Volvé a iniciar sesión para ver los usuarios."
            )

        central_users = await self.coopya_client.list_users(resolved_token)
        local_users = await self.repository.list_all_ordered()

        by_username: Dict[str, User] = {}
        by_email: Dict[str, User] = {}
        for local in local_users:
            if local.coopya_username:
                by_username[local.coopya_username.strip().lower()] = local
            if local.email:
                by_email[str(local.email).strip().lower()] = local

        result: List[CentralDirectoryUserResponse] = []
        for central in central_users:
            uname = central.usuario.strip().lower()
            local = by_username.get(uname)
            if not local and central.mail:
                local = by_email.get(central.mail.strip().lower())

            if local:
                is_admin = local.rol == "admin"
                result.append(
                    CentralDirectoryUserResponse(
                        coopya_user_id=central.id,
                        coopya_username=uname,
                        mail=str(local.email or central.mail) if (local.email or central.mail) else None,
                        central_activo=central.activo,
                        central_roles=central.roles,
                        ultimo_acceso_central=central.ultimo_acceso,
                        local_id=local.id,
                        nombre=local.nombre,
                        rol=local.rol,
                        activo=local.activo,
                        acceso_tickets=True if is_admin else bool(local.acceso_tickets),
                        acceso_recordatorios=True if is_admin else bool(local.acceso_recordatorios),
                        asignable_tickets=bool(getattr(local, "asignable_tickets", True)),
                        asignable_recordatorios=bool(getattr(local, "asignable_recordatorios", True)),
                        registrado_en_ticketera=True,
                    )
                )
            else:
                result.append(
                    CentralDirectoryUserResponse(
                        coopya_user_id=central.id,
                        coopya_username=uname,
                        mail=central.mail,
                        central_activo=central.activo,
                        central_roles=central.roles,
                        ultimo_acceso_central=central.ultimo_acceso,
                        local_id=None,
                        nombre=_display_name_for_central(central),
                        rol="operador",
                        activo=False,
                        acceso_tickets=False,
                        acceso_recordatorios=False,
                        asignable_tickets=False,
                        asignable_recordatorios=False,
                        registrado_en_ticketera=False,
                    )
                )

        result.sort(key=lambda item: (not item.activo, not item.registrado_en_ticketera, item.coopya_username))
        return result

    async def upsert_user_permissions(
        self,
        coopya_username: str,
        data: UserPermissionsUpsert,
        acting_admin: User,
    ) -> User:
        clean_username = coopya_username.strip().lower()
        if len(clean_username) < 2:
            raise BadRequestException("Nombre de usuario de CoopYa inválido.")

        bootstrap_admins = _bootstrap_admin_set()
        is_bootstrap = clean_username in bootstrap_admins
        is_self = (acting_admin.coopya_username or "").strip().lower() == clean_username

        if not data.activo and (is_self or is_bootstrap):
            raise BadRequestException(
                "No podés desactivar tu propia cuenta ni un administrador inicial de CoopYa."
            )
        if data.rol != "admin" and (is_self or is_bootstrap):
            raise BadRequestException(
                "No podés quitar el rol de administrador a tu cuenta ni a un administrador inicial."
            )

        is_admin = data.rol == "admin"
        acceso_tickets = True if is_admin else bool(data.acceso_tickets)
        acceso_recordatorios = True if is_admin else bool(data.acceso_recordatorios)
        if data.activo and not is_admin and not acceso_tickets and not acceso_recordatorios:
            raise BadRequestException(
                "El operador habilitado debe tener acceso al menos a Tickets o a Recordatorios."
            )

        user = await self.repository.get_by_coopya_username(clean_username)
        clean_mail = str(data.email).strip().lower() if data.email else None
        if not user and clean_mail:
            user = await self.repository.get_by_email(clean_mail)

        clean_name = (data.nombre or "").strip()
        if len(clean_name) < 2:
            clean_name = clean_username

        if user:
            user.coopya_username = clean_username
            if data.coopya_user_id:
                user.coopya_user_id = data.coopya_user_id
            user.nombre = clean_name
            if "email" in data.model_fields_set:
                if clean_mail:
                    other = await self.repository.get_by_email(clean_mail)
                    if other and other.id != user.id:
                        raise BadRequestException("Ese correo ya está asignado a otro usuario.")
                user.email = clean_mail
            user.rol = data.rol
            user.activo = data.activo
            user.acceso_tickets = acceso_tickets
            user.acceso_recordatorios = acceso_recordatorios
            user.asignable_tickets = bool(data.asignable_tickets)
            user.asignable_recordatorios = bool(data.asignable_recordatorios)
            await user.save()
            return user

        if clean_mail:
            existing_mail = await self.repository.get_by_email(clean_mail)
            if existing_mail:
                raise BadRequestException("Ese correo ya está asignado a otro usuario.")

        new_user = User(
            coopya_user_id=data.coopya_user_id,
            coopya_username=clean_username,
            email=clean_mail,
            nombre=clean_name,
            rol=data.rol,
            activo=data.activo,
            acceso_tickets=acceso_tickets,
            acceso_recordatorios=acceso_recordatorios,
            asignable_tickets=bool(data.asignable_tickets),
            asignable_recordatorios=bool(data.asignable_recordatorios),
        )
        return await new_user.insert()

    async def update_user(
        self,
        user_id: PydanticObjectId,
        data: UserUpdate,
        acting_admin: User,
    ) -> User:
        user = await self.get_user_by_id(user_id)
        bootstrap_admins = _bootstrap_admin_set()
        is_self = user.id == acting_admin.id
        is_bootstrap = (user.coopya_username or "").strip().lower() in bootstrap_admins

        if data.activo is False and (is_self or is_bootstrap):
            raise BadRequestException(
                "No podés desactivar tu propia cuenta ni un administrador inicial."
            )

        if data.rol is not None and data.rol != "admin" and (is_self or is_bootstrap):
            raise BadRequestException(
                "No podés quitar el rol de administrador a tu cuenta ni a un administrador inicial."
            )

        if data.nombre is not None:
            clean_name = data.nombre.strip()
            if len(clean_name) < 2:
                raise BadRequestException("El nombre debe tener al menos 2 caracteres.")
            user.nombre = clean_name

        if "email" in data.model_fields_set:
            clean_mail = str(data.email).strip().lower() if data.email else None
            if clean_mail:
                other = await self.repository.get_by_email(clean_mail)
                if other and other.id != user.id:
                    raise BadRequestException("Ese correo ya está asignado a otro usuario.")
            user.email = clean_mail

        if data.rol is not None:
            user.rol = data.rol

        if data.activo is not None:
            user.activo = data.activo

        if data.acceso_tickets is not None:
            user.acceso_tickets = bool(data.acceso_tickets)

        if data.acceso_recordatorios is not None:
            user.acceso_recordatorios = bool(data.acceso_recordatorios)

        if data.asignable_tickets is not None:
            user.asignable_tickets = bool(data.asignable_tickets)

        if data.asignable_recordatorios is not None:
            user.asignable_recordatorios = bool(data.asignable_recordatorios)

        if user.rol == "admin":
            user.acceso_tickets = True
            user.acceso_recordatorios = True
        elif user.activo and not user.acceso_tickets and not user.acceso_recordatorios:
            raise BadRequestException(
                "El operador habilitado debe tener acceso al menos a Tickets o a Recordatorios."
            )

        await user.save()
        return user

    async def delete_user(self, user_id: PydanticObjectId, acting_admin: User) -> None:
        """Revoca/elimina la configuración local de permisos en Ticketera (no toca CoopYa Central)."""
        user = await self.get_user_by_id(user_id)
        bootstrap_admins = _bootstrap_admin_set()
        if user.id == acting_admin.id or (user.coopya_username or "").strip().lower() in bootstrap_admins:
            raise BadRequestException(
                "No podés revocar tu propia cuenta ni una cuenta administrativa inicial."
            )
        await user.delete()
