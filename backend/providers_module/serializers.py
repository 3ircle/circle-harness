from rest_framework import serializers


class BrowserStartSerializer(serializers.Serializer):
    provider = serializers.CharField(default="deepseek", required=False)
    headless = serializers.BooleanField(default=False, required=False)


class BrowserStopSerializer(serializers.Serializer):
    provider = serializers.CharField(default="deepseek", required=False)


class BrowserNewChatSerializer(serializers.Serializer):
    provider = serializers.CharField(default="deepseek", required=False)


class AttachmentSerializer(serializers.Serializer):
    filename = serializers.CharField(max_length=255)
    content = serializers.CharField(allow_blank=True)
    mime_type = serializers.CharField(default="text/markdown", required=False)


class BrowserSendSerializer(serializers.Serializer):
    provider = serializers.CharField(default="deepseek", required=False)
    message = serializers.CharField(allow_blank=False)
    session_id = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    new_chat = serializers.BooleanField(default=False, required=False)
    stream = serializers.BooleanField(default=False, required=False)
    timeout = serializers.FloatField(default=180.0, min_value=5.0, max_value=600.0, required=False)
    attachments = AttachmentSerializer(many=True, required=False)
