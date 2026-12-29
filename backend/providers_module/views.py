import json
from django.http import StreamingHttpResponse
from rest_framework import generics, status
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.response import Response

from .base import Attachment
from .manager import ProviderManager
from .serializers import (
    BrowserNewChatSerializer,
    BrowserSendSerializer,
    BrowserStartSerializer,
    BrowserStopSerializer,
)


def _format_sse(event_name: str, payload: dict) -> str:
    data = json.dumps(payload, ensure_ascii=False)
    return f"event: {event_name}\ndata: {data}\n\n"


class BrowserStatusView(generics.GenericAPIView):
    """
    GET /browser/status/?provider=deepseek
    Returns browser running state, headless mode, login status, current URL, and active session_id.
    """

    def get(self, request, *args, **kwargs):
        provider_name = (request.query_params.get("provider") or "deepseek").strip()
        mgr = ProviderManager.get_instance()
        try:
            st = mgr.get_status(provider=provider_name, check_auth=True)
        except ValueError as err:
            return Response({"error": str(err)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as err:
            return Response({"error": str(err)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        data = st.to_dict()
        data["supported_providers"] = mgr.list_supported_providers()
        return Response(data, status=status.HTTP_200_OK)


class BrowserStartView(generics.GenericAPIView):
    """
    POST /browser/start/
    Payload: { "provider": "deepseek", "headless": false }
    Launches (or switches headless mode of) the persistent browser profile.
    """

    serializer_class = BrowserStartSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        provider_name = serializer.validated_data.get("provider", "deepseek")
        headless = serializer.validated_data.get("headless", False)

        mgr = ProviderManager.get_instance()
        try:
            st = mgr.start(provider=provider_name, headless=headless)
            return Response(st.to_dict(), status=status.HTTP_200_OK)
        except ValueError as err:
            return Response({"error": str(err)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as err:
            return Response({"error": str(err)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class BrowserStopView(generics.GenericAPIView):
    """
    POST /browser/stop/
    Gracefully shuts down the browser and flushes persistent profile cookies/storage to disk.
    """

    serializer_class = BrowserStopSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        provider_name = serializer.validated_data.get("provider", "deepseek")

        mgr = ProviderManager.get_instance()
        try:
            st = mgr.stop(provider=provider_name)
            return Response(st.to_dict(), status=status.HTTP_200_OK)
        except ValueError as err:
            return Response({"error": str(err)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as err:
            return Response({"error": str(err)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class BrowserNewChatView(generics.GenericAPIView):
    """
    POST /browser/new-chat/
    Opens a fresh chat conversation inside the active browser provider.
    """

    serializer_class = BrowserNewChatSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        provider_name = serializer.validated_data.get("provider", "deepseek")

        mgr = ProviderManager.get_instance()
        try:
            res = mgr.open_new_chat(provider=provider_name)
            return Response({"success": True, **res}, status=status.HTTP_200_OK)
        except RuntimeError as err:
            return Response({"success": False, "error": str(err)}, status=status.HTTP_409_CONFLICT)
        except Exception as err:
            return Response({"success": False, "error": str(err)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class BrowserStopGenerationView(generics.GenericAPIView):
    """
    POST /browser/stop-generation/
    Attempts to click the web chat's Stop button to abort an active generation.
    """

    serializer_class = BrowserStopSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        provider_name = serializer.validated_data.get("provider", "deepseek")

        mgr = ProviderManager.get_instance()
        try:
            stopped = mgr.stop_generation(provider=provider_name)
            return Response({"stopped": stopped}, status=status.HTTP_200_OK)
        except Exception as err:
            return Response({"stopped": False, "error": str(err)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class _EventStreamRenderer(BaseRenderer):
    media_type = "text/event-stream"
    format = "txt"
    charset = "utf-8"

    def render(self, data, accepted_media_type=None, renderer_context=None):
        return data


class BrowserSendView(generics.GenericAPIView):
    """
    POST /browser/send/
    Sends a prompt (with optional file attachments) to the web chat via the browser engine.
    - When `stream: false` (default): returns full JSON ChatResponse once complete.
    - When `stream: true`: returns a live `text/event-stream` (SSE) with thinking/content deltas!
    """

    serializer_class = BrowserSendSerializer
    renderer_classes = [JSONRenderer, _EventStreamRenderer]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        provider_name = data.get("provider", "deepseek")
        message = data["message"]
        session_id = data.get("session_id") or None
        new_chat = data.get("new_chat", False)
        stream = data.get("stream", False)
        timeout = data.get("timeout", 180.0)
        raw_attachments = data.get("attachments") or []

        attachments = [
            Attachment(
                filename=item["filename"],
                content=item["content"],
                mime_type=item.get("mime_type", "text/markdown"),
            )
            for item in raw_attachments
        ]

        mgr = ProviderManager.get_instance()

        if stream:
            def event_generator():
                for chunk in mgr.stream_message(
                    message,
                    provider=provider_name,
                    session_id=session_id,
                    new_chat=new_chat,
                    attachments=attachments or None,
                    timeout=timeout,
                ):
                    yield _format_sse(chunk.chunk_type, chunk.to_dict())

            response = StreamingHttpResponse(
                event_generator(),
                content_type="text/event-stream; charset=utf-8",
            )
            response["Cache-Control"] = "no-cache"
            response["X-Accel-Buffering"] = "no"
            return response

        try:
            res = mgr.send_message(
                message,
                provider=provider_name,
                session_id=session_id,
                new_chat=new_chat,
                attachments=attachments or None,
                timeout=timeout,
            )
            http_status = status.HTTP_200_OK if res.success else status.HTTP_400_BAD_REQUEST
            return Response(res.to_dict(), status=http_status)
        except ValueError as err:
            return Response({"success": False, "error": str(err)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as err:
            return Response({"success": False, "error": str(err)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
