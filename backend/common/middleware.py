import logging
import time
import uuid

logger = logging.getLogger("cashwater.http")


class RequestContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            request.request_id = str(uuid.UUID(request.headers.get("X-Request-ID", "")))
        except (ValueError, AttributeError):
            request.request_id = str(uuid.uuid4())
        started = time.monotonic()
        response = self.get_response(request)
        response["X-Request-ID"] = request.request_id
        logger.info(
            "http_request",
            extra={
                "request_id": request.request_id,
                "method": request.method,
                "status": response.status_code,
                "duration_ms": round((time.monotonic() - started) * 1000, 2),
            },
        )
        return response
