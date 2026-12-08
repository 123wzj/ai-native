import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from ai_native.config import Settings


class StorageError(RuntimeError):
    pass


class ObjectStore:
    def __init__(self, settings: Settings):
        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            's3',
            endpoint_url=settings.s3_endpoint,
            region_name='us-east-1',
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
            config=Config(
                s3={'addressing_style': 'path'},
                connect_timeout=3,
                read_timeout=10,
                retries={'max_attempts': 1},
            ),
        )

    def put(self, key: str, data: bytes, content_type: str) -> None:
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        except (BotoCoreError, ClientError):
            raise StorageError('对象写入失败') from None

    def get(self, key: str, limit: int = 6 * 1024 * 1024) -> bytes:
        try:
            body = self.client.get_object(Bucket=self.bucket, Key=key)['Body']
            with body:
                data = body.read(limit + 1)
        except (BotoCoreError, ClientError):
            raise StorageError('对象读取失败') from None
        if len(data) > limit:
            raise StorageError('对象超出读取限制')
        return data
