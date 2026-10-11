"""Policy constants for the workflow engine.

Kept in one place so the engine and the services agree on the verb semantics.
"""

from apps.workflows.enums import WorkflowActionChoices, WorkflowItemStatusChoices

# A transition with no target step ends the workflow; the item's final status
# is derived from the verb. Only these verbs may be used on ending transitions.
TERMINAL_RESULTS = {
    WorkflowActionChoices.APPROVE.value: WorkflowItemStatusChoices.APPROVED.value,
    WorkflowActionChoices.ACKNOWLEDGE.value: WorkflowItemStatusChoices.APPROVED.value,
    WorkflowActionChoices.REJECT.value: WorkflowItemStatusChoices.REJECTED.value,
    WorkflowActionChoices.CANCEL.value: WorkflowItemStatusChoices.CANCELLED.value,
}

# The verb logged on the event that opens every item's history.
START_ACTION = WorkflowActionChoices.SUBMIT.value
