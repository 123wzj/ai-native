from asyncio import timeout

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class RequestBudget:
    def __init__(self, app: ASGIApp, upload_limit: int):
        self.app = app
        self.upload_limit = upload_limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get('path', '')
        if scope['type'] != 'http' or scope['method'] not in {'POST', 'PUT', 'PATCH'} or not path.startswith('/api/'):
            await self.app(scope, receive, send)
            return
        limit = self.upload_limit + 16384 if path.rstrip('/') == '/api/assets' else 32768
        denied = JSONResponse({'code': 'request_too_large', 'message': '请求内容超过大小限制'}, status_code=413)
        declared = dict(scope['headers']).get(b'content-length', b'')
        if declared.isdigit() and (len(declared) > 9 or int(declared) > limit):
            await denied(scope, receive, send)
            return
        body = bytearray()
        try:
            async with timeout(12):
                while True:
                    message = await receive()
                    if message['type'] == 'http.disconnect':
                        return
                    chunk = message.get('body', b'')
                    if len(body) + len(chunk) > limit:
                        await denied(scope, receive, send)
                        return
                    body.extend(chunk)
                    if not message.get('more_body', False):
                        break
        except TimeoutError:
            response = JSONResponse({'code': 'request_timeout', 'message': '上传请求超时'}, status_code=408)
            await response(scope, receive, send)
            return
        delivered = False

        async def bounded_receive():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {'type': 'http.request', 'body': bytes(body), 'more_body': False}

        await self.app(scope, bounded_receive, send)
