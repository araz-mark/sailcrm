import os
import json
import logging
from urllib.parse import parse_qsl, quote_plus, urlencode, urlparse, urlunparse
from typing import Optional, Dict, Any, List, Union
from pydantic import Field, field_validator, model_validator, ValidationInfo, AliasChoices
from pydantic_settings import BaseSettings, SettingsConfigDict
from enum import Enum
from dotenv import load_dotenv


class Environment(str, Enum):
    """Application environment types."""
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"
    TESTING = "testing"


class DatabaseConfig(BaseSettings):
    """Database settings for Supabase (pooler or direct).

    Supabase pooler host (e.g. ``aws-*.pooler.supabase.com``):
    - Port **5432** = **Session pooler** (shared pooler; IPv4-only path in Supabase UI).
    - Port **6543** = **Transaction pooler** (PgBouncer transaction mode).

    Use **5432** unless you intentionally use transaction mode (then set ``DB_PORT=6543``).
    """

    # Pydantic v2: use SettingsConfigDict; inner ``class Config`` env_prefix is unreliable.
    model_config = SettingsConfigDict(env_prefix="DB_", extra="ignore")

    # Supabase pooler credentials (or direct connection to db.*.supabase.co).
    # When ``DB_DATABASE_URL`` is set (e.g. Cloud Run secrets), discrete fields may be omitted.
    user: Optional[str] = Field(default=None, description="Database user")
    password: Optional[str] = Field(default=None, description="Database password")
    host: Optional[str] = Field(default=None, description="Database host")
    port: int = Field(
        default=5432,
        description="5432=Supabase session pooler; 6543=transaction pooler; 5432=direct db host",
    )
    dbname: str = Field(default="postgres", description="Database name")
    service_key: Optional[str] = Field(
        default=None,
        description="Legacy Supabase service_role JWT (phasing out; use SUPABASE_SECRET_KEY)",
    )
    jwt_token: Optional[str] = Field(
        default=None,
        description="Legacy Supabase JWT secret for symmetric verification (phasing out; prefer JWKS)",
    )
    supabase_publishable_key: Optional[str] = Field(
        default=None,
        description="Supabase publishable API key (sb_publishable_...)",
    )
    supabase_secret_key: Optional[str] = Field(
        default=None,
        description="Supabase secret API key (sb_secret_...); preferred over legacy service_role JWT",
    )
    
    # Connection Pool Settings
    # Reduced pool_size to stay under Supabase pooler connection limits
    # With async FastAPI, 3 connections can handle 50+ concurrent users
    pool_size: int = Field(default=3, description="Connection pool size")
    max_overflow: int = Field(default=0, description="Max overflow connections")
    pool_timeout: int = Field(default=30, description="Pool timeout in seconds")
    pool_recycle: int = Field(default=300, description="Connection recycle time in seconds (5 minutes)")
    pool_pre_ping: bool = Field(default=True, description="Test connections before using")
    pool_use_lifo: bool = Field(default=True, description="Use LIFO for connection pool (reuse recent connections)")
    
    # Legacy URL (for compatibility)
    database_url: Optional[str] = Field(default=None, description="Legacy database URL")

    @model_validator(mode="before")
    @classmethod
    def _database_url_from_env(cls, data: Any) -> Any:
        """Bind ``DB_DATABASE_URL`` / ``DATABASE_URL`` and discrete ``DB_*`` from the process env.

        Railway does not ship ``.env.production`` in the image — credentials must be
        service variables on the backend service (or Shared Variables shared with it).
        """
        if not isinstance(data, dict):
            return data
        merged = dict(data)

        def _env(*names: str) -> str:
            for name in names:
                raw = os.environ.get(name)
                if raw is not None and str(raw).strip():
                    return str(raw).strip()
            return ""

        if not str(merged.get("database_url") or "").strip():
            url = _env("DB_DATABASE_URL", "DATABASE_URL")
            if url:
                merged["database_url"] = url
        if not str(merged.get("user") or "").strip():
            user = _env("DB_USER")
            if user:
                merged["user"] = user
        if not str(merged.get("password") or "").strip():
            password = _env("DB_PASSWORD")
            if password:
                merged["password"] = password
        if not str(merged.get("host") or "").strip():
            host = _env("DB_HOST")
            if host:
                merged["host"] = host
        return merged

    @model_validator(mode="before")
    @classmethod
    def _legacy_db_name_env(cls, data: Any) -> Any:
        """Support ``DB_NAME`` (env.template / GitHub) as well as ``DB_DBNAME`` for field ``dbname``."""
        if not isinstance(data, dict):
            return data
        merged = dict(data)
        if os.environ.get("DB_DBNAME"):
            return merged
        legacy = os.environ.get("DB_NAME")
        if legacy is not None and legacy != "":
            merged["dbname"] = legacy
        return merged

    @model_validator(mode="before")
    @classmethod
    def _supabase_platform_keys_from_env(cls, data: Any) -> Any:
        """Load ``SUPABASE_*`` keys (no ``DB_`` prefix) into DatabaseConfig."""
        if not isinstance(data, dict):
            return data
        merged = dict(data)
        if not merged.get("supabase_publishable_key"):
            pk = os.environ.get("SUPABASE_PUBLISHABLE_KEY") or os.environ.get(
                "DB_SUPABASE_PUBLISHABLE_KEY"
            )
            if pk:
                merged["supabase_publishable_key"] = pk
        if not merged.get("supabase_secret_key"):
            sk = os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get(
                "DB_SUPABASE_SECRET_KEY"
            )
            if sk:
                merged["supabase_secret_key"] = sk
        return merged

    @model_validator(mode="after")
    def _require_url_or_discrete_credentials(self) -> "DatabaseConfig":
        """Allow Cloud Run / secrets that only set ``DB_DATABASE_URL`` (no discrete DB_* parts)."""
        url = (self.database_url or "").strip()
        if url:
            return self
        if self.user and self.password and self.host:
            return self

        def _flag(name: str) -> str:
            raw = os.environ.get(name)
            return "set" if raw is not None and str(raw).strip() else "missing"

        raise ValueError(
            "Set DB_DATABASE_URL or all of DB_USER, DB_PASSWORD, and DB_HOST on the "
            "Railway backend service (Variables tab of this service, or Shared Variables "
            "shared with it). Docker .env files are not copied into the image. "
            f"DB_DATABASE_URL={_flag('DB_DATABASE_URL')} "
            f"DATABASE_URL={_flag('DATABASE_URL')} "
            f"DB_USER={_flag('DB_USER')} "
            f"DB_PASSWORD={_flag('DB_PASSWORD')} "
            f"DB_HOST={_flag('DB_HOST')}."
        )

    @model_validator(mode="after")
    def _require_supabase_elevated_key(self) -> "DatabaseConfig":
        """Postgres uses DB user/password; Supabase REST/admin needs one elevated credential."""
        if not self.effective_supabase_secret_key:
            raise ValueError(
                "Set SUPABASE_SECRET_KEY or DB_SERVICE_KEY (legacy service_role JWT) "
                "for Supabase API access."
            )
        return self

    @property
    def effective_supabase_secret_key(self) -> Optional[str]:
        """Elevated Supabase API credential: prefer ``sb_secret_...``, else legacy service_role JWT."""
        if self.supabase_secret_key and self.supabase_secret_key.strip():
            return self.supabase_secret_key.strip()
        if self.service_key and self.service_key.strip():
            return self.service_key.strip()
        return None

    @property
    def effective_publishable_key(self) -> Optional[str]:
        """Public Supabase API key (``sb_publishable_...``) when configured."""
        if self.supabase_publishable_key and self.supabase_publishable_key.strip():
            return self.supabase_publishable_key.strip()
        return None

    @property
    def effective_jwt_secret(self) -> Optional[str]:
        """Legacy symmetric JWT secret for verifying Supabase-issued JWTs, if present."""
        if self.jwt_token and self.jwt_token.strip():
            return self.jwt_token.strip()
        return None
    
    @field_validator("host")
    @classmethod
    def clean_host(cls, v: Optional[str]) -> Optional[str]:
        """Clean host string, removing port if present."""
        if not v:
            return v
        if ":" in v:
            # If host is in format host:port, strip the port
            # This handles cases where user accidentally includes port in DB_HOST
            return v.split(":")[0]
        return v
    
    def get_connection_url(self) -> str:
        """Get the constructed database connection URL.

        Merges sslmode and connect_timeout into query string. Supabase (remote) requires
        sslmode=require; libpq connect_timeout avoids hanging until pool timeout on bad routes.
        """
        def _merge_postgres_params(connection_url: str) -> str:
            parsed = urlparse(connection_url.strip())
            host = (parsed.hostname or "").lower()
            is_local = host in ("localhost", "127.0.0.1", "::1") or host.endswith(
                ".internal"
            )
            q = dict(parse_qsl(parsed.query, keep_blank_values=True))
            # Remote Postgres (e.g. Supabase): require TLS; sslmode=disable causes hangs/failures.
            if not is_local:
                if q.get("sslmode", "").lower() in ("disable", "allow", "prefer", ""):
                    q["sslmode"] = "require"
                elif "sslmode" not in q:
                    q["sslmode"] = "require"
            elif "sslmode" not in q:
                pass
            if "connect_timeout" not in q:
                q["connect_timeout"] = "15"
            new_query = urlencode(q)
            return urlunparse(
                (
                    parsed.scheme,
                    parsed.netloc,
                    parsed.path,
                    parsed.params,
                    new_query,
                    parsed.fragment,
                )
            )

        if self.database_url:
            return _merge_postgres_params(self.database_url)

        assert self.user is not None and self.password is not None and self.host is not None
        user = quote_plus(self.user)
        password = quote_plus(self.password)
        base = f"postgresql://{user}:{password}@{self.host}:{self.port}/{self.dbname}"
        return _merge_postgres_params(base)

    def get_connection_params(self) -> Dict[str, Any]:
        """Get connection parameters for psycopg."""
        if self.database_url and self.database_url.strip():
            p = urlparse(self.database_url.strip())
            path_part = (p.path or "").lstrip("/")
            db_from_url = path_part.split("/")[0] if path_part else self.dbname
            return {
                "user": p.username or self.user or "",
                "password": p.password or self.password or "",
                "host": (p.hostname or self.host or ""),
                "port": p.port if p.port else self.port,
                "dbname": db_from_url or self.dbname,
                # Resolved credentials for callers that integrate with Supabase HTTP APIs:
                "service_key": self.effective_supabase_secret_key,
                "jwt_token": self.effective_jwt_secret,
                "supabase_publishable_key": self.effective_publishable_key,
                "supabase_secret_key": self.supabase_secret_key.strip()
                if self.supabase_secret_key
                else None,
            }
        return {
            "user": self.user,
            "password": self.password,
            "host": self.host,
            "port": self.port,
            "dbname": self.dbname,
            # Resolved credentials for callers that integrate with Supabase HTTP APIs:
            "service_key": self.effective_supabase_secret_key,
            "jwt_token": self.effective_jwt_secret,
            "supabase_publishable_key": self.effective_publishable_key,
            "supabase_secret_key": self.supabase_secret_key.strip()
            if self.supabase_secret_key
            else None,
        }


class RedisConfig(BaseSettings):
    """Redis configuration for caching and messaging."""

    model_config = SettingsConfigDict(env_prefix="REDIS_", extra="ignore")

    host: str = Field(default="localhost", description="Redis host")
    port: int = Field(default=6379, description="Redis port")
    password: Optional[str] = Field(default=None, description="Redis password")
    ssl: bool = Field(default=False, description="Use SSL for Redis connection")
    ssl_cert_reqs: str = Field(default="none", description="SSL certificate requirements (none, optional, required)")
    db: int = Field(default=0, description="Redis database number")
    url: Optional[str] = Field(
        default=None,
        description="Optional full Redis URL (e.g. Upstash rediss://). Overrides host/port when set.",
    )

    # Connection settings
    max_connections: int = Field(default=10, description="Max Redis connections")
    socket_timeout: int = Field(default=5, description="Socket timeout")
    socket_connect_timeout: int = Field(default=5, description="Socket connect timeout")

    @field_validator("host", mode="before")
    @classmethod
    def _normalize_host(cls, v: Any) -> Any:
        """Strip accidental URL schemes (e.g. Upstash console copies ``https://host``)."""
        if not isinstance(v, str):
            return v
        host = v.strip()
        for prefix in ("rediss://", "redis://", "https://", "http://"):
            if host.lower().startswith(prefix):
                host = host[len(prefix) :]
                break
        return host.rstrip("/")

    @field_validator("password", mode="before")
    @classmethod
    def _empty_password_to_none(cls, v: Any) -> Any:
        if v == "":
            return None
        if isinstance(v, str):
            return v.strip() or None
        return v

    @field_validator("ssl", mode="before")
    @classmethod
    def _coerce_ssl_bool(cls, v: Any) -> Any:
        if v is None or v == "":
            return False
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            return v.strip().lower() in ("1", "true", "yes", "on")
        return bool(v)

    @field_validator("port", mode="before")
    @classmethod
    def _coerce_port(cls, v: Any) -> Any:
        if v is None or v == "":
            return 6379
        return v

    @property
    def redis_url(self) -> str:
        """Construct Redis URL from components (or the explicit ``url`` override)."""
        if self.url:
            return self.url
        schema = "rediss" if self.ssl else "redis"
        auth = f":{self.password}@" if self.password else ""
        return f"{schema}://{auth}{self.host}:{self.port}/{self.db}"


class AuthConfig(BaseSettings):
    """Authentication and authorization configuration."""

    model_config = SettingsConfigDict(env_prefix="AUTH_", extra="ignore")

    # JWT Configuration — user-facing tokens
    jwt_secret_key: str = Field(..., description="JWT secret key for user tokens")
    jwt_algorithm: str = Field(default="HS256", description="JWT algorithm")
    jwt_access_token_expire_minutes: int = Field(default=30, description="Access token expiry")
    jwt_refresh_token_expire_days: int = Field(default=7, description="Refresh token expiry")

    # OAuth Configuration (Optional for now)
    google_client_id: Optional[str] = Field(default=None, description="Google OAuth client ID")
    google_client_secret: Optional[str] = Field(default=None, description="Google OAuth client secret")
    facebook_app_id: Optional[str] = Field(default=None, description="Facebook app ID")
    facebook_app_secret: Optional[str] = Field(default=None, description="Facebook app secret")
    
    # Password Policy
    password_min_length: int = Field(default=8, description="Minimum password length")
    password_require_uppercase: bool = Field(default=True, description="Require uppercase letters")
    password_require_lowercase: bool = Field(default=True, description="Require lowercase letters")
    password_require_numbers: bool = Field(default=True, description="Require numbers")
    password_require_special_chars: bool = Field(default=True, description="Require special characters")

    @field_validator("jwt_secret_key")
    @classmethod
    def _jwt_secret_non_empty(cls, v: str) -> str:
        if not (v and str(v).strip()):
            raise ValueError(
                "AUTH_JWT_SECRET_KEY is missing or empty. Add it in GitHub Actions secrets and redeploy."
            )
        return v


class MicroserviceConfig(BaseSettings):
    """Microservice-specific configuration."""

    model_config = SettingsConfigDict(env_prefix="SERVICE_", extra="ignore")

    service_name: str = Field(default="core", description="Name of the microservice")
    service_version: str = Field(default="1.0.0", description="Service version")
    service_port: int = Field(default=8000, description="Service port")
    service_host: str = Field(default="0.0.0.0", description="Service host")


class ObservabilityConfig(BaseSettings):
    """Observability and monitoring configuration."""

    model_config = SettingsConfigDict(env_prefix="OBSERVABILITY_", extra="ignore")

    # Logging
    log_level: str = Field(default="INFO", description="Logging level")
    log_format: str = Field(default="json", description="Log format (json/text)")
    enable_structured_logging: bool = Field(default=True, description="Enable structured logging")
    
    # Tracing
    jaeger_endpoint: Optional[str] = Field(default=None, description="Jaeger tracing endpoint")
    enable_tracing: bool = Field(default=False, description="Enable distributed tracing")
    trace_sample_rate: float = Field(default=0.1, description="Trace sampling rate")
    
    # Metrics
    prometheus_port: int = Field(default=9090, description="Prometheus metrics port")
    enable_metrics: bool = Field(default=True, description="Enable metrics collection")
    
    # Health Checks
    health_check_interval: int = Field(default=30, description="Health check interval in seconds")
    enable_health_checks: bool = Field(default=True, description="Enable health checks")


class SecurityConfig(BaseSettings):
    """Security configuration."""

    model_config = SettingsConfigDict(env_prefix="SECURITY_", extra="ignore")

    # CORS Configuration
    cors_origins: Union[str, List[str]] = Field(
        default=["http://localhost:3000", "http://localhost:5173", "http://localhost:3001"], 
        description="Allowed CORS origins"
    )
    cors_allow_credentials: bool = Field(default=True, description="Allow credentials in CORS")
    cors_allow_methods: Union[str, List[str]] = Field(
        default=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"], 
        description="Allowed CORS methods"
    )
    cors_allow_headers: Union[str, List[str]] = Field(default=["*"], description="Allowed CORS headers")

    # Trusted Host (Host header validation — API Gateway / outward-facing APIs)
    trusted_hosts: Union[str, List[str]] = Field(
        default=["localhost", "127.0.0.1", "[::1]"],
        description=(
            "Allowed HTTP Host header values (hostname only, no scheme). "
            "Browsers hitting the gateway use the API hostname (e.g. crm.*); "
            "CORS is controlled separately via cors_origins."
        ),
    )
    
    # Rate Limiting
    rate_limit_requests: int = Field(default=100, description="Rate limit requests per minute")
    rate_limit_window: int = Field(default=60, description="Rate limit window in seconds")
    
    # Auth endpoint rate limits (requests per minute)
    auth_login_limit: int = Field(default=15, description="Login requests per minute")
    auth_refresh_limit: int = Field(default=20, description="Token refresh requests per minute")

    # Distributed rate limiting (shared Redis across replicas)
    rate_limit_use_redis: bool = Field(
        default=True,
        description="Use Redis for rate-limit counters so limits apply across all instances",
    )
    rate_limit_redis_key_prefix: str = Field(
        default="sial:ratelimit:v1",
        description="Prefix for Redis keys used by RateLimitMiddleware",
    )

    # Account lockout (shared Redis across replicas — API gateway auth)
    account_lockout_use_redis: bool = Field(
        default=True,
        description="Store failed-login counters and lockout state in Redis",
    )
    account_lockout_redis_key_prefix: str = Field(
        default="sial:account_lockout:v1",
        description="Prefix for Redis keys used by AccountLockoutManager",
    )

    # HTTP / uploads (API Gateway — large JSON bodies, e.g. inline base64 documents)
    max_request_body_bytes: int = Field(
        default=31 * 1024 * 1024,
        ge=64 * 1024,
        description="Maximum request body size in bytes (stay below the 32 MiB proxy limit)",
    )

    # Security Headers
    enable_security_headers: bool = Field(default=True, description="Enable security headers")
    content_security_policy: str = Field(
        default="default-src 'self'; style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com;", 
        description="Content Security Policy"
    )
    
    # CSRF Protection
    enable_csrf: bool = Field(default=False, description="Enable CSRF protection (Recommended False for JWT/LocalStorage auth)")
    
    @model_validator(mode="after")
    def _reject_trusted_hosts_wildcard(self) -> "SecurityConfig":
        """Disallow '*' in trusted_hosts — that restores allow-all Host validation bypass."""
        for host in self.trusted_hosts:
            if str(host).strip() == "*":
                raise ValueError(
                    "SECURITY_TRUSTED_HOSTS must not contain '*'. "
                    "List explicit API hostnames (e.g. crm.example.com)."
                )
        return self

    @field_validator("cors_origins", "cors_allow_methods", "cors_allow_headers", "trusted_hosts", mode="before")
    @classmethod
    def parse_json_list(
        cls, v: Union[str, List[str]], info: ValidationInfo
    ) -> Union[str, List[str]]:
        """Parse JSON array string from environment variable or return list directly."""
        if isinstance(v, str) and not v.strip():
            if info.field_name == "cors_origins":
                return ["http://localhost:3000", "http://localhost:5173", "http://localhost:3001"]
            if info.field_name == "cors_allow_methods":
                return ["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"]
            if info.field_name == "cors_allow_headers":
                return ["*"]
            if info.field_name == "trusted_hosts":
                return ["localhost", "127.0.0.1", "[::1]"]
        if isinstance(v, str):
            try:
                # Try to parse as JSON array
                parsed = json.loads(v)
                if isinstance(parsed, list):
                    return [str(item) for item in parsed]
                # If it's a single string, return as list
                return [v]
            except (json.JSONDecodeError, ValueError):
                # If not valid JSON, treat as comma-separated string
                return [item.strip() for item in v.split(',') if item.strip()]
        return v if isinstance(v, list) else [v]

    @field_validator("trusted_hosts", mode="after")
    @classmethod
    def _normalize_trusted_hosts(cls, v: List[Any]) -> List[str]:
        """Strip entries; empty list falls back to safe local defaults."""
        out = [str(h).strip() for h in v if str(h).strip()]
        if not out:
            return ["localhost", "127.0.0.1", "[::1]"]
        return out


class SupabaseStorageConfig(BaseSettings):
    """Supabase Storage configuration for client documents."""

    model_config = SettingsConfigDict(extra="ignore")

    url: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("SUPABASE_URL", "url"),
        description="Supabase project URL (https://<ref>.supabase.co)",
    )
    storage_bucket: str = Field(
        default="client-documents",
        validation_alias=AliasChoices(
            "SUPABASE_STORAGE_BUCKET",
            "MEDIA_SUPABASE_STORAGE_BUCKET",
            "storage_bucket",
        ),
        description="Supabase Storage bucket for client documents",
    )
    signed_url_expiry_seconds: int = Field(
        default=3600,
        validation_alias=AliasChoices(
            "SUPABASE_STORAGE_SIGNED_URL_EXPIRY_SECONDS",
            "signed_url_expiry_seconds",
        ),
        ge=60,
        le=86400,
        description="Default signed URL lifetime in seconds",
    )

    @model_validator(mode="before")
    @classmethod
    def _load_from_env(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        merged = dict(data)
        if not merged.get("url"):
            raw = os.environ.get("SUPABASE_URL")
            if raw and str(raw).strip():
                merged["url"] = str(raw).strip().rstrip("/")
        return merged


class MediaConfig(BaseSettings):
    """Media file configuration for uploads and storage."""

    model_config = SettingsConfigDict(env_prefix="MEDIA_", extra="ignore")

    # Storage Configuration
    media_root: str = Field(default="backend/media", description="Base directory for media files")
    media_url: str = Field(default="/media", description="URL prefix for serving media files")
    storage_backend: str = Field(
        default="supabase",
        description="Storage backend (supabase; 'local' is an offline-only opt-in)",
    )
    serve_files: bool = Field(default=False, description="Whether to serve files via FastAPI (local mode only)")
    
    # File Upload Settings
    max_file_size: int = Field(default=10, description="Maximum file size in MB")
    allowed_extensions: str = Field(
        default="jpg,jpeg,png,gif,webp",
        description="Comma-separated list of allowed file extensions"
    )
    
    # Storage backend is Supabase Storage (see SUPABASE_* settings below/above).
    # GCP Cloud Storage support was retired with the old deployment.
    
    def get_allowed_extensions_list(self) -> List[str]:
        """Get allowed extensions as a list."""
        return [ext.strip().lower() for ext in self.allowed_extensions.split(",") if ext.strip()]
    
    def get_max_file_size_bytes(self) -> int:
        """Get maximum file size in bytes."""
        return self.max_file_size * 1024 * 1024  # Convert MB to bytes


class CalendlyConfig(BaseSettings):
    """Calendly Scheduling API credentials for the website booking wizard.

    The Personal Access Token is server-only: it never reaches the browser, so
    the public endpoints proxy availability and create the invitee themselves
    (BookCallStrategy.md §7). One 30-minute event type is used for every meeting
    method; the method only selects the ``location`` sent with the invitee.
    ``CALENDLY_ENABLED=false`` leaves the site working by falling back to the
    public Calendly link, which is why this is a feature flag and not a hard
    dependency.
    """

    model_config = SettingsConfigDict(env_prefix="CALENDLY_", extra="ignore")

    enabled: bool = Field(default=False, description="Master switch; the UI falls back to Calendly when off")
    api_token: Optional[str] = Field(default=None, description="Personal Access Token (server-only)")
    organization_uri: Optional[str] = Field(default=None, description="https://api.calendly.com/organizations/...")
    event_type_uri: Optional[str] = Field(default=None, description="The single 30-minute discovery call")
    duration_minutes: int = Field(default=30, description="Display only; the event type is authoritative")
    timezone: str = Field(default="Europe/London", description="Zone every slot is displayed in")
    availability_ttl_seconds: int = Field(default=45, description="In-process availability cache TTL")
    request_timeout_seconds: float = Field(default=8.0, description="Per-request timeout for the Calendly client")

    # method -> Calendly location kind. None means "send no location and use the
    # event type's default". Calendly answers 400 when a kind is not configured
    # on the event type, which the booking service handles by booking without a
    # location and recording ``location_fallback``.
    location_phone: Optional[str] = Field(default=None, description="Location kind for a phone call, when configured")
    location_teams: str = Field(default="microsoft_teams_conference", description="Location kind for Microsoft Teams")
    location_zoom: str = Field(default="zoom_conference", description="Location kind for Zoom")
    location_phone_value: Optional[str] = Field(
        default=None,
        description="Dial-in value, set only for inbound_call / custom kinds",
    )

    # --- Calendly sync and webhooks (BookCallStrategy.md §6.2) ----------------
    # Signing key we generate and register when creating the webhook
    # subscription. Calendly is write-only about it, so this stored copy is the
    # only thing that can verify ``Calendly-Webhook-Signature``.
    webhook_signing_key: Optional[str] = Field(
        default=None,
        description="Shared secret used to verify Calendly-Webhook-Signature",
    )
    # Public HTTPS callback URL registered with Calendly (setup script only;
    # the running API just verifies whatever arrives at the webhook route).
    webhook_url: Optional[str] = Field(
        default=None,
        description="Public HTTPS callback URL registered with Calendly",
    )
    # Periodic reconciliation sweep: imports meetings booked directly in
    # Calendly and catches up on cancellations/reschedules missed by webhooks.
    sync_enabled: bool = Field(
        default=False,
        description="Periodically reconcile bookings with Calendly",
    )
    sync_interval_seconds: int = Field(
        default=300,
        description="Seconds between background reconciliation sweeps",
    )
    sync_past_days: int = Field(
        default=30,
        description="How far back the sweep looks for Calendly events",
    )
    sync_future_days: int = Field(
        default=90,
        description="How far ahead the sweep looks for Calendly events",
    )

    @field_validator(
        "api_token",
        "organization_uri",
        "event_type_uri",
        "webhook_signing_key",
        "webhook_url",
        mode="before",
    )
    @classmethod
    def _clean_optional_text(cls, v: Any) -> Any:
        # A pasted token or key often carries quotes or a trailing newline.
        if not isinstance(v, str):
            return v
        cleaned = v.strip().strip('"').strip("'").strip()
        return cleaned or None

    @property
    def is_ready(self) -> bool:
        """True when a booking can actually be created (switch on, token and event type set)."""
        token = (self.api_token or "").strip()
        event_type = (self.event_type_uri or "").strip()
        return bool(self.enabled and token and event_type)

    @property
    def is_webhook_ready(self) -> bool:
        """True when an incoming delivery can be verified (signing key present)."""
        return bool((self.webhook_signing_key or "").strip())

    @property
    def is_sync_ready(self) -> bool:
        """True when the sweep has both a token and an organization to read."""
        return bool(
            self.enabled
            and (self.api_token or "").strip()
            and (self.organization_uri or "").strip()
        )


class RecaptchaConfig(BaseSettings):
    """reCAPTCHA v3 verdict, verified server-side for the booking confirm.

    A booking creates a real calendar event, so this is the most abuse-sensitive
    public surface we own: the score is checked here rather than delegated to a
    form vendor. The site key is public and ships in ``website/data/site.json``;
    only the secret lives on the server.
    """

    model_config = SettingsConfigDict(env_prefix="RECAPTCHA_", extra="ignore")

    secret_key: Optional[str] = Field(default=None, description="Server-side secret; production-blocking")
    score_min: float = Field(default=0.5, description="Minimum v3 score accepted")
    verify_url: str = Field(
        default="https://www.google.com/recaptcha/api/siteverify",
        description="Google Siteverify endpoint",
    )
    timeout_seconds: float = Field(default=3.0, description="Siteverify timeout; never slow a booking down")

    @field_validator("secret_key", mode="before")
    @classmethod
    def _clean_secret(cls, v: Any) -> Optional[str]:
        """Drop surrounding quotes and whitespace from a pasted secret.

        A secret copied out of the Google console, a password manager or a
        chat message often arrives quoted or with a trailing newline; Google
        then answers ``invalid-input-secret`` and every booking is refused
        even though the operator believes the value is set.
        """
        if not isinstance(v, str):
            return v
        cleaned = v.strip().strip('"').strip("'").strip()
        return cleaned or None

    @property
    def is_configured(self) -> bool:
        """True when a token can be verified (a secret is present)."""
        return bool((self.secret_key or "").strip())


class GeoIPConfig(BaseSettings):
    """City-level visitor location for the website lead intake.

    The enquiry forms ask for a name, an email and a message; nothing says where
    in the country the visitor is, so staff learn it on the first call. Intake
    resolves it once from the caller's address instead and stores it beside the
    rest of the machine context on ``form_submissions``.

    Cloudflare's ``CF-IPCity`` block is read first when the request arrives
    through the proxy: it is exact, free and already on the request. Anything
    else costs one HTTPS lookup (``ipapi.co`` by default, no key, ~1k/day on the
    free tier), cached per address so a retry or an office NAT is not billed
    twice. The lookup is best-effort by design — a timeout, an exhausted quota
    or an unreadable body stores NULL and never delays or drops an enquiry.
    """

    model_config = SettingsConfigDict(env_prefix="GEOIP_", extra="ignore")

    enabled: bool = Field(
        default=True, description="Resolve the visitor's city at lead intake"
    )
    provider_url: str = Field(
        default="https://ipapi.co/{ip}/json/",
        description="HTTPS lookup template; an {ip} placeholder is required",
    )
    timeout_seconds: float = Field(
        default=1.5, description="Lookup timeout; Google-speed budgets apply"
    )
    cache_ttl_seconds: int = Field(
        default=86400, description="How long one address's answer is reused"
    )
    cache_max_entries: int = Field(
        default=2048, description="Bound of the in-process address cache"
    )


class EmailConfig(BaseSettings):
    """Outbound staff email (Mailtrap) for new leads and online bookings.

    Mailtrap's free plan provides 1,000 emails/month. The default transport is
    the HTTPS Email Sending API (``EMAIL_TRANSPORT=api``) because Railway
    disables outbound SMTP on Free, Trial and Hobby plans; the API works on
    every plan. ``EMAIL_TRANSPORT=smtp`` keeps the optional SMTP path for
    hosts where SMTP is allowed (local development, Railway Pro).

    ``EMAIL_ENABLED=false`` (the default) makes every send a no-op, so local and
    test runs never need credentials. Production needs a verified sending domain
    on Mailtrap and an API token with sending permission in
    ``EMAIL_SMTP_PASSWORD`` (the same token doubles as the SMTP password).
    """

    model_config = SettingsConfigDict(env_prefix="EMAIL_", extra="ignore")

    enabled: bool = Field(default=False, description="Send staff notification emails")
    transport: str = Field(
        default="api",
        description="api (Mailtrap HTTPS Email Sending API, works on every Railway plan) | smtp",
    )
    api_url: str = Field(
        default="https://send.api.mailtrap.io/api/send",
        description="Mailtrap Email Sending API endpoint (transactional stream)",
    )
    smtp_host: Optional[str] = Field(
        default=None,
        description="Mailtrap SMTP host (live.smtp.mailtrap.io or sandbox.smtp.mailtrap.io); smtp transport only",
    )
    smtp_port: int = Field(default=587, description="587 STARTTLS, 465 TLS, 2525 STARTTLS; smtp transport only")
    smtp_security: str = Field(
        default="starttls",
        description="starttls (587/2525) | ssl (465) | none; smtp transport only",
    )
    smtp_username: Optional[str] = Field(
        default=None, description="Mailtrap SMTP username (usually 'api'); smtp transport only"
    )
    smtp_password: Optional[str] = Field(
        default=None, description="Mailtrap API token (Bearer token for api, SMTP password for smtp)"
    )
    from_email: Optional[str] = Field(default=None, description="From address on the verified sending domain")
    from_name: str = Field(default="Sial Accountants", description="Display name on notification emails")
    crm_base_url: str = Field(
        default="https://crm.sial-accountants.co.uk",
        description="CRM origin used for the 'Open in CRM' link",
    )
    logo_url: str = Field(
        default="https://sial-accountants.co.uk/assets/img/logo-sial.png",
        description="Absolute URL of the Sial logo embedded in the email header",
    )
    timeout_seconds: float = Field(default=8.0, description="HTTP/SMTP timeout; never slow intake long")

    @field_validator("smtp_host", "smtp_username", "smtp_password", "from_email", mode="before")
    @classmethod
    def _clean_optional_text(cls, v: Any) -> Any:
        if not isinstance(v, str):
            return v
        cleaned = v.strip().strip('"').strip("'").strip()
        return cleaned or None

    @field_validator("api_url", mode="before")
    @classmethod
    def _normalise_api_url(cls, v: Any) -> str:
        cleaned = str(v or "").strip().strip('"').strip("'").strip()
        return cleaned or "https://send.api.mailtrap.io/api/send"

    @field_validator("smtp_security", mode="before")
    @classmethod
    def _normalise_security(cls, v: Any) -> str:
        value = str(v or "starttls").strip().lower()
        if value not in ("starttls", "ssl", "none"):
            raise ValueError("EMAIL_SMTP_SECURITY must be starttls, ssl or none")
        return value

    @field_validator("transport", mode="before")
    @classmethod
    def _normalise_transport(cls, v: Any) -> str:
        value = str(v or "api").strip().lower()
        if value not in ("api", "smtp"):
            raise ValueError("EMAIL_TRANSPORT must be api or smtp")
        return value

    @property
    def is_configured(self) -> bool:
        """True when a message can be handed to Mailtrap over the chosen transport."""
        if not ((self.smtp_password or "").strip() and (self.from_email or "").strip()):
            return False
        if self.transport == "smtp":
            return bool(
                (self.smtp_host or "").strip() and (self.smtp_username or "").strip()
            )
        return bool((self.api_url or "").strip())


class ApplicationConfig(BaseSettings):
    """Environment and debug flags. FastAPI metadata lives in ``api_gateway/src/main.py``."""

    model_config = SettingsConfigDict(env_prefix="APP_", extra="ignore")

    environment: Environment = Field(default=Environment.DEVELOPMENT, description="Application environment")
    debug: bool = Field(default=False, description="Debug mode")


def load_environment_config(service_name: str = None) -> None:
    """Load environment configuration with proper precedence."""

    infra_env_keys = (
        "REDIS_HOST",
        "REDIS_PORT",
        "REDIS_SSL",
        "REDIS_PASSWORD",
        "REDIS_DB",
        "REDIS_URL",
    )
    preserved_infra = {key: os.environ[key] for key in infra_env_keys if os.environ.get(key)}

    # 1. Load base environment file from project root
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../../'))
    env = os.getenv('APP_ENVIRONMENT', 'development')
    env_file = os.path.join(project_root, f".env.{env}")

    if os.path.exists(env_file):
        # In development, file wins over stale Docker `env_file` vars after `compose restart`.
        override_file = env in ("development", "testing")
        load_dotenv(env_file, override=override_file)
        # Docker Compose `environment:` (e.g. REDIS_HOST=redis) must survive file override
        # so local realtime pub/sub uses the container Redis service, not remote Memorystore.
        if override_file and preserved_infra:
            os.environ.update(preserved_infra)
        print(f"[OK] Loaded environment: {env_file}")
    else:
        print(f"[WARN] Environment file not found: {env_file}")
    
    # 2. Load service-specific overrides (if exists)
    if service_name:
        service_env = os.path.join(project_root, f"backend/services/{service_name}/.env.local")
        if os.path.exists(service_env):
            load_dotenv(service_env, override=True)
            print(f"[OK] Loaded service config: {service_env}")
    
    # 3. Load personal overrides (if exists)
    personal_env = os.path.join(project_root, '.env.local')
    if os.path.exists(personal_env):
        load_dotenv(personal_env, override=True)
        print("[OK] Loaded personal overrides: .env.local")


class Config:
    """Main configuration class that combines all configuration sections."""
    
    def __init__(self, service_name: str = None):
        """Initialize configuration with all sections."""
        # Load environment configuration first
        load_environment_config(service_name)
        
        self.database = DatabaseConfig()
        self.redis = RedisConfig()
        self.auth = AuthConfig()
        self.media = MediaConfig()
        self.supabase_storage = SupabaseStorageConfig()
        # self.external_api = ExternalAPIConfig()  # TODO: Uncomment when external APIs are needed
        self.microservice = MicroserviceConfig()
        self.calendly = CalendlyConfig()
        self.recaptcha = RecaptchaConfig()
        self.geoip = GeoIPConfig()
        self.email = EmailConfig()
        self.observability = ObservabilityConfig()
        self.security = SecurityConfig()
        self.application = ApplicationConfig()

        # Validate configuration
        self._validate_config()
    
    def _validate_config(self) -> None:
        """Validate configuration settings."""
        # Validate environment-specific settings
        if self.application.environment == Environment.PRODUCTION:
            if self.application.debug:
                raise ValueError("Debug mode cannot be enabled in production")

        # Booking credentials degrade rather than fail: the wizard falls back to
        # the public Calendly link, and /public/booking/confirm answers 503
        # BOOKING_UNAVAILABLE instead of silently accepting an unverified token.
        if self.calendly.enabled and not self.calendly.is_ready:
            logging.warning(
                "CALENDLY_ENABLED is true but CALENDLY_API_TOKEN or "
                "CALENDLY_EVENT_TYPE_URI is missing - booking falls back to the public link"
            )
        if self.calendly.sync_enabled and not self.calendly.is_sync_ready:
            logging.warning(
                "CALENDLY_SYNC_ENABLED is true but CALENDLY_API_TOKEN or "
                "CALENDLY_ORGANIZATION_URI is missing - Calendly sync stays idle"
            )
        if self.calendly.sync_enabled and not self.calendly.is_webhook_ready:
            logging.warning(
                "CALENDLY_SYNC_ENABLED is true but CALENDLY_WEBHOOK_SIGNING_KEY is empty - "
                "/api/v1/webhooks/calendly will reject deliveries"
            )
        if self.application.environment == Environment.PRODUCTION and not self.recaptcha.is_configured:
            logging.warning(
                "RECAPTCHA_SECRET_KEY is empty in production - "
                "/api/v1/public/booking/confirm will answer 503 BOOKING_UNAVAILABLE"
            )
        if self.email.enabled and not self.email.is_configured:
            logging.warning(
                "EMAIL_ENABLED is true but EMAIL_SMTP_HOST, EMAIL_FROM_EMAIL or "
                "EMAIL_SMTP_USERNAME/PASSWORD is missing - staff lead and booking "
                "emails will be skipped"
            )
        
        # TODO: Uncomment when external APIs are needed
        # # Validate required external API keys based on enabled features
        # if self.application.enable_flight_booking:
        #     if not self.external_api.amadeus_api_key:
        #         logging.warning("Amadeus API key not configured - flight booking may not work")
    
    def is_development(self) -> bool:
        """Check if running in development environment."""
        return self.application.environment == Environment.DEVELOPMENT
    
    def is_production(self) -> bool:
        """Check if running in production environment."""
        return self.application.environment == Environment.PRODUCTION
    
    def is_testing(self) -> bool:
        """Check if running in testing environment."""
        return self.application.environment == Environment.TESTING


# Global configuration instance
config = Config()


def get_config(service_name: str = None) -> Config:
    """Get the global configuration instance."""
    if service_name:
        return Config(service_name)
    return config


def get_service_config(service_name: str) -> Dict[str, Any]:
    """Get configuration for a specific microservice."""
    service_config = Config(service_name)
    return service_config.get_service_config(service_name)


# Environment-specific configuration helpers
def setup_development_config() -> None:
    """Setup development-specific configuration. MUST NOT be called outside development environment."""
    if os.environ.get("APP_ENVIRONMENT", "development") not in ("development", "testing"):
        raise RuntimeError("setup_development_config() called outside development/testing environment")
    os.environ.setdefault("APP_ENVIRONMENT", "development")
    os.environ.setdefault("APP_DEBUG", "true")
    os.environ.setdefault("DB_DATABASE_URL", "postgresql://user:password@localhost:5432/sial_website_dev")
    os.environ.setdefault("REDIS_REDIS_URL", "redis://localhost:6379")
    os.environ.setdefault("AUTH_JWT_SECRET_KEY", "development-secret-key-change-in-production")


def setup_production_config() -> None:
    """Setup production-specific configuration."""
    os.environ.setdefault("APP_ENVIRONMENT", "production")
    os.environ.setdefault("APP_DEBUG", "false")
    # Production values should be set via environment variables or secret management


def setup_testing_config() -> None:
    """Setup testing-specific configuration."""
    os.environ.setdefault("APP_ENVIRONMENT", "testing")
    os.environ.setdefault("APP_DEBUG", "true")
    os.environ.setdefault("DB_DATABASE_URL", "postgresql://user:password@localhost:5432/sial_website_test")
    os.environ.setdefault("REDIS_REDIS_URL", "redis://localhost:6379/1")
    os.environ.setdefault("AUTH_JWT_SECRET_KEY", "testing-secret-key")
