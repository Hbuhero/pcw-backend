"""Import workflow designs from a JSON file (create or update by ``key``).

Usage::

    python manage.py import_workflows path/to/designs.json

The file holds one spec or a list of specs — the exact shape produced by
``export_workflows`` (roles referenced by name, target steps by name)::

    {
      "key": "leave-approval",
      "name": "Leave approval",
      "steps": [
        {"name": "Submission", "order": 1, "entity_status": "SUBMITTED",
         "transitions": [{"action": "SUBMIT", "to_step": "Review", "roles": []}]},
        {"name": "Review", "order": 2, "entity_status": "IN_REVIEW", "sla_hours": 48,
         "transitions": [
            {"action": "APPROVE", "to_step": null, "roles": ["Reviewer"]},
            {"action": "REJECT", "to_step": null, "roles": ["Reviewer"], "requires_comment": true}]}
      ]
    }

Idempotent: re-importing the same file leaves the design unchanged. Imported
workflows stay/become editable as saved — publish them via the API (or pass
``--publish``) so they are linted before going live.
"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.exceptions import ApplicationError
from apps.workflows import services


class Command(BaseCommand):
    help = "Import workflow designs (create or update by key) from a JSON file."

    def add_arguments(self, parser):
        parser.add_argument("file", help="Path to a JSON file with one spec or a list of specs.")
        parser.add_argument("--publish", action="store_true", help="Lint and publish each imported workflow.")

    @transaction.atomic
    def handle(self, *args, **options):
        path = Path(options["file"])
        if not path.exists():
            raise CommandError(f"No such file: {path}")
        payload = json.loads(path.read_text())
        specs = payload if isinstance(payload, list) else [payload]

        for spec in specs:
            try:
                workflow = services.import_workflow(spec)
                if options["publish"]:
                    services.publish_workflow(uid=workflow.uid)
            except ApplicationError as exc:
                raise CommandError(f"'{spec.get('key')}': {exc}") from exc
            self.stdout.write(self.style.SUCCESS(f"Imported '{workflow.key}' ({workflow.status})."))
