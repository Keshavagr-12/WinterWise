"""Runtime configuration for WINTERWISE backend services."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed environment settings with safe local defaults."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    winterwise_env: Literal["local", "aws"] = Field(default="local", alias="WINTERWISE_ENV")
    storage_backend: Literal["local", "dynamodb"] = Field(
        default="local", alias="WINTERWISE_STORAGE_BACKEND"
    )
    allow_local_dev_auth: bool = Field(default=True, alias="WINTERWISE_ALLOW_LOCAL_DEV_AUTH")

    aws_region: str = Field(default="ap-south-1", alias="AWS_REGION")
    core_table_name: str = Field(default="winterwise-core-hackathon", alias="CORE_TABLE_NAME")
    artifacts_bucket: str = Field(default="", alias="ARTIFACTS_BUCKET")
    event_bus_name: str = Field(default="winterwise-ops-bus-hackathon", alias="EVENT_BUS_NAME")
    alerts_topic_arn: str = Field(default="", alias="ALERTS_TOPIC_ARN")
    recovery_sm_arn: str = Field(default="", alias="RECOVERY_SM_ARN")

    cognito_user_pool_id: str = Field(default="", alias="COGNITO_USER_POOL_ID")
    cognito_client_id: str = Field(default="", alias="COGNITO_CLIENT_ID")

    bedrock_enabled: bool = Field(default=False, alias="BEDROCK_ENABLED")
    bedrock_model_id: str = Field(default="qwen.qwen3-32b-v1:0", alias="BEDROCK_MODEL_ID")
    bedrock_inference_profile_id: str = Field(default="", alias="BEDROCK_INFERENCE_PROFILE_ID")

    solver_time_limit_seconds: float = 10.0
    max_revalidation_attempts: int = 3
    approval_ttl_seconds: int = 3600
    reservation_ttl_seconds: int = 900

    @property
    def local_dev_auth_active(self) -> bool:
        """Only permit local dev auth headers when running explicitly in local mode."""
        return self.winterwise_env == "local" and self.allow_local_dev_auth


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
