"""The workflow catalogue: designs declared by apps + annotations + doc renderer.

Every process that runs on the engine ships its default design as data, next
to the code that uses it::

    # apps/leave/workflows.py
    from apps.workflows.catalogue import WorkflowNote

    LEAVE_APPROVAL = {
        "key": "leave-approval",
        "name": "Leave approval",
        "description": "A leave request is reviewed by the supervisor, then approved by HR.",
        "steps": [
            {"name": "Supervisor review", "order": 1, "entity_status": "IN_REVIEW", "sla_hours": 48,
             "transitions": [
                 {"action": "RECOMMEND", "to_step": "HR approval", "roles": ["Supervisor"]},
                 {"action": "REJECT", "to_step": None, "roles": ["Supervisor"], "requires_comment": True},
             ]},
            {"name": "HR approval", "order": 2, "entity_status": "WITH_HR",
             "transitions": [
                 {"action": "APPROVE", "to_step": None, "roles": ["HR Officer"]},
                 {"action": "RETURN", "to_step": "Supervisor review", "roles": ["HR Officer"],
                  "requires_comment": True},
             ]},
        ],
    }

    WORKFLOWS = [LEAVE_APPROVAL]

    NOTES = {
        "leave-approval": WorkflowNote(
            area="Leave",
            governs="Approval of a leave request.",
            starts_when="A person submits a leave request.",
            worked_by="The requester's supervisor, then an HR officer.",
            on_missing='Submitting a leave request fails with "This process is not switched on".',
        ),
    }

This module:

1. **discovers** those designs in every installed app;
2. pairs each with its **annotation** — what the workflow governs, when an item
   opens, who works it, and what people see when it is missing;
3. **renders** ``docs/WORKFLOW_CATALOGUE.md`` from the live designs, so the
   step tables can never drift from what ships;
4. **serves the screens**: the same entries back the *Workflows → Catalogue*
   tab (``getWorkflowTemplates``) and the "start from a template" option
   (``createWorkflowFromTemplate``).

The documentation stays honest by enforcement
(``apps/workflows/tests/test_workflow_docs.py``): a design without an
annotation, or a change that was not regenerated, fails the build.

Regenerate with ``make workflow-docs``.
"""

from dataclasses import dataclass

from apps.core.exceptions import NotFoundError
from apps.core.registry import app_modules

MODULE = "workflows"
UNSORTED_AREA = "Other"

__all__ = [
    "CatalogTemplate",
    "WorkflowNote",
    "declared_notes",
    "area_order",
    "catalog_templates",
    "discover_specs",
    "ordered_keys",
    "problems",
    "render_markdown",
    "template_spec",
]


# ── annotations (the hand-written half, for the people who run the process) ──
@dataclass(frozen=True)
class WorkflowNote:
    area: str  # grouping headline in the catalogue
    governs: str  # the real-world process this workflow drives
    starts_when: str  # the action that opens a workflow item
    worked_by: str  # who acts on the open items
    on_missing: str  # exactly what people see when the workflow is absent/unpublished
    notes: str = ""  # contracts the design must keep (step names, semantics)


# ── discovery ────────────────────────────────────────────────────────────────
def _looks_like_spec(obj) -> bool:
    return (
        isinstance(obj, dict)
        and isinstance(obj.get("key"), str)
        and isinstance(obj.get("steps"), list)
        and all(isinstance(s, dict) and "name" in s and "transitions" in s for s in obj["steps"])
    )


def _declaring_modules():
    for app_config, module in app_modules(MODULE):
        # The engine's own package is also called `workflows`; it declares nothing.
        if app_config.name == "apps.workflows":
            continue
        yield app_config, module


def discover_specs() -> dict[str, dict]:
    """``{workflow key: {"spec": …, "declared_by": app label}}`` from every app."""
    found: dict[str, dict] = {}
    for app_config, module in _declaring_modules():
        for spec in getattr(module, "WORKFLOWS", []) or []:
            if _looks_like_spec(spec):
                found.setdefault(spec["key"], {"spec": spec, "declared_by": app_config.label})
    return found


def declared_notes() -> dict[str, WorkflowNote]:
    notes: dict[str, WorkflowNote] = {}
    for _app_config, module in _declaring_modules():
        for key, note in (getattr(module, "NOTES", {}) or {}).items():
            notes.setdefault(key, note)
    return notes


def area_order() -> list[str]:
    """Areas in the order apps declare them (an app may set ``AREA_ORDER``)."""
    ordered: list[str] = []
    for _app_config, module in _declaring_modules():
        for area in getattr(module, "AREA_ORDER", []) or []:
            if area not in ordered:
                ordered.append(area)
    for note in declared_notes().values():
        if note.area not in ordered:
            ordered.append(note.area)
    return ordered


def problems() -> list[str]:
    """Everything wrong with the declared designs and their annotations."""
    found: list[str] = []
    owners: dict[str, str] = {}
    notes = declared_notes()
    for app_config, module in _declaring_modules():
        for spec in getattr(module, "WORKFLOWS", []) or []:
            if not _looks_like_spec(spec):
                found.append(f"{app_config.label}: a WORKFLOWS entry is not a workflow design.")
                continue
            key = spec["key"]
            if key in owners:
                found.append(f"'{key}' is declared by both '{owners[key]}' and '{app_config.label}'.")
            owners.setdefault(key, app_config.label)
            if key not in notes:
                found.append(f"'{key}' ({app_config.label}) has no annotation in NOTES.")
    for key in notes:
        if key not in owners:
            found.append(f"NOTES has an entry for '{key}', but no app declares that workflow.")
    return found


# ── templates (the screen-facing, code-free view of the catalogue) ───────────
@dataclass(frozen=True)
class CatalogTemplate:
    """One catalogue entry as the screens see it: annotation + shipped design.

    Pure data — no database. :func:`apps.workflows.selectors.workflow_templates`
    decorates these with the install state (is the key present, published?).
    Attribute names mirror ``WorkflowTemplateType`` so graphene's default
    resolvers read them directly.
    """

    key: str
    name: str
    description: str
    area: str
    governs: str
    starts_when: str
    worked_by: str
    on_missing: str
    notes: str
    declared_by: str
    is_system: bool
    steps: list[dict]

    @property
    def step_count(self) -> int:
        return len(self.steps)

    @property
    def seed_command(self) -> str:
        """How the design gets installed."""
        return "seed"


def ordered_keys(discovered: dict[str, dict] | None = None) -> list[str]:
    """Catalogue keys in document order: by area, then key."""
    discovered = discover_specs() if discovered is None else discovered
    notes, areas = declared_notes(), area_order()
    return sorted(
        (key for key in notes if key in discovered),
        key=lambda key: (areas.index(notes[key].area), key),
    )


def _template_steps(spec: dict) -> list[dict]:
    """The design's steps normalised for display: sorted, every key present."""
    steps = []
    for step in sorted(spec["steps"], key=lambda s: s.get("order", 0)):
        steps.append(
            {
                "name": step["name"],
                "order": step.get("order", 0),
                "entity_status": step.get("entity_status", "") or "",
                "sla_hours": step.get("sla_hours"),
                "transitions": [
                    {
                        "action": t["action"],
                        "to_step": t.get("to_step"),
                        "is_terminal": not t.get("to_step"),
                        "roles": list(t.get("roles") or []),
                        "requires_comment": bool(t.get("requires_comment", False)),
                    }
                    for t in step.get("transitions", [])
                ],
            }
        )
    return steps


def _template(key: str, entry: dict, note: WorkflowNote) -> CatalogTemplate:
    spec = entry["spec"]
    return CatalogTemplate(
        key=key,
        name=spec.get("name") or key,
        description=spec.get("description") or "",
        area=note.area,
        governs=note.governs,
        starts_when=note.starts_when,
        worked_by=note.worked_by,
        on_missing=note.on_missing,
        notes=note.notes,
        declared_by=entry["declared_by"],
        # A declared design runs one of its app's own processes unless it
        # says otherwise with ``"is_system": False``.
        is_system=bool(spec.get("is_system", True)),
        steps=_template_steps(spec),
    )


def catalog_templates() -> list[CatalogTemplate]:
    """Every annotated, shipped design in document order."""
    discovered, notes = discover_specs(), declared_notes()
    return [_template(key, discovered[key], notes[key]) for key in ordered_keys(discovered)]


def template_spec(key: str) -> dict:
    """The raw import-shaped design for ``key`` (roles by name). Raises if unknown."""
    entry = discover_specs().get(key)
    if entry is None or key not in declared_notes():
        raise NotFoundError(f"No shipped workflow design with key '{key}'")
    return entry["spec"]


# ── rendering ────────────────────────────────────────────────────────────────
HEADER = """\
# Workflow Catalogue — every governed process and its workflow

> **Generated file — do not edit.** It is rendered from the workflow designs
> the apps declare (`apps/<app>/workflows.py`). Change the design or its
> annotation there, then run `make workflow-docs`.

Each process below is driven by the workflow engine. A workflow must be
**published** before the process it governs can be used. `make seed` installs
and publishes every design listed here that is not installed yet; a design an
administrator has changed is never overwritten.

## If something is not working

Find the process in the table. The last column is what people see when its
workflow is missing or not published. To fix it, open *Workflows* and publish
that design — or run `make seed` if it was never installed.

"""


def _transition_cell(transitions: list[dict]) -> str:
    parts = []
    for transition in transitions:
        target = f"→ {transition['to_step']}" if transition.get("to_step") else "→ ends the workflow"
        bits = [f"**{transition['action']}** {target}"]
        roles = transition.get("roles") or []
        bits.append(f"(roles: {', '.join(roles)})" if roles else "(anyone signed in)")
        if transition.get("requires_comment"):
            bits.append("comment required")
        parts.append(" ".join(bits))
    return "<br>".join(parts) or "—"


def _spec_section(spec: dict, declared_by: str, note: WorkflowNote) -> str:
    lines = [
        f"### {spec.get('name', spec['key'])}",
        "",
        f"*Key:* `{spec['key']}` · *declared by:* `apps/{declared_by}/workflows.py`",
        "",
    ]
    if spec.get("description"):
        lines += [f"> {spec['description']}", ""]
    lines += [
        f"- **Governs:** {note.governs}",
        f"- **An item opens when:** {note.starts_when}",
        f"- **Worked by:** {note.worked_by}",
        f"- **If it is missing or unpublished:** {note.on_missing}",
    ]
    if note.notes:
        lines.append(f"- **Design constraints:** {note.notes}")
    lines += [
        "",
        "| # | Step | Record status while waiting | Deadline | Actions |",
        "|---|------|-----------------------------|----------|---------|",
    ]
    for step in sorted(spec["steps"], key=lambda s: s.get("order", 0)):
        deadline = f"{step['sla_hours']} h" if step.get("sla_hours") else "—"
        lines.append(
            f"| {step.get('order', '')} | {step['name']} | `{step.get('entity_status', '')}` "
            f"| {deadline} | {_transition_cell(step.get('transitions', []))} |"
        )
    lines.append("")
    return "\n".join(lines)


def _error_matrix(discovered: dict[str, dict], notes: dict[str, WorkflowNote]) -> str:
    lines = [
        "| Workflow (key) | Area | People will notice |",
        "|----------------|------|--------------------|",
    ]
    for key in ordered_keys(discovered):
        lines.append(f"| `{key}` | {notes[key].area} | {notes[key].on_missing} |")
    lines.append("")
    return "\n".join(lines)


def render_markdown() -> str:
    discovered, notes = discover_specs(), declared_notes()
    keys = ordered_keys(discovered)
    if not keys:
        return HEADER + "_No app declares a workflow yet._\n"
    out = [HEADER, _error_matrix(discovered, notes)]
    for area in area_order():
        in_area = [key for key in keys if notes[key].area == area]
        if not in_area:
            continue
        out.append(f"\n## {area}\n")
        for key in in_area:
            entry = discovered[key]
            out.append(_spec_section(entry["spec"], entry["declared_by"], notes[key]))
    return "\n".join(out)
