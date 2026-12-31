from starlette.types import ASGIApp, Message, Receive, Scope, Send


class SecurityHeadersMiddleware:
    """Add conservative security headers to API responses."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        received_bytes = 0

        async def receive_with_limit() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self.max_body_bytes:
                    body = (
                        b'{"detail":{"code":"REQUEST_TOO_LARGE",'
                        b'"message":"Request body exceeds the 10 MB size limit."}}'
                    )
                    await send({
                        "type": "http.response.start",
                        "status": 413,
                        "headers": [
                            ("content-type", "application/json"),
                            ("content-length", str(len(body))),
                        ],
                    })
                    await send({"type": "http.response.body", "body": body})
                    return {"type": "http.disconnect"}
            return message

        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower()
                    not in {
                        b"cross-origin-opener-policy",
                        b"cross-origin-resource-policy",
                        b"permissions-policy",
                        b"referrer-policy",
                        b"x-content-type-options",
                        b"x-frame-options",
                    }
                ]
                headers.extend([
                    (b"cross-origin-opener-policy", b"same-origin-allow-popups"),
                    (b"cross-origin-resource-policy", b"same-origin"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                ])
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_security_headers)


class RequestSizeLimitMiddleware:
    """Reject HTTP requests whose declared or streamed body exceeds the ceiling."""

    def __init__(self, app: ASGIApp, max_body_bytes: int = 10 * 1024 * 1024) -> None:
        if max_body_bytes < 1:
            raise ValueError("max_body_bytes must be positive")
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        content_length = headers.get(b"content-length")
        if content_length:
            try:
                declared_size = int(content_length)
            except (TypeError, ValueError):
                declared_size = 0
            if declared_size > self.max_body_bytes:
                await self._send_too_large(send)
                return

        received_bytes = 0
        response_started = False

        async def send_after_limit(message: Message) -> None:
            if not response_started:
                await send(message)

        async def receive_with_limit() -> Message:
            nonlocal received_bytes, response_started
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self.max_body_bytes:
                    await self._send_too_large(send)
                    response_started = True
                    return {"type": "http.disconnect"}
            return message

        if response_started:
            return
        await self.app(scope, receive_with_limit, send_after_limit)

    async def _send_too_large(self, send: Send) -> None:
        body = (
            b'{"detail":{"code":"REQUEST_TOO_LARGE",'
            b'"message":"Request body exceeds the 10 MB size limit."}}'
        )
        await send({
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        })
        await send({"type": "http.response.body", "body": body})
