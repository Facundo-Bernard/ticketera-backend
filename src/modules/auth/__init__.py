from .controller import router as auth_router
from .coopya_client import CoopyaAuthResult, CoopyaCentralClient, CoopyaCentralUser
from .dependencies import (
    get_current_admin,
    get_current_user,
    get_optional_current_user,
    require_reminders_access,
    require_tickets_access,
)
from .model import User
from .schemas import (
    CentralDirectoryUserResponse,
    TokenResponse,
    UserLogin,
    UserPermissionsUpsert,
    UserResponse,
)
from .seed import ensure_auth_indexes

__all__ = [
    "CentralDirectoryUserResponse",
    "CoopyaAuthResult",
    "CoopyaCentralClient",
    "CoopyaCentralUser",
    "TokenResponse",
    "User",
    "UserLogin",
    "UserPermissionsUpsert",
    "UserResponse",
    "auth_router",
    "ensure_auth_indexes",
    "get_current_admin",
    "get_current_user",
    "get_optional_current_user",
    "require_reminders_access",
    "require_tickets_access",
]
