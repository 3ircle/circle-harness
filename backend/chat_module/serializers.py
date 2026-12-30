from rest_framework import serializers
from .app_settings import SUPPORTED_PERMISSION_MODES, SUPPORTED_PROVIDERS
from .models import ChatSession, ChatMessage


class ChatSessionSerializer(serializers.ModelSerializer):
    effective_path = serializers.ReadOnlyField()

    class Meta:
        model = ChatSession
        fields = [
            "id",
            "session_id",
            "provider",
            "project_path",
            "project_name",
            "os",
            "shell",
            "permission_mode",
            "is_worktree_enabled",
            "worktree_path",
            "worktree_branch",
            "base_ref",
            "effective_path",
            "system_prompt",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at", "effective_path"]


class ChatMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChatMessage
        fields = [
            "id",
            "session_slug",
            "role",
            "message",
            "thinking",
            "model",
            "url",
            "created_at",
        ]
        read_only_fields = fields


class AgentRunSerializer(serializers.Serializer):
    session_id = serializers.CharField(required=False, allow_blank=True, default="")
    message = serializers.CharField(allow_blank=False)
    provider = serializers.CharField(required=False, default="deepseek")
    attach_system_prompt = serializers.BooleanField(required=False, allow_null=True, default=None)
    new_chat = serializers.BooleanField(required=False, default=False)
    max_steps = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=1, max_value=30)
    timeout = serializers.FloatField(required=False, default=180.0, min_value=5.0, max_value=600.0)
    message_delay_seconds = serializers.FloatField(required=False, allow_null=True, default=None, min_value=0.0, max_value=300.0)


class ApprovalDecisionSerializer(serializers.Serializer):
    approval_id = serializers.CharField(allow_blank=False)
    approved = serializers.BooleanField(default=True)
    tool = serializers.CharField(required=False, allow_blank=True, default="")


class AgentApproveSerializer(serializers.Serializer):
    session_id = serializers.CharField(required=False, allow_blank=True, default="")
    provider = serializers.CharField(required=False, default="deepseek")
    decisions = ApprovalDecisionSerializer(many=True)
    executed_so_far = serializers.ListField(child=serializers.DictField(), required=False, default=list)
    max_steps = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=1, max_value=30)
    timeout = serializers.FloatField(required=False, default=180.0, min_value=5.0, max_value=600.0)
    message_delay_seconds = serializers.FloatField(required=False, allow_null=True, default=None, min_value=0.0, max_value=300.0)


class AppSettingsSerializer(serializers.Serializer):
    message_delay_seconds = serializers.FloatField(required=False, min_value=0.0, max_value=300.0)
    random_jitter_seconds = serializers.FloatField(required=False, min_value=0.0, max_value=30.0)
    active_provider = serializers.ChoiceField(choices=SUPPORTED_PROVIDERS, required=False)
    default_permission_mode = serializers.ChoiceField(choices=SUPPORTED_PERMISSION_MODES, required=False)
    max_steps = serializers.IntegerField(required=False, min_value=1, max_value=30)
