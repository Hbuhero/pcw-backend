"""SSO identity-provider routes.

``urlpatterns`` mounts under ``/oauth2/`` next to the first-party token
endpoints (``apps.authentication.urls``); ``wellknown_urlpatterns`` mounts at the site
root's ``/.well-known/``. Deliberately **no URL namespace**: nothing reverses
these names, and a namespaced include would register twice under this
project's ``/backend/`` double mount (urls.W005).
"""

from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from oauth2_provider.views import IntrospectTokenView, RevokeTokenView
from oauth2_provider.views.oidc import JwksInfoView, UserInfoView

from apps.sso.views import (
    AuthorizeApproveAPIView,
    AuthorizeDenyAPIView,
    AuthorizeRedirectView,
    AuthorizeValidateAPIView,
    OpenIDConfigurationView,
    SSOTokenView,
)

urlpatterns = [
    # Browser surface (the SPA consent screen drives validate/approve/deny).
    path("authorize", AuthorizeRedirectView.as_view()),
    path("authorize/validate", AuthorizeValidateAPIView.as_view()),
    path("authorize/approve", AuthorizeApproveAPIView.as_view()),
    path("authorize/deny", AuthorizeDenyAPIView.as_view()),
    # RP back-channel (RFC wire shapes; DOT's stock views where they fit).
    path("token", csrf_exempt(SSOTokenView.as_view())),
    path("userinfo", csrf_exempt(UserInfoView.as_view())),
    path("introspect", csrf_exempt(IntrospectTokenView.as_view())),
    path("revoke", csrf_exempt(RevokeTokenView.as_view())),
]

wellknown_urlpatterns = [
    path("openid-configuration", OpenIDConfigurationView.as_view()),
    path("jwks.json", JwksInfoView.as_view()),
]
