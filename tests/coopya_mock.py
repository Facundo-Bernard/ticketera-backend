from typing import Dict, List, Optional
from src.config.settings import settings
from src.modules.auth.coopya_client import CoopyaCentralUser

MOCK_CENTRAL_PASSWORDS: Dict[str, str] = {
    "admin_test": settings.MASTER_ADMIN_PASSWORD,
    "nmonti": "CoopyaPass123!",
    "sinpermisos": "CoopyaPass123!",
}

MOCK_CENTRAL_DIRECTORY: List[CoopyaCentralUser] = [
    CoopyaCentralUser(
        id=1,
        usuario="admin_test",
        mail="admin_test@sistemas.com",
        activo=True,
        roles="Acceso Completo",
        ultimo_acceso="2026-12-01T10:00:00",
    ),
    CoopyaCentralUser(
        id=2,
        usuario="nmonti",
        mail="nmonti@coopya.com.ar",
        activo=True,
        roles="Acceso Completo",
        ultimo_acceso="2026-12-01T10:00:00",
    ),
    CoopyaCentralUser(
        id=99,
        usuario="sinpermisos",
        mail=None,
        activo=True,
        roles="Consultas",
        ultimo_acceso=None,
    ),
]


def register_mock_central_user(
    usuario: str,
    *,
    mail: Optional[str] = None,
    password: str = "OperatorPassword123!",
    roles: str = "Operador",
) -> CoopyaCentralUser:
    clean = usuario.strip().lower()
    MOCK_CENTRAL_PASSWORDS[clean] = password
    existing = next((u for u in MOCK_CENTRAL_DIRECTORY if u.usuario.lower() == clean), None)
    if existing:
        return existing
    entry = CoopyaCentralUser(
        id=100 + len(MOCK_CENTRAL_DIRECTORY),
        usuario=clean,
        mail=mail,
        activo=True,
        roles=roles,
        ultimo_acceso=None,
    )
    MOCK_CENTRAL_DIRECTORY.append(entry)
    return entry
