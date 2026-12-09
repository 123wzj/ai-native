import logging
from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')

    database_url: str = 'mysql+pymysql://arcade:local_arcade_database@127.0.0.1:3306/ai_native'
    s3_endpoint: str = 'http://127.0.0.1:9000'
    s3_access_key: str = 'arcade-app'
    s3_secret_key: SecretStr = SecretStr('local_arcade_storage_application')
    s3_bucket: str = 'ai-native'
    signing_key: SecretStr = SecretStr('local-demo-key-change-before-exposing-this-app')
    checkpoint_path: str = '.local/checkpoints.sqlite3'
    llm_mode: str = 'fixture'
    llm_base_url: str = ''
    llm_model: str = ''
    llm_api_key: SecretStr = SecretStr('')
    llm_read_timeout_seconds: float = Field(default=180, gt=0)
    cookie_secure: bool = False
    verify_browser: bool = True
    lease_seconds: int = 45
    poll_seconds: float = 0.6
    active_job_limit: int = Field(default=3, ge=1, le=20)
    daily_job_limit: int = Field(default=20, ge=1, le=200)
    model_call_limit: int = Field(default=24, ge=1, le=60)
    allow_insecure_model_http: bool = False
    upload_limit: int = 5 * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
    # Request URLs can contain a short-lived runtime credential.
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
