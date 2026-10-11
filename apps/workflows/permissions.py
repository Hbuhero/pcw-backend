"""Permissions that guard workflow design and monitoring."""

from apps.core.catalogue import LEVEL_DECIDE, Group, Perm, RoleSpec

VIEW_WORKFLOWS = "can_view_workflows"
CREATE_WORKFLOW = "can_create_workflow"
EDIT_WORKFLOW = "can_edit_workflow"
DELETE_WORKFLOW = "can_delete_workflow"
APPROVE_WORKFLOW = "can_approve_workflow"
MANAGE_STEPS = "can_manage_workflow_steps"
VIEW_EXECUTIONS = "can_view_workflow_executions"

GROUPS = [
    Group(
        name="Workflow Management",
        description="The approval processes: their steps, who acts at each one, and what is running.",
        permissions=[
            Perm(
                VIEW_WORKFLOWS,
                "View workflows",
                "See the workflow designs, their steps and the catalogue of shipped designs. Read-only.",
            ),
            Perm(
                CREATE_WORKFLOW,
                "Create workflows",
                "Start a new workflow, from scratch or from a shipped design. It stays a draft "
                "until someone publishes it.",
            ),
            Perm(
                EDIT_WORKFLOW,
                "Edit workflows",
                "Rename a workflow, change its description, or archive it.",
            ),
            Perm(
                DELETE_WORKFLOW,
                "Delete workflows",
                "Remove a workflow that has nothing running on it. High impact: the process it "
                "governs stops working until a replacement is published.",
            ),
            Perm(
                APPROVE_WORKFLOW,
                "Publish workflows",
                "Switch a workflow on so new items use it, or take it back to draft. High impact: "
                "a published design decides who approves what.",
            ),
            Perm(
                MANAGE_STEPS,
                "Design workflow steps",
                "Change a workflow's steps, the actions at each step and the roles allowed to act.",
                level=LEVEL_DECIDE,
            ),
            Perm(
                VIEW_EXECUTIONS,
                "View running workflows",
                "See every item moving through a workflow, where it is waiting and its history. Read-only.",
            ),
        ],
    ),
]

ROLES = [
    RoleSpec(name="Security Auditor", permissions=[VIEW_WORKFLOWS, VIEW_EXECUTIONS]),
]
