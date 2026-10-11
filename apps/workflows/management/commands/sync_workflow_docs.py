"""Regenerate docs/WORKFLOW_CATALOGUE.md from the live workflow seed specs.

    python manage.py sync_workflow_docs          # (re)write the catalogue
    python manage.py sync_workflow_docs --check  # exit 1 if it is out of date

The doc is generated (never hand-edited) so the step/transition tables always
match the shipped designs; ``--check`` backs the drift test in
apps/workflows/tests/test_workflow_docs.py and is CI-friendly.
"""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.workflows.catalogue import render_markdown

DOC_PATH = Path(settings.BASE_DIR) / "docs" / "WORKFLOW_CATALOGUE.md"


class Command(BaseCommand):
    help = "Regenerate docs/WORKFLOW_CATALOGUE.md from the seeded workflow specs."

    def add_arguments(self, parser):
        parser.add_argument(
            "--check",
            action="store_true",
            help="Don't write; fail if the committed doc differs from the generated one.",
        )

    def handle(self, *args, **options):
        rendered = render_markdown()
        current = DOC_PATH.read_text() if DOC_PATH.exists() else ""
        if options["check"]:
            if current != rendered:
                raise CommandError(
                    "docs/WORKFLOW_CATALOGUE.md is out of date — run "
                    "`make workflow-docs` and commit the result."
                )
            self.stdout.write(self.style.SUCCESS("Workflow catalogue is up to date."))
            return
        DOC_PATH.parent.mkdir(parents=True, exist_ok=True)
        DOC_PATH.write_text(rendered)
        self.stdout.write(self.style.SUCCESS(f"Wrote {DOC_PATH}"))
