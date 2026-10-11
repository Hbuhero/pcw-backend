"""Export workflow designs as JSON (the shape ``import_workflows`` reads).

Usage::

    python manage.py export_workflows                     # every live workflow
    python manage.py export_workflows --key leave-approval # just one
    python manage.py export_workflows -o designs.json     # to a file

Roles and target steps are referenced by name, so an export moves cleanly
between environments (and between projects using this engine).
"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.workflows import services
from apps.workflows.models import Workflow


class Command(BaseCommand):
    help = "Export workflow designs as JSON."

    def add_arguments(self, parser):
        parser.add_argument("--key", help="Export only the workflow with this key.")
        parser.add_argument("-o", "--output", help="Write to this file instead of stdout.")

    def handle(self, *args, **options):
        workflows = Workflow.objects.all().order_by("key")
        if options["key"]:
            workflows = workflows.filter(key=options["key"])
            if not workflows.exists():
                raise CommandError(f"No workflow with key '{options['key']}'")

        specs = [services.export_workflow(workflow) for workflow in workflows]
        payload = specs[0] if options["key"] and len(specs) == 1 else specs
        text = json.dumps(payload, indent=2, ensure_ascii=False)

        if options["output"]:
            Path(options["output"]).write_text(text + "\n")
            self.stdout.write(self.style.SUCCESS(f"Wrote {len(specs)} design(s) to {options['output']}"))
        else:
            self.stdout.write(text)
