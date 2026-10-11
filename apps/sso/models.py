"""Single sign-on: this backend as an identity provider.

External systems ("client systems") sign people in with their account here,
via OpenID Connect (authorization code + PKCE). The protocol machinery —
``Application``, ``Grant``, ``AccessToken``, ``RefreshToken``, ``IDToken`` —
belongs to django-oauth-toolkit; this app adds the two domain models around it:

* :class:`ClientSystemProfile` — registration metadata for one external system.
  A companion **OneToOne** to the DOT ``Application`` rather than a swapped
  ``APPLICATION_MODEL``: swapping after DOT's migrations are applied is the
  same class of breakage as changing ``AUTH_USER_MODEL`` mid-project, while the
  companion row costs one join and gives us BaseModel auditing for free.
* :class:`UserAppConnection` — one row per (user, client system): the consent
  record behind the "Connected systems" page, the consent-skip on repeat
  sign-ins, and the revoke switch.
"""

from django.conf import settings
from django.db import models

from apps.core.models import BaseModel
from apps.sso.enums import ClientSystemStatusChoices


class ClientSystemProfile(BaseModel):
    application = models.OneToOneField(
        settings.OAUTH2_PROVIDER_APPLICATION_MODEL,
        related_name="sso_profile",
        on_delete=models.CASCADE,
        help_text="The OAuth2 client registration this system authenticates with.",
    )
    description = models.TextField(
        blank=True, help_text="What this system is, shown on the consent screen (English)."
    )
    description_sw = models.TextField(blank=True, help_text="Consent-screen description (Swahili).")
    logo_url = models.URLField(blank=True, help_text="Logo shown on the consent screen.")
    homepage_url = models.URLField(blank=True, help_text="Public address of the system.")
    status = models.CharField(
        max_length=20,
        choices=ClientSystemStatusChoices.choices(),
        default=ClientSystemStatusChoices.ACTIVE.value,
        db_index=True,
        help_text="DISABLED blocks sign-ins and token exchanges for this system.",
    )
    notes = models.TextField(blank=True, help_text="Internal admin notes (never shown to users).")

    class Meta:
        db_table = "sso_client_system_profiles"
        ordering = ["-created_at"]
        verbose_name = "Client system"
        verbose_name_plural = "Client systems"

    def __str__(self):
        return f"{self.application.name} ({self.status})"

    @property
    def is_usable(self) -> bool:
        """Whether the client system may currently authenticate users."""
        return not self.deleted and self.status == ClientSystemStatusChoices.ACTIVE.value


class UserAppConnection(BaseModel):
    """A user's standing consent to sign in to one client system.

    Deliberately **hard-unique** per (user, application) with no soft-delete
    path: revoking flips ``revoked`` (killing tokens and forcing a fresh
    consent), and a later re-consent flips it back — so "connected since"
    (``created_at``) and the audit trail survive the whole disconnect/reconnect
    story on a single row.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="app_connections", on_delete=models.CASCADE
    )
    application = models.ForeignKey(
        settings.OAUTH2_PROVIDER_APPLICATION_MODEL,
        related_name="user_connections",
        on_delete=models.CASCADE,
    )
    scopes = models.TextField(
        blank=True, default="", help_text="Space-separated scopes the user has granted."
    )
    last_used = models.DateTimeField(
        null=True, blank=True, help_text="Last time this system signed the user in."
    )
    revoked = models.BooleanField(default=False, db_index=True)

    class Meta:
        db_table = "sso_user_app_connections"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "application"], name="uniq_user_app_connection"),
        ]

    def __str__(self):
        return f"{self.user} ↔ {self.application.name}"

    def covers(self, scopes) -> bool:
        """Whether this (non-revoked) consent already covers the requested scopes."""
        return not self.revoked and set(scopes).issubset(set(self.scopes.split()))
