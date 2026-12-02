import logging
from typing import List, Optional
from ..schemas.catalog_schema import OptionItem
from ..models.ticket_model import PrioridadEnum, EstadoEnum
from ..modules.auth.model import User

logger = logging.getLogger(__name__)

DEFAULT_ASIGNABLES = [
    OptionItem(value="facundo_bernard", label="Facundo Bernard"),
    OptionItem(value="nicolas_fernandez", label="Nicolas Fernandez"),
    OptionItem(value="nahuel_monti", label="Nahuel Monti"),
]

class CatalogService:
    def get_estados(self) -> List[OptionItem]:
        estado_labels = {
            EstadoEnum.ABIERTO: "Abierto",
            EstadoEnum.EN_PROGRESO: "En Progreso",
            EstadoEnum.RESUELTO: "Resuelto",
            EstadoEnum.CERRADO: "Cerrado"
        }
        return [
            OptionItem(value=e.value, label=estado_labels.get(e, e.value.replace("_", " ").title()))
            for e in EstadoEnum
        ]

    def get_prioridades(self) -> List[OptionItem]:
        prioridad_labels = {
            PrioridadEnum.BAJA: "Baja",
            PrioridadEnum.MEDIA: "Media",
            PrioridadEnum.ALTA: "Alta",
            PrioridadEnum.CRITICA: "Crítica"
        }
        return [
            OptionItem(value=p.value, label=prioridad_labels.get(p, p.value.title()))
            for p in PrioridadEnum
        ]

    async def get_asignables(self, modulo: Optional[str] = None) -> List[OptionItem]:
        """Devuelve técnicos/operadores asignables filtrados opcionalmente por módulo."""
        try:
            all_users = await User.find_all().to_list()
        except Exception as exc:
            logger.warning(f"No se pudieron consultar usuarios asignables desde MongoDB: {exc}")
            return list(DEFAULT_ASIGNABLES)

        def is_user_assignable(u: User) -> bool:
            if not u.activo:
                return False
            if modulo == "tickets":
                return bool(getattr(u, "asignable_tickets", True))
            if modulo == "recordatorios":
                return bool(getattr(u, "asignable_recordatorios", True))
            return bool(getattr(u, "asignable_tickets", True)) or bool(
                getattr(u, "asignable_recordatorios", True)
            )

        if not all_users:
            return list(DEFAULT_ASIGNABLES)

        result: List[OptionItem] = []
        seen_labels = set()

        for u in all_users:
            if not is_user_assignable(u):
                continue
            clean_name = (u.nombre or u.coopya_username or "").strip()
            if not clean_name or clean_name.lower() == "administrador general":
                continue
            if clean_name.lower() not in seen_labels:
                seen_labels.add(clean_name.lower())
                slug = clean_name.lower().replace(" ", "_")
                result.append(OptionItem(value=slug, label=clean_name))

        return result

