from functools import lru_cache
from ipaddress import ip_address
import re
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DNS_NAME = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",
    re.ASCII | re.I,
)


class Settings(BaseSettings):
    """Runtime settings with safe local-development defaults."""

    model_config = SettingsConfigDict(
        env_prefix="EMAIL_",
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "Email Receiving Platform"
    environment: str = "development"
    database_url: str = Field(
        default=f"sqlite:///{(PROJECT_ROOT / 'data' / 'database.sqlite').as_posix()}"
    )
    data_dir: Path = PROJECT_ROOT / "data"
    names_dir: Path = PROJECT_ROOT / "data" / "names"
    log_dir: Path = PROJECT_ROOT / "logs"
    allowed_domain: str = "example.test"
    max_emails_per_mailbox: int = 10
    jwt_secret_key: str = "development-only-change-this-secret-32-bytes"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    bootstrap_admin_username: str | None = None
    bootstrap_admin_password: str | None = None
    outbound_worker_enabled: bool = True
    smtp_mode: Literal["local", "relay"] = "local"
    smtp_host: str | None = None
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_tls: Literal["starttls", "implicit"] | None = None
    smtp_username: SecretStr | None = None
    smtp_password: SecretStr | None = None

    @model_validator(mode="after")
    def check_relay_configuration(self):
        if self.smtp_mode == "local":
            return self

        if not (self.smtp_host and self.smtp_port and self.smtp_tls and self.smtp_username and self.smtp_password):
            raise ValueError("SMTP relay requires host, port, TLS mode, username and password")
        # The host is only a DNS hostname or IP, not a URL, Unix socket or host:port.
        try:
            ip_address(self.smtp_host)
        except ValueError:
            if not _DNS_NAME.fullmatch(self.smtp_host):
                raise ValueError("SMTP relay host must be a DNS hostname or IP address") from None
        for secret in (self.smtp_username, self.smtp_password):
            value = secret.get_secret_value()
            if not value.strip() or not value.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in value):
                raise ValueError("SMTP relay credentials must be nonblank printable ASCII")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
