from django.http import JsonResponse


class LocalOriginSecurityMiddleware:
    """
    Blocks cross-origin browser requests (CSRF / drive-by attacks) against the local
    Circle Harness backend while allowing Chrome extension requests and local CLI/test clients.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = (request.META.get("HTTP_ORIGIN") or "").strip()
        if origin:
            # Allow only Chrome extension origins; block arbitrary web origins (http/https)
            if not origin.startswith("chrome-extension://"):
                return JsonResponse(
                    {"error": "Forbidden: cross-origin web requests are not allowed."},
                    status=403,
                )

        sec_fetch_site = (request.META.get("HTTP_SEC_FETCH_SITE") or "").strip().lower()
        if sec_fetch_site == "cross-site" and not origin.startswith("chrome-extension://"):
            return JsonResponse(
                {"error": "Forbidden: cross-site browser requests are not allowed."},
                status=403,
            )

        return self.get_response(request)
