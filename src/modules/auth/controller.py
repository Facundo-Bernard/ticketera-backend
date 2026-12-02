from typing import List, Optional
from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, Header, Request, Response, status
from ...config.settings import settings
from .dependencies import get_current_admin, get_current_user
from .model import User
from .schemas import (
    CentralDirectoryUserResponse,
    TokenResponse,
    UserLogin,
    UserPermissionsUpsert,
    UserResponse,
    UserUpdate,
)
from .service import AuthService

CENTRAL_TOKEN_COOKIE = "coopya_central_token"

router = APIRouter(prefix="/auth", tags=["Autenticación"])


def _is_secure_cookie(request: Request) -> bool:
    return bool(
        settings.COOKIE_SECURE
        or request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto") == "https"
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Iniciar sesión validando credenciales contra CoopYa Central",
)
async def login(
    credentials: UserLogin,
    response: Response,
    request: Request,
    service: AuthService = Depends(),
):
    token_data, central_token = await service.authenticate(credentials)
    is_secure = _is_secure_cookie(request)
    max_age = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60

    response.set_cookie(
        key="coopya_auth_token",
        value=token_data.access_token,
        httponly=True,
        secure=is_secure,
        samesite="lax",
        max_age=max_age,
        path="/",
    )
    response.set_cookie(
        key=CENTRAL_TOKEN_COOKIE,
        value=central_token,
        httponly=True,
        secure=is_secure,
        samesite="lax",
        max_age=max_age,
        path="/",
    )
    return token_data


@router.post(
    "/logout",
    status_code=status.HTTP_200_OK,
    summary="Cerrar sesión y limpiar cookies HttpOnly",
)
async def logout(response: Response):
    response.delete_cookie(key="coopya_auth_token", path="/")
    response.delete_cookie(key=CENTRAL_TOKEN_COOKIE, path="/")
    return {"status": "ok", "message": "Sesión cerrada exitosamente"}


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener perfil del usuario autenticado",
)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.get(
    "/users",
    response_model=List[CentralDirectoryUserResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar usuarios de CoopYa Central y sus permisos locales en Ticketera (Admin)",
)
async def list_users(
    request: Request,
    x_central_token: Optional[str] = Header(default=None, alias="X-Central-Token"),
    service: AuthService = Depends(),
    current_admin: User = Depends(get_current_admin),
):
    central_token = request.cookies.get(CENTRAL_TOKEN_COOKIE) or x_central_token
    return await service.list_directory_users(central_token)


@router.put(
    "/users/{coopya_username}/permissions",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Asignar o actualizar rol y permisos locales para un usuario de CoopYa Central (Admin)",
)
async def upsert_user_permissions(
    coopya_username: str,
    payload: UserPermissionsUpsert,
    service: AuthService = Depends(),
    current_admin: User = Depends(get_current_admin),
):
    return await service.upsert_user_permissions(
        coopya_username,
        payload,
        acting_admin=current_admin,
    )


@router.patch(
    "/users/{user_id}",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar permisos locales de un usuario (Admin)",
)
async def update_user(
    user_id: PydanticObjectId,
    user_in: UserUpdate,
    service: AuthService = Depends(),
    current_admin: User = Depends(get_current_admin),
):
    return await service.update_user(user_id, user_in, acting_admin=current_admin)


@router.delete(
    "/users/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revocar permisos locales de un usuario en Ticketera (Admin)",
)
async def delete_user(
    user_id: PydanticObjectId,
    service: AuthService = Depends(),
    current_admin: User = Depends(get_current_admin),
):
    await service.delete_user(user_id, acting_admin=current_admin)
