from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from .config.settings import settings
from .config.database import init_db
from .models.ticket_model import Ticket
from .modules.comments.model import CommentBucket
from .modules.candidatos.model import Candidato
from .modules.auth import User, ensure_auth_indexes
from .modules.notifications import PushSubscription
from .modules.requester import RequesterAccessCode
from .modules.columns import BoardColumn, seed_default_columns
from .modules.reminders import Holiday, Reminder, ReminderCategory, reminder_scheduler
from .features.calendar_reminders import ReminderTemplate
from .features.calendar_reminders import ReminderTemplate
from .controllers import api, health_controller
from .core.exceptions import NotFoundException, BadRequestException, UnauthorizedException, ForbiddenException

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    await init_db([
        Ticket,
        CommentBucket,
        Candidato,
        User,
        PushSubscription,
        RequesterAccessCode,
        BoardColumn,
        Holiday,
        Reminder,
        ReminderCategory,
        ReminderTemplate,
        ReminderTemplate,
    ])
    await seed_default_columns()
    await ensure_auth_indexes()
    reminder_scheduler.start()
    yield
    # Shutdown
    await reminder_scheduler.stop()

app = FastAPI(
    title=settings.PROJECT_NAME,
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "Content-Type", "Content-Length"],
)

# Exception Handlers
@app.exception_handler(NotFoundException)
async def not_found_exception_handler(request: Request, exc: NotFoundException):
    return JSONResponse(
        status_code=404,
        content={"error": "Not Found", "message": exc.message},
    )

@app.exception_handler(BadRequestException)
async def bad_request_exception_handler(request: Request, exc: BadRequestException):
    return JSONResponse(
        status_code=400,
        content={"error": "Bad Request", "message": exc.message},
    )

@app.exception_handler(UnauthorizedException)
async def unauthorized_exception_handler(request: Request, exc: UnauthorizedException):
    return JSONResponse(
        status_code=401,
        content={"error": "Unauthorized", "message": exc.message},
        headers={"WWW-Authenticate": "Bearer"},
    )

@app.exception_handler(ForbiddenException)
async def forbidden_exception_handler(request: Request, exc: ForbiddenException):
    return JSONResponse(
        status_code=403,
        content={"error": "Forbidden", "message": exc.message},
    )

# Routers
app.include_router(health_controller.router)
app.include_router(api.router)

@app.get("/", include_in_schema=False)
async def serve_index():
    return FileResponse("index.html")
