"""The workflow catalogue: designs an app ships as data, their annotations,
the generated document, the template screens, the export/import round trip.

The tests declare a design of their own (``leave-approval``) through a fake
app module, so they hold whether or not the example app is installed.
"""

import json
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from apps.core.exceptions import NotFoundError
from apps.workflows import catalogue as designs
from apps.workflows import services
from apps.workflows.catalogue import WorkflowNote
from apps.workflows.models import Workflow

pytestmark = pytest.mark.django_db

KEY = "leave-approval"
ROLE = "Line Manager"

LEAVE_APPROVAL = {
    "key": KEY,
    "name": "Leave approval",
    "description": "A leave request is approved by the line manager.",
    "steps": [
        {
            "name": "Review",
            "order": 1,
            "entity_status": "IN_REVIEW",
            "sla_hours": 24,
            "transitions": [
                {"action": "APPROVE", "to_step": None, "roles": [ROLE]},
                {"action": "REJECT", "to_step": None, "roles": [ROLE], "requires_comment": True},
            ],
        },
    ],
}


class LeaveModule:
    WORKFLOWS = [LEAVE_APPROVAL]
    AREA_ORDER = ["Leave"]
    NOTES = {
        KEY: WorkflowNote(
            area="Leave",
            governs="Whether a leave request is granted.",
            starts_when="A person submits a leave request.",
            worked_by=f'Anyone holding the "{ROLE}" role.',
            on_missing='Submitting leave fails with "This process is not switched on."',
        )
    }


class LeaveApp:
    label = "leave"
    name = "apps.leave"


@pytest.fixture
def declared(monkeypatch):
    """Only the test design is declared (the example app's, if present, is hidden)."""
    monkeypatch.setattr(designs, "_declaring_modules", lambda: [(LeaveApp, LeaveModule)])


@pytest.fixture
def manager_role(make_role):
    return make_role(ROLE, [])


def seed_designs() -> str:
    from apps.workflows import seed

    class Command:
        stdout = StringIO()

    seed.run(Command)
    return Command.stdout.getvalue()


def test_every_shipped_design_is_annotated(declared):
    assert designs.problems() == []
    discovered = designs.discover_specs()
    assert discovered[KEY]["declared_by"] == "leave"
    assert set(designs.declared_notes()) == set(discovered) == {KEY}
    assert designs.area_order() == ["Leave"] and designs.ordered_keys() == [KEY]


def test_the_installed_catalogue_is_sound():
    """Whatever the installed apps declare must pass the same checks."""
    assert designs.problems() == []
    assert set(designs.declared_notes()) == set(designs.discover_specs())


def test_problems_are_named(monkeypatch):
    class Module:
        WORKFLOWS = [{"key": "orphan", "steps": []}, {"not": "a spec"}, {"key": KEY, "steps": []}]
        NOTES = {"ghost": WorkflowNote(area="X", governs="", starts_when="", worked_by="", on_missing="")}
        AREA_ORDER = ["X"]

    class GhostApp:
        label = "ghostapp"
        name = "apps.ghostapp"

    monkeypatch.setattr(designs, "_declaring_modules", lambda: [(LeaveApp, LeaveModule), (GhostApp, Module)])
    problems = designs.problems()
    assert any("has no annotation" in p and "orphan" in p for p in problems)
    assert any("not a workflow design" in p for p in problems)
    assert any(f"'{KEY}' is declared by both" in p for p in problems)
    assert any("NOTES has an entry for 'ghost'" in p for p in problems)


def test_the_generated_document_is_current():
    from apps.workflows.management.commands.sync_workflow_docs import DOC_PATH

    assert DOC_PATH.exists(), "run `make workflow-docs`"
    assert DOC_PATH.read_text() == designs.render_markdown(), (
        "docs/WORKFLOW_CATALOGUE.md is stale — run `make workflow-docs` and commit it"
    )
    call_command("sync_workflow_docs", "--check", stdout=StringIO())


def test_the_document_check_fails_when_stale(tmp_path, monkeypatch):
    from apps.workflows.management.commands import sync_workflow_docs as command

    monkeypatch.setattr(command, "DOC_PATH", tmp_path / "WORKFLOW_CATALOGUE.md")
    with pytest.raises(CommandError):
        call_command("sync_workflow_docs", "--check")
    call_command("sync_workflow_docs", stdout=StringIO())
    assert (tmp_path / "WORKFLOW_CATALOGUE.md").read_text().startswith("# Workflow Catalogue")
    call_command("sync_workflow_docs", "--check", stdout=StringIO())


def test_the_rendered_document_explains_each_design(declared):
    rendered = designs.render_markdown()
    assert "| `leave-approval` | Leave |" in rendered
    assert "*declared by:* `apps/leave/workflows.py`" in rendered
    assert "**REJECT** → ends the workflow" in rendered and "comment required" in rendered
    assert "This process is not switched on" in rendered and "24 h" in rendered


def test_templates_carry_their_install_state(declared, gql, admin, manager_role):
    template = designs.catalog_templates()[0]
    assert template.key == KEY and template.declared_by == "leave" and template.step_count == 1
    assert template.is_system and template.seed_command == "seed"
    assert template.steps[0]["transitions"][0]["roles"] == [ROLE]

    rows = gql(
        "query { getWorkflowTemplates { code dataList { key installedUid installedStatus stepCount } } }",
        user=admin,
    )["dataList"]
    assert rows == [{"key": KEY, "installedUid": None, "installedStatus": None, "stepCount": 1}]

    assert f"workflow '{KEY}' installed and published" in seed_designs()
    rows = gql("query { getWorkflowTemplates { dataList { key installedStatus } } }", user=admin)["dataList"]
    assert rows[0]["installedStatus"] == "PUBLISHED"
    assert "0 workflow design(s) installed" in seed_designs()  # a second run installs nothing more
    assert Workflow.objects.filter(key=KEY).count() == 1


def test_missing_roles_are_reported_not_fatal(declared):
    assert f"roles not found here: {ROLE}" in seed_designs()
    assert Workflow.objects.get(key=KEY).status == "PUBLISHED"


def test_a_removed_design_is_not_reinstalled(declared, manager_role):
    seed_designs()
    Workflow.objects.get(key=KEY).delete()
    seed_designs()
    assert not Workflow.objects.filter(key=KEY).exists()


def test_starting_a_new_workflow_from_a_template(declared, gql, admin, manager_role):
    workflow, missing = services.create_workflow_from_template(
        template_key=KEY, key="sick-leave-approval", name="Sick leave approval"
    )
    assert workflow.status == "DRAFT" and workflow.steps.count() == 1 and missing == []
    with pytest.raises(NotFoundError):
        designs.template_spec("no-such-template")

    created = gql(
        "mutation C($input: WorkflowFromTemplateInput!) { createWorkflowFromTemplate(input: $input) { code message data { key status } } }",
        {"input": {"templateKey": KEY, "key": "unpaid-leave", "name": "Unpaid leave"}},
        user=admin,
    )
    assert created["code"] == 9001 and created["data"] == {"key": "unpaid-leave", "status": "DRAFT"}
    assert "1 step(s)" in created["message"]


def test_a_template_names_the_roles_the_environment_lacks(declared):
    _, missing = services.create_workflow_from_template(template_key=KEY, key="x-approval", name="X")
    assert missing == [ROLE]


def test_export_and_import_round_trip(declared, tmp_path, manager_role):
    seed_designs()
    out = StringIO()
    call_command("export_workflows", "--key", KEY, stdout=out)
    exported = json.loads(out.getvalue())
    specs = exported if isinstance(exported, list) else [exported]
    assert specs[0]["key"] == KEY and specs[0]["steps"][0]["transitions"][0]["roles"] == [ROLE]

    specs[0]["key"] = "imported-approval"
    specs[0]["name"] = "Imported approval"
    path = tmp_path / "designs.json"
    path.write_text(json.dumps(specs))
    call_command("import_workflows", str(path), "--publish", stdout=StringIO())
    imported = Workflow.objects.get(key="imported-approval")
    assert imported.status == "PUBLISHED" and imported.steps.count() == 1
    with pytest.raises(CommandError):
        call_command("import_workflows", str(tmp_path / "missing.json"))
