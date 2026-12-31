import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .preferences import GenerationPolicy

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", extra="forbid", hide_input_in_errors=True
    )
    environment: Literal["local", "test", "production"] = "local"
    database_url: SecretStr
    redis_url: SecretStr | None = None
    host: str = "127.0.0.1"
    tunnel_enabled: bool = False
    cloudflared_path: str = "cloudflared"
    tunnel_metrics_port: int = Field(20241, ge=1, le=65535)
    tunnel_hostname: str = ""
    tunnel_token_file: Path | None = None
    port: int = Field(8097, ge=1, le=65535)
    bot_token: SecretStr | None = None
    bot_name: str = Field("", pattern="^[a-zA-Z0-9_]{0,32}$")
    owner_password_hash: SecretStr | None = None
    owner_totp: SecretStr | None = None
    auth_max_age: int = Field(300, ge=30, le=900)
    user_ttl: int = Field(43200, ge=60, le=86400)
    owner_ttl: int = Field(900, ge=60, le=3600)
    age_version: str = "local-1"
    age_text: str = "Я подтверждаю, что мне исполнилось 18 лет."
    privacy_url: str = ""
    terms_url: str = ""
    support_url: str = ""
    brand: str = "Roleplay"
    system_prompt: str = Field("", max_length=12000)
    generation_policy: GenerationPolicy = GenerationPolicy()
    start_tokens: int = Field(0, ge=0)
    daily_tokens: int = Field(0, ge=0)
    max_message: int = Field(6000, ge=1, le=30000)
    max_parallel_generations: int = Field(3, ge=1, le=32)
    generation_workers: int = Field(3, ge=1, le=8)
    api_per_minute: int = Field(180, ge=10)
    session_gap_minutes: int = Field(30, ge=1, le=1440)
    net_usd_per_star: float = Field(0, ge=0, le=1000)
    ai_url: str = ""
    ai_key: SecretStr | None = None
    memory_remote_id: str = ""
    embedding_url: str = ''
    embedding_key: SecretStr | None = None
    embedding_model: str = Field('', max_length=180)
    moderation_remote_id: str = ""
    moderation_categories: str = (
        "Спам, Мошенничество, Угрозы, Запрещённый контент, Обход ограничений"
    )

    @property
    def risk_categories(self):
        return list(
            dict.fromkeys(
                x.strip() for x in self.moderation_categories.split(",") if x.strip()
            )
        )

    show_relationships: bool = False
    memory_enabled: bool = True
    character_builder_model: str = ""
    image_endpoint: str = ""
    image_model: str = ""
    stt_endpoint: str = ""
    stt_model: str = ""
    tts_endpoint: str = ""
    tts_model: str = ""
    tts_voice: str = ""
    tts_voices: str = ""

    @property
    def voice_options(self):
        names = [self.tts_voice, *self.tts_voices.split(",")]
        return list(dict.fromkeys(name.strip() for name in names if name.strip()))

    media_api_key: SecretStr | None = None
    media_storage_dir: Path = Path.home() / ".roleplay" / "media"
    media_max_bytes: int = Field(10 * 1024 * 1024, ge=65536, le=25 * 1024 * 1024)
    webhook_secret: SecretStr | None = None
    terms_version: str = ""

    @model_validator(mode="after")
    def validate_config(self):
        embedding = (self.embedding_url,self.embedding_key,self.embedding_model.strip())
        if any(embedding) and not all(embedding):
            raise ValueError('Embedding retrieval requires EMBEDDING_URL, EMBEDDING_KEY and EMBEDDING_MODEL')
        if not 1 <= len(self.risk_categories) <= 30 or any(
            len(x) > 80 for x in self.risk_categories
        ):
            raise ValueError("Invalid moderation categories")
        if self.moderation_remote_id and not (self.ai_url and self.ai_key):
            raise ValueError("Moderation requires AI_URL and AI_KEY")
        if self.memory_remote_id and not (self.ai_url and self.ai_key):
            raise ValueError("Memory extraction requires AI_URL and AI_KEY")
        if self.environment == "production" and not self.tunnel_enabled:
            raise ValueError("Production requires TUNNEL_ENABLED=true")
        if self.tunnel_enabled:
            if self.environment != "production":
                raise ValueError("Public tunnel requires production settings")
            if self.host != "127.0.0.1" or self.port == self.tunnel_metrics_port:
                raise ValueError(
                    "Use HOST=127.0.0.1 and distinct origin and metrics ports"
                )
            domain = self.tunnel_hostname.lower()
            if len(domain) > 253 or not re.fullmatch(
                r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain
            ):
                raise ValueError(
                    "TUNNEL_HOSTNAME must be a DNS name without scheme or path"
                )
            self.tunnel_hostname = domain
            path = self.tunnel_token_file
            if (
                not path
                or not path.is_absolute()
                or path.resolve().is_relative_to(ROOT)
            ):
                raise ValueError(
                    "TUNNEL_TOKEN_FILE must be an absolute path outside the project"
                )
        for url in [
            self.ai_url,
            self.embedding_url,
            self.image_endpoint,
            self.stt_endpoint,
            self.tts_endpoint,
            self.privacy_url,
            self.terms_url,
            self.support_url,
        ]:
            if url:
                parsed = urlsplit(url)
                if (
                    parsed.scheme != "https"
                    or not parsed.hostname
                    or parsed.username is not None
                    or "\\" in url
                    or any(c.isspace() for c in url)
                ):
                    raise ValueError("External URLs require HTTPS and a host")
                _ = parsed.port
        if not all(v.strip() for v in (self.brand, self.age_text, self.age_version)):
            raise ValueError("Brand and consent cannot be blank")
        if any((self.image_endpoint, self.stt_endpoint, self.tts_endpoint)):
            if not self.media_api_key or not self.media_api_key.get_secret_value():
                raise ValueError("Media endpoints require MEDIA_API_KEY")
            if self.image_endpoint and not self.image_model:
                raise ValueError("IMAGE_MODEL is required with IMAGE_ENDPOINT")
            if self.stt_endpoint and not self.stt_model:
                raise ValueError("STT_MODEL is required with STT_ENDPOINT")
            if self.tts_endpoint and (
                not self.tts_model
                or not self.voice_options
                or any(len(v) > 64 for v in self.voice_options)
            ):
                raise ValueError(
                    "TTS_MODEL and at least one valid voice are required with TTS_ENDPOINT"
                )
        if self.environment == "production":
            for key in (
                "bot_token",
                "bot_name",
                "owner_password_hash",
                "owner_totp",
                "terms_url",
                "privacy_url",
                "terms_version",
                "support_url",
                "webhook_secret",
                "redis_url",
                "age_text",
                "age_version",
            ):
                value = getattr(self, key)
                if not value or (
                    isinstance(value, SecretStr) and not value.get_secret_value()
                ):
                    raise ValueError("Missing production configuration: " + key)
            for key in ("ai_url", "ai_key", "memory_remote_id"):
                value = getattr(self, key)
                if not value or (
                    isinstance(value, SecretStr) and not value.get_secret_value()
                ):
                    raise ValueError("Missing production AI configuration: " + key)
            if (
                self.age_version.startswith("local")
                or len(self.webhook_secret.get_secret_value()) < 32
            ):
                raise ValueError("Configure consent version and webhook secret")
            if not self.ai_url.startswith("https://"):
                raise ValueError("Production AI_URL requires HTTPS")
        return self
