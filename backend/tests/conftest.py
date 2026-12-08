import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from ai_native.config import Settings
from ai_native.db.core import database
from ai_native.db.models import Base
from ai_native.main import create_app
from ai_native.storage.s3 import ObjectStore


@pytest.fixture
def app(tmp_path):
    config = Settings(
        database_url=f'sqlite:///{(tmp_path / "db.sqlite3").as_posix()}',
        s3_endpoint='https://s3.amazonaws.com',
        verify_browser=False,
    )
    with mock_aws():
        db = database(config.database_url)
        Base.metadata.create_all(db.kw['bind'])
        store = ObjectStore(config)
        store.client.create_bucket(Bucket=store.bucket)
        with TestClient(create_app(config, db, store)) as client:
            yield client, db, store, config
        db.kw['bind'].dispose()
