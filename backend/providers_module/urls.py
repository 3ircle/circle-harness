from django.urls import re_path
from . import views

urlpatterns = [
    re_path(r'^status/?$', views.BrowserStatusView.as_view(), name='browser-status'),
    re_path(r'^start/?$', views.BrowserStartView.as_view(), name='browser-start'),
    re_path(r'^stop/?$', views.BrowserStopView.as_view(), name='browser-stop'),
    re_path(r'^new-chat/?$', views.BrowserNewChatView.as_view(), name='browser-new-chat'),
    re_path(r'^stop-generation/?$', views.BrowserStopGenerationView.as_view(), name='browser-stop-generation'),
    re_path(r'^send/?$', views.BrowserSendView.as_view(), name='browser-send'),
]
