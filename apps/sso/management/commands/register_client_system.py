"""Register (or update) an external client system for single sign-on.

The CLI twin of the ``createClientSystem`` mutation — same service, same
validation, same one-time secret. Meant for operators and for scripting a dev
environment; it is idempotent on ``--name`` so re-running a setup script never
duplicates a registration.

Examples:
    # First registration — prints client_id + the one-time secret:
    python manage.py register_client_system \\
        --name "Records System" \\
        --redirect-uri "http://localhost:4200/auth/callback" \\
        --description "The records management system" \\
        --homepage "http://localhost:4200"

    # Re-run later: updates the profile/redirect URIs, keeps the secret.
    # Add --rotate-secret to mint (and print) a new secret.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.core.exceptions import ApplicationError
from apps.sso import services
from apps.sso.models import ClientSystemProfile


class Command(BaseCommand):
    help = "Register or update an external client system (single sign-on)."

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True, help="System name (shown on the consent screen).")
        parser.add_argument(
            "--redirect-uri",
            action="append",
            required=True,
            dest="redirect_uris",
            help="Exact callback URI; repeat the flag for several.",
        )
        parser.add_argument("--description", default="", help="Consent-screen description (English).")
        parser.add_argument("--description-sw", default="", help="Consent-screen description (Swahili).")
        parser.add_argument("--homepage", default="", help="Public address of the system.")
        parser.add_argument("--logo", default="", help="Logo URL for the consent screen.")
        parser.add_argument("--notes", default="", help="Internal admin notes.")
        parser.add_argument(
            "--public",
            action="store_true",
            help="Register a public (browser/mobile) client — PKCE only, no secret.",
        )
        parser.add_argument(
            "--skip-consent",
            action="store_true",
            help="Trusted in-house system: skip the consent screen on first sign-in.",
        )
        parser.add_argument(
            "--rotate-secret",
            action="store_true",
            help="When the system already exists: mint and print a new secret.",
        )

    def handle(self, *args, **options):
        name = options["name"].strip()
        existing = (
            ClientSystemProfile.objects.select_related("application")
            .filter(application__name__iexact=name)
            .first()
        )
        try:
            if existing is None:
                profile, secret = services.create_client_system(
                    name=name,
                    redirect_uris=options["redirect_uris"],
                    description=options["description"],
                    description_sw=options["description_sw"],
                    logo_url=options["logo"],
                    homepage_url=options["homepage"],
                    notes=options["notes"],
                    confidential=not options["public"],
                    skip_consent=options["skip_consent"],
                )
                self.stdout.write(self.style.SUCCESS(f"Registered client system '{name}'."))
            else:
                profile = services.update_client_system(
                    uid=existing.uid,
                    redirect_uris=options["redirect_uris"],
                    description=options["description"] or None,
                    description_sw=options["description_sw"] or None,
                    logo_url=options["logo"] or None,
                    homepage_url=options["homepage"] or None,
                    notes=options["notes"] or None,
                    skip_consent=options["skip_consent"] or None,
                )
                secret = ""
                if options["rotate_secret"]:
                    profile, secret = services.rotate_client_secret(uid=profile.uid)
                    self.stdout.write(self.style.WARNING("Secret rotated — the old one is dead."))
                self.stdout.write(self.style.SUCCESS(f"Updated client system '{name}'."))
        except ApplicationError as exc:
            raise CommandError(exc.message) from exc

        application = profile.application
        self.stdout.write("")
        self.stdout.write(f"  CLIENT_ID:     {application.client_id}")
        if secret:
            self.stdout.write(f"  CLIENT_SECRET: {secret}")
            self.stdout.write(
                self.style.WARNING(
                    "  ^ shown ONCE — it is stored hashed. Put it in the client's secret store now."
                )
            )
        elif application.client_type == application.CLIENT_CONFIDENTIAL:
            self.stdout.write("  CLIENT_SECRET: (unchanged — use --rotate-secret for a new one)")
        else:
            self.stdout.write("  CLIENT_SECRET: (public client — PKCE only, no secret)")
        self.stdout.write(f"  REDIRECT URIS: {application.redirect_uris}")
        self.stdout.write("")
        self.stdout.write(
            "Hand the integrator docs/SSO_CLIENT_QUICKSTARTS.md together with these credentials."
        )
