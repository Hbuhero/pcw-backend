"""Single sign-on constants."""

# The only scopes an external client system may ever hold. Identity-only by
# design (no roles, no permissions) — `read`/`write` are the first-party
# frontend's scopes and are structurally unobtainable by external clients
# (see apps.sso.scopes.ApplicationAwareScopes).
OIDC_SCOPES = ("openid", "profile", "email")
