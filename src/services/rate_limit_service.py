import time
from typing import Dict, List, Optional
from datetime import datetime, timezone, timedelta
from ..models.ticket_model import Ticket
from ..core.exceptions import BadRequestException
from ..config.settings import settings

# Registro en memoria de peticiones por IP: {ip: [timestamps]}
_ip_requests: Dict[str, List[float]] = {}
MAX_TICKETS_PER_IP_WINDOW = 5
IP_WINDOW_SECONDS = 600  # 10 minutos

class RateLimitService:
    def __init__(self):
        self.max_daily_tickets: int = settings.MAX_DAILY_TICKETS_PER_EMAIL
        self.cooldown_seconds: int = settings.TICKET_CREATION_COOLDOWN_SECONDS

    def validate_honeypot(self, honeypot_value: Optional[str]) -> None:
        """
        Anti-Bot Honeypot: si el campo trampa invisible contiene texto,
        la petición proviene de un bot automatizado.
        """
        if honeypot_value and honeypot_value.strip():
            raise BadRequestException("Petición rechazada por verificación de seguridad.")

    def validate_ip_rate_limit(self, client_ip: str) -> None:
        """
        Limita la cantidad de tickets creados por una misma IP
        a un máximo de 5 tickets cada 10 minutos.
        """
        if not client_ip:
            return

        now = time.time()
        cutoff = now - IP_WINDOW_SECONDS

        # Obtener timestamps recientes de la IP y limpiar vencidos
        timestamps = [t for t in _ip_requests.get(client_ip, []) if t > cutoff]

        if len(timestamps) >= MAX_TICKETS_PER_IP_WINDOW:
            tiempo_espera = int(IP_WINDOW_SECONDS - (now - timestamps[0]))
            raise BadRequestException(
                f"Límite de solicitudes por IP excedido. Por favor espera {tiempo_espera} segundos antes de enviar otro ticket."
            )

        timestamps.append(now)
        _ip_requests[client_ip] = timestamps

    async def validate_ticket_creation(
        self,
        correo: Optional[str] = None,
        coopya_username: Optional[str] = None,
    ) -> None:
        """
        Valida que el solicitante (por correo o usuario CoopYa):
        1. No esté dentro del periodo de enfriamiento / cooldown (60 seg por defecto).
        2. No supere el límite de tickets diarios permitidos (8 por defecto).
        """
        correo_limpio = correo.strip().lower() if correo else None
        coopya_limpio = coopya_username.strip().lower() if coopya_username else None

        if not correo_limpio and not coopya_limpio:
            return

        admin_emails = [admin.strip().lower() for admin in settings.ADMIN_EMAILS]
        bootstrap_admins = [admin.strip().lower() for admin in settings.COOPYA_BOOTSTRAP_ADMINS]
        if (correo_limpio and correo_limpio in admin_emails) or (
            coopya_limpio and coopya_limpio in bootstrap_admins
        ):
            return

        ahora = datetime.now(timezone.utc)
        limite_24h = ahora - timedelta(hours=24)

        filter_field = Ticket.correo == correo_limpio if correo_limpio else Ticket.coopya_username == coopya_limpio
        label = correo_limpio or f"@{coopya_limpio}"

        # 1. Validar Cooldown Anti-Spam
        ultimo_ticket = await Ticket.find(filter_field).sort("-fecha_creacion").limit(1).first_or_none()

        if ultimo_ticket and ultimo_ticket.fecha_creacion:
            fecha_ticket = ultimo_ticket.fecha_creacion
            if fecha_ticket.tzinfo is None:
                fecha_ticket = fecha_ticket.replace(tzinfo=timezone.utc)

            tiempo_transcurrido = (ahora - fecha_ticket).total_seconds()
            if tiempo_transcurrido < self.cooldown_seconds:
                segundos_restantes = int(self.cooldown_seconds - tiempo_transcurrido)
                raise BadRequestException(
                    f"Por favor espera {segundos_restantes} segundos antes de enviar otro ticket (Anti-Spam)."
                )

        # 2. Validar Límite Diario (últimas 24 horas)
        tickets_en_24h = await Ticket.find(
            filter_field,
            Ticket.fecha_creacion >= limite_24h,
        ).count()

        if tickets_en_24h >= self.max_daily_tickets:
            raise BadRequestException(
                f"Has alcanzado el límite máximo diario de {self.max_daily_tickets} tickets para '{label}'."
            )
