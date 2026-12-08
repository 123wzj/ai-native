"""Run the HTTP/Worker boundaries with temporary SQLite and a simulated S3 service."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

import uvicorn
from moto import mock_aws

from ai_native.config import Settings
from ai_native.db.core import database
from ai_native.db.models import Base
from ai_native.main import create_app
from ai_native.seed import seed
from ai_native.storage.s3 import ObjectStore
from ai_native.worker import Worker


def main():
    with mock_aws(), TemporaryDirectory(prefix='arcade-e2e-') as directory:
        root = Path(directory).as_posix()
        config = Settings(
            database_url=f'sqlite:///{root}/app.sqlite3',
            s3_endpoint='https://s3.amazonaws.com',
            checkpoint_path=f'{root}/checkpoints.sqlite3',
        )
        db = database(config.database_url)
        Base.metadata.create_all(db.kw['bind'])
        objects = ObjectStore(config)
        objects.client.create_bucket(Bucket=objects.bucket)
        worker = Worker(config, db, objects)
        Thread(target=worker.serve, daemon=True).start()
        seed(db, objects, timeout=60)
        uvicorn.run(create_app(config, db, objects), host='127.0.0.1', port=8007, access_log=False)


if __name__ == '__main__':
    main()
