"""Public service is read-only; future administrative writes require separate auth design."""
from starlette.responses import JSONResponse


class ReadOnlyHTTPMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http' and scope['method'].upper() not in {'GET','HEAD','OPTIONS'}:
            response = JSONResponse(
                {'detail': {'code':'PUBLIC_WRITES_DISABLED',
                            'message':'This public API accepts read-only requests.'}},
                status_code=405, headers={'Allow':'GET, HEAD, OPTIONS'})
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
