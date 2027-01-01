from django.urls import re_path
from . import views

urlpatterns = [
    re_path(r'^agent/run/?$', views.AgentRunView.as_view(), name='agent-run'),
    re_path(r'^agent/approve/?$', views.AgentApproveView.as_view(), name='agent-approve'),
    re_path(r'^agent/compact/?$', views.AgentCompactView.as_view(), name='agent-compact'),
    re_path(r'^agent/answer/?$', views.AgentAnswerView.as_view(), name='agent-answer'),
    re_path(r'^agent/plan-decision/?$', views.AgentPlanDecisionView.as_view(), name='agent-plan-decision'),
    re_path(r'^settings/?$', views.AppSettingsView.as_view(), name='app-settings'),
    re_path(r'^tools/?$', views.ToolListView.as_view(), name='tool-list'),
    re_path(r'^tasks/?$', views.BackgroundTasksView.as_view(), name='background-tasks'),
    re_path(r'^sessions/?$', views.SessionCreateOrUpdateView.as_view(), name='session-create'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/messages/?$', views.SessionMessagesView.as_view(), name='session-messages'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/diff/?$', views.WorkspaceDiffView.as_view(), name='workspace-diff'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/memory/?$', views.SessionMemoryView.as_view(), name='session-memory'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/commands/expand/?$', views.SessionCommandExpandView.as_view(), name='session-command-expand'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/commands/?$', views.SessionCommandsView.as_view(), name='session-commands'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/files/?$', views.SessionFilesView.as_view(), name='session-files'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/clear/?$', views.SessionClearView.as_view(), name='session-clear'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/worktree/status/?$', views.WorktreeStatusView.as_view(), name='worktree-status'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/worktree/diff/?$', views.WorktreeDiffView.as_view(), name='worktree-diff'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/worktree/merge/?$', views.WorktreeMergeView.as_view(), name='worktree-merge'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/worktree/discard/?$', views.WorktreeDiscardView.as_view(), name='worktree-discard'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/mode/?$', views.SessionModeUpdateView.as_view(), name='session-mode-update'),
    re_path(r'^sessions/(?P<session_id>[\w\-]+)/?$', views.SessionDetailView.as_view(), name='session-detail'),
]
