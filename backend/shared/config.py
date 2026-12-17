"""Runtime configuration for WINTERWISE backend services."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed environment settings with safe local defaults and production guardrails."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    winterwise_env: Literal["local", "dev", "staging", "prod", "aws"] = Field(
        default="local", alias="WINTERWISE_ENV"
    )
    storage_backend: Literal["local", "dynamodb"] = Field(
        default="local", alias="WINTERWISE_STORAGE_BACKEND"
    )
    allow_local_dev_auth: bool = Field(default=True, alias="WINTERWISE_ALLOW_LOCAL_DEV_AUTH")
    allow_unverified_jwt_in_local_only: bool = Field(
        default=False, alias="ALLOW_UNVERIFIED_JWT_LOCAL_ONLY"
    )

    aws_region: str = Field(default="ap-south-1", alias="AWS_REGION")
    core_table_name: str = Field(default="winterwise-core-hackathon", alias="CORE_TABLE_NAME")
    artifacts_bucket: str = Field(default="", alias="ARTIFACTS_BUCKET")
    event_bus_name: str = Field(default="winterwise-ops-bus-hackathon", alias="EVENT_BUS_NAME")
    alerts_topic_arn: str = Field(default="", alias="ALERTS_TOPIC_ARN")
    recovery_sm_arn: str = Field(default="", alias="RECOVERY_SM_ARN")

    cognito_user_pool_id: str = Field(default="", alias="COGNITO_USER_POOL_ID")
    cognito_client_id: str = Field(default="", alias="COGNITO_CLIENT_ID")
    jwks_cache_ttl_seconds: int = Field(default=3600, alias="JWKS_CACHE_TTL_SECONDS")
    require_separation_of_duties: bool = Field(
        default=False, alias="REQUIRE_SEPARATION_OF_DUTIES"
    )

    # Bedrock AI Assistant
    bedrock_enabled: bool = Field(default=False, alias="BEDROCK_ENABLED")
    bedrock_model_id: str = Field(default="qwen.qwen3-32b-v1:0", alias="BEDROCK_MODEL_ID")
    bedrock_inference_profile_id: str = Field(default="", alias="BEDROCK_INFERENCE_PROFILE_ID")

    # Indian Railways Provider-Independent Integration (Secrets loaded from Secrets Manager or env)
    enable_railway_live: bool = Field(default=False, alias="ENABLE_RAILWAY_LIVE")
    railway_primary_provider: str = Field(default="railcore", alias="RAILWAY_PRIMARY_PROVIDER")
    railcore_base_url: str = Field(default="https://ir.railcore.tech/v1", alias="RAILCORE_BASE_URL")
    railcore_api_key: str = Field(default="", alias="RAILCORE_API_KEY")
    railcore_secret_name: str = Field(default="", alias="RAILCORE_SECRET_NAME")
    loko_base_url: str = Field(default="https://lokox.devh.in", alias="LOKO_BASE_URL")
    loko_server_permission_granted: bool = Field(
        default=False, alias="LOKO_SERVER_PERMISSION_GRANTED"
    )
    ntes_partner_enabled: bool = Field(default=False, alias="NTES_PARTNER_ENABLED")
    ntes_base_url: str = Field(default="", alias="NTES_BASE_URL")
    ntes_secret_name: str = Field(default="", alias="NTES_SECRET_NAME")

    # Data quality & connection thresholds
    railway_live_freshness_seconds: int = Field(default=300, alias="RAILWAY_LIVE_FRESHNESS_SECONDS")
    railway_recent_freshness_seconds: int = Field(
        default=900, alias="RAILWAY_RECENT_FRESHNESS_SECONDS"
    )
    railway_stale_max_seconds: int = Field(default=3600, alias="RAILWAY_STALE_MAX_SECONDS")
    railway_min_transfer_buffer_minutes: int = Field(
        default=30, alias="RAILWAY_MIN_TRANSFER_BUFFER_MINUTES"
    )
    railway_timeout_seconds: float = Field(default=8.0, alias="RAILWAY_TIMEOUT_SECONDS")

    # HTTP hardening & CORS
    cors_allowed_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="CORS_ALLOWED_ORIGINS",
    )
    rate_limit_rpm: int = Field(default=240, alias="RATE_LIMIT_RPM")
    max_request_body_bytes: int = Field(default=2 * 1024 * 1024, alias="MAX_REQUEST_BODY_BYTES")

    solver_time_limit_seconds: float = 10.0
    max_revalidation_attempts: int = 3
    approval_ttl_seconds: int = 3600
    reservation_ttl_seconds: int = 900

    @property
    def is_production_like(self) -> bool:
        """True in cloud/staging/prod environments where local shortcuts are prohibited."""
        return self.winterwise_env in {"aws", "staging", "prod"}

    @property
    def local_dev_auth_active(self) -> bool:
        """Only permit local dev auth headers when explicitly running locally."""
        return self.winterwise_env == "local" and self.allow_local_dev_auth

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
