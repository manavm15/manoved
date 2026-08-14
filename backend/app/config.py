from functools import lru_cache
import uuid

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    smartpage_env: str = "development"
    smartpage_auth_mode: str = Field(default="mock", validation_alias="SMARTPAGE_AUTH_MODE")
    database_url: str = "sqlite:///./smartpage.db"
    smartpage_auto_create_db: bool = True
    backend_cors_origins: str = "http://localhost:5173"
    smartpage_superuser_emails: str = Field(
        default="",
        validation_alias="SMARTPAGE_SUPERUSER_EMAILS",
    )
    smartpage_access_group_name: str = Field(
        default="",
        validation_alias="SMARTPAGE_ACCESS_GROUP_NAME",
    )
    smartpage_backend_timezone: str = Field(
        default="Europe/Amsterdam",
        validation_alias="SMARTPAGE_BACKEND_TIMEZONE",
    )

    clerk_issuer: str | None = None
    clerk_jwks_url: str | None = None
    clerk_audience: str | None = None

    databricks_sync_enabled: bool = False
    databricks_server_hostname: str | None = None
    databricks_warehouse_id: str | None = None
    databricks_http_path: str | None = None
    databricks_access_token: str | None = None
    databricks_client_id: str | None = None
    databricks_client_secret: str | None = None
    databricks_catalog: str | None = None
    databricks_schema: str | None = None
    databricks_create_namespace: bool = False
    databricks_insert_chunk_size: int = 1000
    databricks_product_name: str = "smartpage"

    smartpage_state_sync_enabled: bool = Field(default=False, validation_alias="SMARTPAGE_STATE_SYNC_ENABLED")
    smartpage_force_state_restore_on_start: bool = Field(
        default=False,
        validation_alias="SMARTPAGE_FORCE_STATE_RESTORE_ON_START",
    )
    smartpage_state_table: str = Field(default="smartpage_app_state", validation_alias="SMARTPAGE_STATE_TABLE")
    smartpage_live_changes_table: str = Field(
        default="smartpage_app_state_changes",
        validation_alias="SMARTPAGE_LIVE_CHANGES_TABLE",
    )
    smartpage_state_key: str = Field(default="global", validation_alias="SMARTPAGE_STATE_KEY")
    smartpage_state_pull_seconds: int = Field(default=3, validation_alias="SMARTPAGE_STATE_PULL_SECONDS")
    smartpage_state_push_seconds: int = Field(default=20, validation_alias="SMARTPAGE_STATE_PUSH_SECONDS")
    smartpage_state_flush_delay_seconds: float = Field(
        default=1.0,
        validation_alias="SMARTPAGE_STATE_FLUSH_DELAY_SECONDS",
    )
    smartpage_state_retention_days: int = Field(default=14, validation_alias="SMARTPAGE_STATE_RETENTION_DAYS")
    smartpage_state_cleanup_seconds: int = Field(default=3600, validation_alias="SMARTPAGE_STATE_CLEANUP_SECONDS")
    smartpage_state_chunk_size: int = Field(default=700000, validation_alias="SMARTPAGE_STATE_CHUNK_SIZE")
    smartpage_instance_id: str = Field(
        default_factory=lambda: f"smartpage-{uuid.uuid4()}",
        validation_alias="SMARTPAGE_INSTANCE_ID",
    )
    smartpage_catalog_import_enabled: bool = Field(
        default=True,
        validation_alias="SMARTPAGE_CATALOG_IMPORT_ENABLED",
    )
    smartpage_email_enabled: bool = Field(default=False, validation_alias="SMARTPAGE_EMAIL_ENABLED")
    smartpage_email_provider: str = Field(default="smtp", validation_alias="SMARTPAGE_EMAIL_PROVIDER")
    smartpage_email_outbox_table: str = Field(
        default="smartpage_email_outbox",
        validation_alias="SMARTPAGE_EMAIL_OUTBOX_TABLE",
    )
    smartpage_smtp_host: str = Field(default="smtp.office365.com", validation_alias="SMARTPAGE_SMTP_HOST")
    smartpage_smtp_port: int = Field(default=587, validation_alias="SMARTPAGE_SMTP_PORT")
    smartpage_smtp_username: str | None = Field(default=None, validation_alias="SMARTPAGE_SMTP_USERNAME")
    smartpage_smtp_password: str | None = Field(default=None, validation_alias="SMARTPAGE_SMTP_PASSWORD")
    smartpage_smtp_from_email: str | None = Field(default=None, validation_alias="SMARTPAGE_SMTP_FROM_EMAIL")
    smartpage_smtp_from_name: str = Field(
        default="SmartPage Automation",
        validation_alias="SMARTPAGE_SMTP_FROM_NAME",
    )
    smartpage_smtp_use_tls: bool = Field(default=True, validation_alias="SMARTPAGE_SMTP_USE_TLS")
    smartpage_smtp_auth_required: bool = Field(
        default=True,
        validation_alias="SMARTPAGE_SMTP_AUTH_REQUIRED",
    )
    smartpage_smtp_timeout_seconds: float = Field(
        default=12.0,
        validation_alias="SMARTPAGE_SMTP_TIMEOUT_SECONDS",
    )
    smartpage_graph_tenant_id: str | None = Field(default=None, validation_alias="SMARTPAGE_GRAPH_TENANT_ID")
    smartpage_graph_client_id: str | None = Field(default=None, validation_alias="SMARTPAGE_GRAPH_CLIENT_ID")
    smartpage_graph_client_secret: str | None = Field(default=None, validation_alias="SMARTPAGE_GRAPH_CLIENT_SECRET")
    smartpage_graph_from_user: str | None = Field(default=None, validation_alias="SMARTPAGE_GRAPH_FROM_USER")
    smartpage_graph_timeout_seconds: float = Field(
        default=12.0,
        validation_alias="SMARTPAGE_GRAPH_TIMEOUT_SECONDS",
    )
    smartpage_automation_schedule_seconds: int = Field(
        default=60,
        validation_alias="SMARTPAGE_AUTOMATION_SCHEDULE_SECONDS",
    )

    smartpage_ai_enabled: bool = Field(default=False, validation_alias="SMARTPAGE_AI_ENABLED")
    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    smartpage_ai_model: str = Field(default="gpt-5.5-mini", validation_alias="SMARTPAGE_AI_MODEL")
    smartpage_ai_base_url: str | None = Field(default=None, validation_alias="SMARTPAGE_AI_BASE_URL")
    smartpage_ai_api_style: str = Field(default="auto", validation_alias="SMARTPAGE_AI_API_STYLE")
    smartpage_ai_max_tokens: int = Field(default=5000, validation_alias="SMARTPAGE_AI_MAX_TOKENS")
    smartpage_ai_timeout_seconds: float = Field(default=20.0, validation_alias="SMARTPAGE_AI_TIMEOUT_SECONDS")

    sync_poll_seconds: int = Field(default=10, validation_alias="SYNC_POLL_SECONDS")
    smartpage_sync_lock_table: str = Field(
        default="smartpage_sync_locks",
        validation_alias="SMARTPAGE_SYNC_LOCK_TABLE",
    )
    smartpage_sync_lock_ttl_seconds: int = Field(
        default=60,
        validation_alias="SMARTPAGE_SYNC_LOCK_TTL_SECONDS",
    )
    smartpage_sync_max_jobs_per_tick: int = Field(
        default=3,
        validation_alias="SMARTPAGE_SYNC_MAX_JOBS_PER_TICK",
    )

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.backend_cors_origins.split(",") if origin.strip()]

    @property
    def clerk_enabled(self) -> bool:
        return self.smartpage_auth_mode.lower() == "clerk"

    @property
    def databricks_effective_http_path(self) -> str | None:
        if self.databricks_warehouse_id:
            return f"/sql/1.0/warehouses/{self.databricks_warehouse_id.strip()}"
        return self.databricks_http_path

    @property
    def databricks_has_credentials(self) -> bool:
        return bool(
            self.databricks_access_token
            or (self.databricks_client_id and self.databricks_client_secret)
        )

    @property
    def databricks_configured(self) -> bool:
        return all(
            [
                self.databricks_sync_enabled,
                self.databricks_connection_configured,
            ]
        )

    @property
    def databricks_connection_configured(self) -> bool:
        return all(
            [
                self.databricks_server_hostname,
                self.databricks_effective_http_path,
                self.databricks_has_credentials,
                self.databricks_catalog,
                self.databricks_schema,
            ]
        )

    @property
    def databricks_state_configured(self) -> bool:
        return all(
            [
                self.smartpage_state_sync_enabled,
                self.databricks_connection_configured,
            ]
        )

    @property
    def email_configured(self) -> bool:
        provider = self.smartpage_email_provider.lower()
        if provider in {"databricks_outbox", "outbox"}:
            return bool(self.smartpage_email_enabled and self.databricks_connection_configured)
        if provider == "graph":
            return all(
                [
                    self.smartpage_email_enabled,
                    self.smartpage_graph_tenant_id,
                    self.smartpage_graph_client_id,
                    self.smartpage_graph_client_secret,
                    self.smartpage_graph_from_user,
                ]
            )
        smtp_base_configured = all(
            [
                self.smartpage_email_enabled,
                self.smartpage_smtp_host,
                self.smartpage_smtp_from_email or self.smartpage_smtp_username,
            ]
        )
        if not self.smartpage_smtp_auth_required:
            return smtp_base_configured
        return all(
            [
                smtp_base_configured,
                self.smartpage_smtp_username,
                self.smartpage_smtp_password,
            ]
        )

    @property
    def ai_configured(self) -> bool:
        return bool(self.smartpage_ai_enabled and self.openai_api_key)

    @property
    def ai_uses_chat_completions(self) -> bool:
        style = self.smartpage_ai_api_style.strip().lower()
        return style in {"chat", "chat_completions", "chat-completions"} or (
            style == "auto" and bool(self.smartpage_ai_base_url)
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
