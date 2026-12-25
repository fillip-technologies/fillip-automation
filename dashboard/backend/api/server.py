"""FastAPI dashboard server that reuses existing fillip_content services."""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError, model_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

from fillip_content.auth import (
    AdminAuthService,
    InMemoryAdminRepository,
    bootstrap_from_settings,
)
from fillip_content.config.settings import Settings
from fillip_content.container import Runtime
from fillip_content.errors import (
    AdminValidationError,
    AIProviderError,
    AuthLockedError,
    CMSAuthError,
    CMSConflictError,
    CMSNotFoundError,
    CMSRateLimitError,
    CMSRequestError,
    CMSValidationError,
    ConfigurationRequiredError,
    ContentValidationError,
    DatabaseUnavailableError,
    FillipError,
    InvalidCredentialsError,
    ProviderError,
    SocialAuthError,
    SocialPermissionError,
    SocialRateLimitError,
    SocialRequestError,
    StorageError,
)
from fillip_content.utils.redaction import redact_text

from .security import (
    SECURITY_HEADERS,
    SESSION_COOKIE_NAME,
    RateLimiter,
    client_key,
    cookie_should_be_secure,
    resolve_session_ttl,
)

log = logging.getLogger("dashboard")

PUBLIC_PATHS = {
    "/api/health",
    "/api/ready",
    "/api/auth/login",
    "/api/auth/status",
    "/api/auth/logout",
}


class LoginRequest(BaseModel):
    identifier: str = Field(default="", max_length=254)
    email: str = Field(default="", max_length=254)
    username: str = Field(default="", max_length=64)
    password: str = Field(default="", max_length=1024)
    token: str = Field(default="", max_length=1024)

    @model_validator(mode="after")
    def _require_identifier_or_token(self) -> "LoginRequest":
        has_credentials = bool(
            self.identifier.strip()
            or self.email.strip()
            or self.username.strip()
            or self.password.strip()
        )
        if not (has_credentials or self.token.strip()):
            raise ValueError("Email/username and password, or an admin token, is required.")
        return self

    def login_identifier(self) -> str:
        return (
            self.identifier.strip()
            or self.email.strip()
            or self.username.strip()
        )


class _SimpleAdmin:
    """Lightweight admin representation for token-based authentication."""

    def __init__(self, *, username: str, email: str, display_name: str) -> None:
        self.id = 0
        self.username = username
        self.email = email
        self.display_name = display_name
        self.is_active = True


def _safe_validation_message(exc: ValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors():
        loc = ".".join(
            str(part) for part in error.get("loc", ()) if part not in ("__root__",)
        )
        parts.append(f"{loc or 'configuration'}: {error.get('msg', 'invalid value')}")
    return "; ".join(parts) or "invalid configuration"


def _create_settings() -> Settings:
    """Create settings, resolving FILLIP_HOME if needed."""
    fillip_home = os.environ.get("FILLIP_HOME")
    if fillip_home:
        os.environ["FILLIP_HOME"] = fillip_home
    try:
        return Settings()
    except ValidationError as exc:
        raise ConfigurationRequiredError(
            "Dashboard configuration is invalid: "
            + _safe_validation_message(exc)
        ) from None


def get_runtime(request: Request) -> Runtime:
    """Dependency to get Runtime from app state."""
    return request.app.state.runtime


def _runtime_settings(request: Request) -> Settings | None:
    runtime = getattr(request.app.state, "runtime", None)
    return getattr(runtime, "settings", None)


def _error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    details: Any = None,
) -> JSONResponse:
    payload: dict[str, Any] = {
        "success": False,
        "error": {"code": code, "message": message},
        # `detail` is kept for compatibility with FastAPI/HTTP clients.
        "detail": message,
    }
    if details is not None:
        payload["error"]["details"] = details
    return JSONResponse(status_code=status_code, content=payload)


def _status_for_error(exc: FillipError) -> tuple[int, str]:
    if isinstance(exc, AuthLockedError):
        return 429, "rate_limited"
    if isinstance(exc, InvalidCredentialsError):
        return 401, "unauthorized"
    if isinstance(exc, AdminValidationError):
        return 422, "validation_error"
    if isinstance(exc, DatabaseUnavailableError):
        return 503, "database_unavailable"
    if isinstance(exc, ConfigurationRequiredError):
        return 503, "configuration_required"
    if isinstance(exc, (AIProviderError, ProviderError)):
        return 502, "provider_error"
    if isinstance(exc, CMSNotFoundError):
        return 404, "not_found"
    if isinstance(exc, CMSConflictError):
        return 409, "conflict"
    if isinstance(exc, (CMSValidationError, ContentValidationError)):
        return 422, "validation_error"
    if isinstance(exc, (CMSAuthError, SocialAuthError)):
        return 401, "authentication_error"
    if isinstance(exc, SocialPermissionError):
        return 403, "permission_error"
    if isinstance(exc, (CMSRateLimitError, SocialRateLimitError)):
        return 429, "rate_limited"
    if isinstance(exc, SocialRequestError) and "was not found" in str(exc).lower():
        return 404, "not_found"
    if isinstance(exc, (CMSRequestError, SocialRequestError)):
        return 502, "upstream_error"
    if isinstance(exc, StorageError):
        return 500, "storage_error"
    if isinstance(exc, FillipError):
        return 400, "request_error"
    return 500, "internal_error"


@asynccontextmanager
async def lifespan(app: FastAPI) -> Any:
    """Manage dashboard lifecycle: create Runtime, cleanup on shutdown."""
    provided = getattr(app.state, "provided_runtime", None)
    if provided is not None:
        app.state.runtime = provided
        if getattr(provided, "auth_service", None) is None:
            # Programmatic/test runtimes without an injected auth service get
            # an in-memory store with no accounts (setup required). Protected
            # APIs stay locked until an administrator is created.
            memory_auth = AdminAuthService(
                InMemoryAdminRepository(),
                session_ttl_seconds=getattr(
                    provided.settings, "admin_session_ttl_seconds", 43200
                ),
            )
            await memory_auth.initialize()
            provided.auth_service = memory_auth
        # Honour the configured poll interval for native dashboard runs. Compose
        # disables this via DISABLE_BACKGROUND_POLLING=1 so only the dedicated
        # scheduler worker polls there.
        provided.automation_service.start_polling()
        try:
            yield
        finally:
            await provided.automation_service.stop_polling()
            log.info("Dashboard shutting down (injected runtime kept open)")
        return

    settings = _create_settings()
    try:
        settings.validate_startup()
    except FillipError as exc:
        message = redact_text(str(exc), settings=settings)
        log.error("Dashboard configuration error: %s", message)
        raise ConfigurationRequiredError(message) from None

    auth_service: AdminAuthService
    try:
        auth_service = AdminAuthService.from_settings(settings)
        # Tolerate a short database startup window while Compose brings MySQL
        # up; after that fail fast with a safe configuration error.
        attempts = 8
        for attempt in range(1, attempts + 1):
            try:
                await auth_service.initialize()
                break
            except DatabaseUnavailableError:
                if attempt >= attempts:
                    raise
                log.warning(
                    "Waiting for MySQL authentication database (attempt %s/%s)",
                    attempt,
                    attempts,
                )
                await asyncio.sleep(1.5)
        if await auth_service.setup_required():
            payload, should_bootstrap = bootstrap_from_settings(
                auth_service, settings
            )
            if should_bootstrap and payload is not None:
                created = await auth_service.bootstrap_initial_admin(**payload)
                if created is not None:
                    log.info(
                        "Initial administrator account created from server "
                        "bootstrap configuration."
                    )
        else:
            log.info(
                "Administrator accounts already exist; INITIAL_ADMIN_* bootstrap "
                "values are ignored."
            )
    except AdminValidationError as exc:
        message = redact_text(str(exc), settings=settings)
        log.error("Initial administrator configuration error: %s", message)
        raise ConfigurationRequiredError(message) from None
    except FillipError as exc:
        message = redact_text(str(exc), settings=settings)
        log.error("Dashboard authentication database error: %s", message)
        raise ConfigurationRequiredError(message) from None

    for raw_path in (
        settings.settings_store_path,
        settings.social_store_path,
        settings.blog_schedule_store_path,
        settings.autopilot_store_path,
        settings.seo_optimizer_store_path,
        settings.blog_import_store_path,
        settings.mock_cms_path,
    ):
        if not raw_path:
            continue
        directory = Path(raw_path).expanduser().parent
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ConfigurationRequiredError(
                f"Data directory '{directory}' could not be created "
                f"({type(exc).__name__}). Check volume permissions."
            ) from None

    log.info(
        "Dashboard starting (app_env=%s, ai=%s, cms=%s, social=%s)",
        settings.app_env,
        settings.ai_provider,
        settings.cms_mode,
        settings.social_mode,
    )
    runtime = Runtime(settings, auth_service=auth_service)
    app.state.runtime = runtime
    runtime.automation_service.start_polling()
    log.info("Dashboard Runtime created")
    try:
        yield
    finally:
        log.info("Dashboard shutting down...")
        await runtime.automation_service.stop_polling()
        await runtime.aclose()
        log.info("Dashboard Runtime closed")


def create_app(runtime: Runtime | None = None) -> FastAPI:
    """Create and configure the FastAPI application.

    A Runtime can be injected for tests; otherwise one is created from the
    environment in the lifespan handler (reusing existing service wiring).
    """
    app = FastAPI(
        title="Fillip AI Blog Manager Dashboard",
        description="Modern web dashboard for the Fillip AI Blog Manager MCP",
        version="0.2.0",
        lifespan=lifespan,
    )
    app.state.provided_runtime = runtime

    # ---- Consistent JSON error responses ----
    @app.exception_handler(FillipError)
    async def fillip_error_handler(request: Request, exc: FillipError) -> JSONResponse:
        status_code, code = _status_for_error(exc)
        message = redact_text(str(exc), settings=_runtime_settings(request))
        log.warning(
            "%s %s failed: %s (%s)",
            request.method,
            request.url.path,
            code,
            message,
        )
        response = _error_response(status_code, code, message)
        if isinstance(exc, AuthLockedError):
            response.headers["Retry-After"] = str(exc.retry_after)
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = [
            {
                "loc": list(err.get("loc", [])),
                "msg": str(err.get("msg", "Invalid value")),
                "type": str(err.get("type", "validation_error")),
            }
            for err in exc.errors()
        ]
        first = errors[0]["msg"] if errors else "Invalid request."
        if errors and errors[0].get("loc"):
            first = f"{'.'.join(str(p) for p in errors[0]['loc'][1:]) or 'request'}: {first}"
        return _error_response(
            422, "request_validation_error", first, details=errors
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        message = str(exc.detail) if exc.detail else "Request failed."
        message = redact_text(message, settings=_runtime_settings(request))
        code = {
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            405: "method_not_allowed",
            409: "conflict",
            429: "rate_limited",
        }.get(exc.status_code, "http_error")
        return _error_response(exc.status_code, code, message)

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        settings = _runtime_settings(request)
        message = redact_text(str(exc), settings=settings)
        stack = "".join(traceback.format_tb(exc.__traceback__))
        stack = redact_text(stack, settings=settings)
        log.error(
            "Unhandled error on %s %s: %s (%s)\n%s",
            request.method,
            request.url.path,
            message,
            type(exc).__name__,
            stack,
        )
        return _error_response(
            500, "internal_error", "An unexpected error occurred. Check the server logs."
        )

    # ---- Security headers, rate limiting and admin auth ----
    rate_limit_enabled = os.environ.get("RATE_LIMIT_ENABLED", "1").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }
    rate_limiter = RateLimiter(enabled=rate_limit_enabled)

    def _apply_security_headers(response: Any, request: Request) -> None:
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
        if forwarded == "https" or getattr(request.url, "scheme", "") == "https":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )

    @app.middleware("http")
    async def security_auth_middleware(request: Request, call_next):
        path = request.url.path
        method = request.method
        category = rate_limiter.category(method, path)
        if category is not None:
            allowed, retry_after = rate_limiter.check(client_key(request), category)
            if not allowed:
                response = _error_response(
                    429,
                    "rate_limited",
                    "Too many requests. Please wait and try again.",
                )
                response.headers["Retry-After"] = str(retry_after)
                _apply_security_headers(response, request)
                return response

        runtime_obj = getattr(request.app.state, "runtime", None)
        auth_service = getattr(runtime_obj, "auth_service", None)
        is_public = method == "OPTIONS" or path in PUBLIC_PATHS

        # `ADMIN_TOKEN` (backend process environment) enables token-based admin
        # auth: a valid `X-Admin-Token` header or a session issued by
        # `/api/auth/login` with the same token authorizes protected routes.
        # Without `ADMIN_TOKEN` the dashboard runs without token protection
        # (local development), matching the documented behaviour.
        admin_token = os.environ.get("ADMIN_TOKEN", "").strip()
        auth_required = bool(admin_token)

        if not is_public and auth_required:
            if auth_service is None:
                response = _error_response(
                    503,
                    "authentication_unavailable",
                    "Dashboard sign-in is not available. Check the server database configuration.",
                )
                _apply_security_headers(response, request)
                return response

            admin = None
            cookie_value = request.cookies.get(SESSION_COOKIE_NAME) or ""
            if cookie_value:
                try:
                    admin = await auth_service.validate_session(cookie_value)
                except DatabaseUnavailableError:
                    response = _error_response(
                        503,
                        "database_unavailable",
                        "The authentication database is unavailable. Please try again.",
                    )
                    _apply_security_headers(response, request)
                    return response

            if admin is None:
                header_token = request.headers.get("x-admin-token", "").strip()
                if header_token and hmac.compare_digest(header_token, admin_token):
                    admin = _SimpleAdmin(
                        username="admin",
                        email="admin@fillip.local",
                        display_name="Administrator",
                    )

            if admin is None:
                response = _error_response(
                    401,
                    "unauthorized",
                    "Sign in to continue.",
                )
                _apply_security_headers(response, request)
                return response
            request.state.admin = admin

        response = await call_next(request)
        _apply_security_headers(response, request)
        return response

    # CORS is registered after the middleware above so it wraps errors too.
    # In production only explicitly configured origins are allowed; same-origin
    # requests through the bundled nginx frontend do not need CORS headers.
    configured_origins = [
        origin.strip()
        for origin in (os.environ.get("CORS_ORIGINS") or "").split(",")
        if origin.strip()
    ]
    app_env = "development"
    try:
        settings_for_cors = _create_settings()
        app_env = settings_for_cors.app_env
        configured_origins = configured_origins + [
            origin.strip()
            for origin in (settings_for_cors.cors_origins or "").split(",")
            if origin.strip()
        ]
    except Exception:  # noqa: BLE001 - CORS should not block app creation
        pass
    if app_env == "production":
        allowed_origins = sorted(set(configured_origins))
    else:
        allowed_origins = sorted(
            set(
                configured_origins
                + [
                    "http://localhost:5173",
                    "http://127.0.0.1:5173",
                    "http://localhost:3000",
                    "http://127.0.0.1:3000",
                ]
            )
        )
    log.info("CORS origins: %s", allowed_origins)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["*"],
    )

    # ---- Health and readiness ----
    @app.get("/api/health", tags=["root"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "dashboard"}

    @app.get("/api/ready", tags=["root"])
    async def readiness(request: Request) -> JSONResponse:
        runtime_obj = getattr(request.app.state, "runtime", None)
        checks: dict[str, str] = {}
        ready = True
        if runtime_obj is None:
            checks["runtime"] = "not initialized"
            ready = False
        else:
            checks["runtime"] = "ok"
            settings = runtime_obj.settings
            storage_ok = True
            for raw_path in (
                settings.settings_store_path,
                settings.social_store_path,
                settings.blog_schedule_store_path,
                settings.autopilot_store_path,
                settings.seo_optimizer_store_path,
                settings.blog_import_store_path,
                settings.mock_cms_path,
            ):
                if not raw_path:
                    continue
                directory = Path(raw_path).expanduser().parent
                if not directory.exists() or not os.access(directory, os.W_OK):
                    storage_ok = False
                    break
            checks["storage"] = "ok" if storage_ok else "not writable"
            ready = ready and storage_ok
            auth_service = getattr(runtime_obj, "auth_service", None)
            if auth_service is None:
                checks["database"] = "not initialized"
                ready = False
            else:
                try:
                    db_health = await auth_service.health()
                    db_ok = db_health.get("status") == "ok"
                except Exception:  # noqa: BLE001 - safe readiness status
                    db_ok = False
                checks["database"] = "ok" if db_ok else "unavailable"
                ready = ready and db_ok
        payload: dict[str, Any] = {
            "status": "ready" if ready else "not_ready",
            "service": "dashboard",
            "checks": checks,
        }
        if runtime_obj is not None:
            settings = runtime_obj.settings
            payload["ai_provider"] = settings.ai_provider
            payload["ai_configured"] = (
                settings.claude_configured
                if settings.ai_provider == "claude"
                else settings.gemini_configured
                if settings.ai_provider == "gemini"
                else bool(settings.ollama_base_url.strip())
            )
            payload["cms_mode"] = settings.cms_mode
            payload["social_mode"] = settings.social_mode
        return JSONResponse(
            status_code=200 if ready else 503,
            content=payload,
        )

    # ---- Administrator session authentication ----
    @app.get("/api/auth/status", tags=["auth"])
    async def auth_status(request: Request) -> Any:
        runtime_obj = getattr(request.app.state, "runtime", None)
        auth_service = getattr(runtime_obj, "auth_service", None)
        if auth_service is None:
            return {
                "auth_required": True,
                "authenticated": False,
                "setup_required": True,
            }
        setup_required = bool(await auth_service.setup_required())
        cookie_value = request.cookies.get(SESSION_COOKIE_NAME) or ""
        admin = None
        if cookie_value:
            admin = await auth_service.validate_session(cookie_value, touch=False)
        payload: dict[str, Any] = {
            "auth_required": True,
            "authenticated": admin is not None,
            "setup_required": setup_required,
        }
        if admin is not None:
            payload["admin"] = {
                "email": admin.email,
                "username": admin.username,
                "display_name": admin.display_name,
            }
        return payload

    @app.post("/api/auth/login", tags=["auth"])
    async def auth_login(payload: LoginRequest, request: Request) -> Any:
        runtime_obj = getattr(request.app.state, "runtime", None)
        auth_service = getattr(runtime_obj, "auth_service", None)
        if auth_service is None:
            return _error_response(
                503,
                "authentication_unavailable",
                "Dashboard sign-in is not available. Check the server database configuration.",
            )
        admin_token = os.environ.get("ADMIN_TOKEN", "").strip()

        if payload.token.strip():
            # Token-based login with ADMIN_TOKEN. Bypasses setup_required because
            # a bootstrap administrator is created on first use. Never echoes the
            # token back in the response.
            if not admin_token or not hmac.compare_digest(payload.token, admin_token):
                log.warning("Dashboard token login failed from %s", client_key(request))
                return _error_response(401, "unauthorized", "Invalid admin token.")
            try:
                result = await auth_service.authenticate_with_token(payload.token)
            except Exception as exc:  # noqa: BLE001 - never leak auth internals
                message = redact_text(
                    str(exc), settings=_runtime_settings(request)
                ) or "Token login failed."
                return _error_response(500, "internal_error", message)
            if result is None:
                return _error_response(401, "unauthorized", "Invalid admin token.")
        else:
            try:
                result = await auth_service.authenticate(
                    payload.login_identifier(),
                    payload.password,
                    ip_address=client_key(request),
                    user_agent=request.headers.get("user-agent", ""),
                )
            except AuthLockedError as exc:
                log.warning("Dashboard login temporarily locked from %s", client_key(request))
                response = _error_response(429, "rate_limited", str(exc))
                response.headers["Retry-After"] = str(exc.retry_after)
                return response
            except InvalidCredentialsError as exc:
                log.warning("Dashboard login failed from %s", client_key(request))
                return _error_response(401, "unauthorized", str(exc))
        ttl = result.ttl_seconds or resolve_session_ttl(runtime_obj)
        response = JSONResponse(
            {
                "success": True,
                "auth_required": True,
                "authenticated": True,
                "expires_at": result.expires_at.isoformat() + "Z",
                "admin": {
                    "email": result.admin.email,
                    "username": result.admin.username,
                    "display_name": result.admin.display_name,
                },
            }
        )
        response.set_cookie(
            SESSION_COOKIE_NAME,
            result.token,
            max_age=ttl,
            httponly=True,
            samesite="lax",
            secure=cookie_should_be_secure(request, runtime_obj),
            path="/",
        )
        log.info("Dashboard administrator signed in from %s", client_key(request))
        return response

    @app.post("/api/auth/logout", tags=["auth"])
    async def auth_logout(request: Request) -> Any:
        runtime_obj = getattr(request.app.state, "runtime", None)
        auth_service = getattr(runtime_obj, "auth_service", None)
        cookie_value = request.cookies.get(SESSION_COOKIE_NAME) or ""
        revoke_failed = False
        if auth_service is not None and cookie_value:
            try:
                await auth_service.revoke_session(cookie_value)
            except DatabaseUnavailableError:
                revoke_failed = True
                log.warning("Could not revoke server session during logout")
        if revoke_failed:
            response = _error_response(
                503,
                "database_unavailable",
                "Signed out locally, but the session could not be revoked. Please try again.",
            )
        else:
            response = JSONResponse({"success": True, "authenticated": False})
        response.delete_cookie(
            SESSION_COOKIE_NAME,
            path="/",
            httponly=True,
            samesite="lax",
            secure=cookie_should_be_secure(request, runtime_obj),
        )
        return response

    # ---- Include API routers ----
    from . import (
        analytics,
        automations,
        autopilot,
        blog,
        blog_import,
        blog_schedule,
        scheduled_posts,
        seo,
        seo_optimizer,
        social,
    )
    from . import settings as settings_api

    # Static sub-routers are registered before `/{blog_id}` routes.
    app.include_router(blog_import.router, prefix="/api/blogs/import", tags=["blogs"])
    app.include_router(blog_schedule.router, prefix="/api/blogs/schedule", tags=["blogs"])
    app.include_router(blog.router, prefix="/api/blogs", tags=["blogs"])
    app.include_router(seo.router, prefix="/api/seo", tags=["seo"])
    app.include_router(
        seo_optimizer.router,
        prefix="/api/seo-optimizer",
        tags=["seo-optimizer"],
    )
    app.include_router(social.router, prefix="/api/social", tags=["social"])
    app.include_router(scheduled_posts.router, prefix="/api/scheduled-posts", tags=["scheduled-posts"])
    app.include_router(automations.router, prefix="/api/automations", tags=["automations"])
    app.include_router(autopilot.router, prefix="/api/autopilot", tags=["autopilot"])
    app.include_router(analytics.router, prefix="/api/analytics", tags=["analytics"])
    app.include_router(settings_api.router, prefix="/api/settings", tags=["settings"])

    # ---- Root ----
    @app.get("/", include_in_schema=False)
    async def root() -> JSONResponse:
        return JSONResponse({"message": "Fillip AI Blog Manager Dashboard API"})

    return app
