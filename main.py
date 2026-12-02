"""VyaparPlus Pro FastAPI application entrypoint."""

import os
import logging
from datetime import datetime

from fastapi import FastAPI, Depends, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db
from migrations import run_migrations
from routers import auth as auth_router
from routers import pos as pos_router
from routers import business as business_router
from routers import ai as ai_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("vyaparplus")

# Ensure tables and versioned migrations are applied on startup
import models  # noqa: F401, E402
run_migrations()

app = FastAPI(title="VyaparPlus Pro — Smart Billing, Khata, Inventory & Forecast")

_raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "https://vyaparpulse-ai-1.onrender.com,http://localhost:8000,http://127.0.0.1:8000",
)
ALLOWED_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Shop-Role", "Authorization"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "microphone=(self), camera=(self)"
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errs = exc.errors()
    first = errs[0] if errs else {}
    field = ".".join(str(x) for x in first.get("loc", []) if x != "body")
    msg = first.get("msg", "Invalid input.")
    friendly = f"{field}: {msg}" if field else msg
    return JSONResponse(status_code=422, content={"detail": friendly})


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on the server. Please try again."})


if os.path.isdir("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def serve_frontend():
    return FileResponse("index.html")


@app.get("/manifest.json")
def serve_manifest():
    return FileResponse("static/manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
def serve_sw():
    return FileResponse("static/sw.js", media_type="application/javascript")


@app.get("/api/health")
@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    """Lightweight health check for Render and keep-warm pings."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "db": "connected", "timestamp": datetime.utcnow().isoformat()}


app.include_router(auth_router.router)
app.include_router(pos_router.router)
app.include_router(business_router.router)
app.include_router(ai_router.router)
