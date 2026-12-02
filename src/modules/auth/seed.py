import logging
from pymongo import ASCENDING
from .model import User

logger = logging.getLogger(__name__)


async def ensure_auth_indexes() -> None:
    """
    Normaliza los índices únicos de la colección 'usuarios' con partialFilterExpression
    para permitir cuentas de CoopYa Central sin correo electrónico (email=None) sin colisiones.
    """
    collection = User.get_pymongo_collection()
    try:
        index_info = await collection.index_information()
        for idx_name in ("email_1", "coopya_username_1"):
            info = index_info.get(idx_name)
            if info and "partialFilterExpression" not in info:
                await collection.drop_index(idx_name)
                field = "email" if idx_name == "email_1" else "coopya_username"
                await collection.create_index(
                    [(field, ASCENDING)],
                    unique=True,
                    partialFilterExpression={field: {"$type": "string"}},
                    name=idx_name,
                )
                logger.info(f"Índice usuarios.{idx_name} migrado a partial unique.")
    except Exception as exc:
        logger.warning(f"No se pudo verificar/migrar índices en usuarios: {exc}")
