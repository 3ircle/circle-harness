import re
from django.http import HttpResponse, JsonResponse


TRUSTED_LOCAL_ORIGIN_RE = re.compile(
    r"^(?:"
    r"chrome-extension://[a-zA-Z0-9_\-]+"
    r"|tauri://localhost"
    r"|https?://tauri\.localhost"
    r"|http://(?:localhost|127\.0\.0\.1)(?::\d{1,5})?"
    r")$"
)


def is_trusted_origin(origin: str) -> bool:
    if not origin:
        return False
    return bool(TRUSTED_LOCAL_ORIGIN_RE.match(origin.strip()))


class LocalOriginSecurityMiddleware:
    """
    Blocks cross-origin external web requests (CSRF / drive-by attacks) against the local
    Circle Harness backend while allowing trusted local desktop UI origins (Tauri, Electron,
    localhost dev server), Chrome extensions, and local CLI/test clients.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = (request.META.get("HTTP_ORIGIN") or "").strip()
        trusted = is_trusted_origin(origin) if origin else False

        if origin and not trusted:
            return JsonResponse(
                {"error": "Forbidden: cross-origin web requests are not allowed."},
                status=403,
            )

        sec_fetch_site = (request.META.get("HTTP_SEC_FETCH_SITE") or "").strip().lower()
        if sec_fetch_site == "cross-site" and not trusted:
            return JsonResponse(
                {"error": "Forbidden: cross-site browser requests are not allowed."},
                status=403,
            )

        # Handle CORS preflight cleanly for trusted local UI origins
        if request.method == "OPTIONS" and trusted:
            resp = HttpResponse(status=204)
            self._apply_cors_headers(resp, origin)
            return resp

        response = self.get_response(request)
        if trusted:
            self._apply_cors_headers(response, origin)
        return response

    @staticmethod
    def _apply_cors_headers(response, origin: str) -> None:
        response["Access-Control-Allow-Origin"] = origin
        response["Vary"] = "Origin"
        response["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        response["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Requested-With"
        response["Access-Control-Allow-Credentials"] = "true"
