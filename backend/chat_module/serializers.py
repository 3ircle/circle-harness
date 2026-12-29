import os
from rest_framework import serializers
from .models import ChatSession, ChatMessage


class MessageSerializer(serializers.Serializer):
    message = serializers.CharField()
    thinking = serializers.CharField(required=False, allow_blank=True, allow_null=True, default=None)
    role = serializers.CharField(required=False, default="assistant")
    model = serializers.CharField(required=False, default="deepseek")
    url = serializers.CharField(required=False, allow_blank=True, default="")
    session_id = serializers.CharField(required=False, allow_blank=True, allow_null=True, default="")
    project_path = serializers.CharField(required=False, allow_blank=True, default="")


class SystemPromptSerializer(serializers.Serializer):
    os = serializers.CharField(required=False, allow_blank=True, default=None)
    platform = serializers.CharField(required=False, allow_blank=True, default=None)
    shell = serializers.CharField(required=False, allow_blank=True, default=None)
    working_directory = serializers.CharField(required=False, allow_blank=True, default=None)
    repository = serializers.CharField(required=False, allow_blank=True, default=None)
    language_runtime = serializers.CharField(required=False, allow_blank=True, default=None)
    package_manager = serializers.CharField(required=False, allow_blank=True, default=None)
    has_tools = serializers.BooleanField(required=False, default=False)
    available_tools = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        default=list
    )
    custom_instructions = serializers.CharField(required=False, allow_blank=True, default="")


class ChatSessionSerializer(serializers.ModelSerializer):
    effective_path = serializers.ReadOnlyField()

    class Meta:
        model = ChatSession
        fields = [
            "id",
            "session_id",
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
    max_steps = serializers.IntegerField(required=False, default=12, min_value=1, max_value=30)
    timeout = serializers.FloatField(required=False, default=180.0, min_value=5.0, max_value=600.0)


class ApprovalDecisionSerializer(serializers.Serializer):
    approval_id = serializers.CharField(allow_blank=False)
    approved = serializers.BooleanField(default=True)
    tool = serializers.CharField(required=False, allow_blank=True, default="")


class AgentApproveSerializer(serializers.Serializer):
    session_id = serializers.CharField(required=False, allow_blank=True, default="")
    provider = serializers.CharField(required=False, default="deepseek")
    decisions = ApprovalDecisionSerializer(many=True)
    executed_so_far = serializers.ListField(child=serializers.DictField(), required=False, default=list)
    max_steps = serializers.IntegerField(required=False, default=12, min_value=1, max_value=30)
    timeout = serializers.FloatField(required=False, default=180.0, min_value=5.0, max_value=600.0)
