from dataclasses import dataclass
import logging
from typing import List, Optional
import httpx
from ...config.settings import settings
from ...core.exceptions import (
    BadRequestException,
    ForbiddenException,
    UnauthorizedException,
)

logger = logging.getLogger(__name__)


@dataclass
class CoopyaAuthResult:
    usuario: str
    token: str


@dataclass
class CoopyaCentralUser:
    id: int
    usuario: str
    mail: Optional[str]
    activo: bool
    roles: str
    ultimo_acceso: Optional[str]


class CoopyaCentralClient:
    """Cliente HTTP para validar credenciales y consultar el padrón de usuarios en CoopYa Central."""

    def __init__(self, base_url: Optional[str] = None):
        self.base_url = (base_url or settings.COOPYA_CENTRAL_URL).rstrip("/")

    async def validate_credentials(
        self,
        usuario: str,
        password: str,
    ) -> Optional[CoopyaAuthResult]:
        clean_user = (usuario or "").strip()
        if not clean_user or not password:
            return None

        url = f"{self.base_url}/Login/ValidarLogin"
        payload = {"Usuario": clean_user, "Contraseña": password}
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                response = await client.post(url, json=payload)
        except httpx.HTTPError as exc:
            logger.error(f"[CoopYa] Error de red validando credenciales: {exc}")
            raise BadRequestException(
                "No se pudo conectar con CoopYa Central para validar tu cuenta. Intentá nuevamente en unos segundos."
            )

        if response.status_code in (400, 401, 403):
            return None

        if response.status_code >= 500:
            raise BadRequestException(
                "CoopYa Central devolvió un error temporal al validar tu sesión."
            )

        try:
            data = response.json()
        except Exception:
            return None

        if not isinstance(data, dict) or not data.get("success") or not data.get("token"):
            return None

        return CoopyaAuthResult(
            usuario=clean_user.lower(),
            token=str(data["token"]).strip(),
        )

    async def list_users(
        self,
        central_token: str,
        busqueda: Optional[str] = None,
        estado: str = "TODOS",
    ) -> List[CoopyaCentralUser]:
        if not central_token:
            raise UnauthorizedException(
                "Tu sesión en CoopYa Central no está disponible. Volvé a iniciar sesión para sincronizar usuarios."
            )

        url = f"{self.base_url}/Administracion/UsuariosListar"
        params = {"token": central_token, "estado": estado}
        if busqueda:
            params["busqueda"] = busqueda

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    url,
                    params=params,
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError as exc:
            logger.error(f"[CoopYa] Error consultando padrón central: {exc}")
            raise BadRequestException(
                "No se pudo conectar con CoopYa Central para obtener la lista de usuarios."
            )

        if response.status_code == 401:
            raise UnauthorizedException(
                "Tu sesión en CoopYa Central expiró. Volvé a iniciar sesión para ver el padrón actualizado."
            )
        if response.status_code == 403:
            raise ForbiddenException(
                "Tu usuario en CoopYa Central no tiene permiso para listar el padrón de usuarios."
            )
        if response.status_code >= 400:
            raise BadRequestException(
                "CoopYa Central rechazó la consulta del padrón de usuarios."
            )

        try:
            data = response.json()
        except Exception:
            raise UnauthorizedException(
                "Tu sesión en CoopYa Central expiró. Volvé a iniciar sesión para ver el padrón actualizado."
            )

        if not isinstance(data, dict) or not data.get("ok"):
            error_msg = data.get("error") if isinstance(data, dict) else None
            raise BadRequestException(error_msg or "No se pudo obtener el padrón desde CoopYa Central.")

        raw_list = data.get("datos") or []
        users: List[CoopyaCentralUser] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            username = str(item.get("usuario") or "").strip()
            if not username:
                continue
            raw_mail = item.get("mail")
            clean_mail = str(raw_mail).strip().lower() if raw_mail else None
            users.append(
                CoopyaCentralUser(
                    id=int(item.get("id") or 0),
                    usuario=username,
                    mail=clean_mail or None,
                    activo=bool(item.get("activo", True)),
                    roles=str(item.get("roles") or "").strip(),
                    ultimo_acceso=(
                        str(item["ultimoAcceso"]) if item.get("ultimoAcceso") else None
                    ),
                )
            )
        return users
