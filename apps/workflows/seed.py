"""Seed step for `manage.py seed`: install the workflow designs apps declare.

A design is installed **only when no workflow exists under its key** —
including a deleted one. Once installed it belongs to the administrators: a
design they changed, archived or removed on purpose is never put back.
"""

from apps.workflows import catalogue, services
from apps.workflows.models import Workflow

ORDER = 40


def run(command) -> None:
    issues = catalogue.problems()
    if issues:
        raise RuntimeError("The workflow catalogue is invalid:\n- " + "\n- ".join(issues))

    installed = 0
    for key, entry in catalogue.discover_specs().items():
        if Workflow.all_objects.filter(key=key).exists():
            continue
        spec = entry["spec"]
        steps, missing = services._steps_with_known_roles(spec.get("steps") or [])
        workflow = services.import_workflow(
            {**spec, "steps": steps, "is_system": spec.get("is_system", True)}
        )
        services.publish_workflow(uid=workflow.uid)
        installed += 1
        note = f" (roles not found here: {', '.join(missing)})" if missing else ""
        command.stdout.write(f"  • workflow '{key}' installed and published{note}")
    command.stdout.write(f"  • {installed} workflow design(s) installed")
