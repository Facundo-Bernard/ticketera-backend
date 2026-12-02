from datetime import datetime, timedelta, timezone
from typing import Any, Dict
import jwt
from ...config.settings import settings
from ...core.exceptions import BadRequestException


def create_access_token(data: Dict[str, Any], expires_delta: timedelta | None = None) -> str:
    """
    Codifica un payload dentro de un JWT firmado con la clave secreta y algoritmo configurados.
    """
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode.update({
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    })
    return jwt.encode(to_encode, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> Dict[str, Any]:
    """
    Decodifica y valida la firma y expiración de un JWT.
    Lanza excepción si es inválido o expiró.
    """
    try:
        return jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise BadRequestException("El token de acceso ha expirado")
    except jwt.PyJWTError:
        raise BadRequestException("Token de acceso inválido")
