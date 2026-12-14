from django.http import JsonResponse
from rest_framework.renderers import JSONRenderer
from rest_framework.views import exception_handler as drf_exception_handler


def envelope(code, message, request, details=None):
    return {
        "error": {"code": code, "message": message, "details": details},
        "request_id": getattr(request, "request_id", None),
    }


def exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is None:
        return None
    code = getattr(exc, "default_code", "request_error")
    # Schema/docs negotiate YAML or HTML for success; errors remain standard JSON.
    context["request"].accepted_renderer = JSONRenderer()
    context["request"].accepted_media_type = "application/json"
    response.data = envelope(
        code, "Request could not be completed.", context["request"], response.data
    )
    return response


def bad_request(request, exception=None):
    return JsonResponse(envelope("bad_request", "Invalid request.", request), status=400)


def not_found(request, exception=None):
    return JsonResponse(envelope("not_found", "Resource not found.", request), status=404)


def server_error(request):
    return JsonResponse(
        envelope("server_error", "An internal error occurred.", request), status=500
    )
