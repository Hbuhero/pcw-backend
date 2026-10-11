"""Enumerations of the workflow engine.

A Workflow (keyed by a free-form slug, e.g. "leave-approval") is an ordered
list of WorkflowSteps; each step exposes WorkflowTransitions ("at this step,
these roles may perform this action, and the item then moves there / ends").
Three small enums classify the pieces.
"""

import graphene

from apps.core.enums import BaseEnum


# ── Workflow action — the verb on the button an actor clicks ─────────────────
# The verb is presentation + audit vocabulary only; *where* the item goes is
# defined by the transition's target, so no per-verb semantics are hard-coded
# (adding a new verb is a one-line change here).
class WorkflowActionChoices(BaseEnum):
    SUBMIT = "SUBMIT"  # send (or resend) the item into review
    APPROVE = "APPROVE"  # accept — advance or finish approved
    VERIFY = "VERIFY"  # confirm details are correct
    RECOMMEND = "RECOMMEND"  # endorse before a final approver
    FORWARD = "FORWARD"  # pass on without a verdict
    ACKNOWLEDGE = "ACKNOWLEDGE"  # mark as seen / noted
    REQUEST_CHANGES = "REQUEST_CHANGES"  # ask the originator to fix something
    RETURN = "RETURN"  # send back to an earlier step
    REJECT = "REJECT"  # decline — finish rejected
    CANCEL = "CANCEL"  # abort the process


WorkflowActionEnum = graphene.Enum.from_enum(WorkflowActionChoices)


# ── Workflow lifecycle status (the design itself) ────────────────────────────
class WorkflowStatusChoices(BaseEnum):
    DRAFT = "DRAFT"  # being designed; items cannot start on it
    PUBLISHED = "PUBLISHED"  # validated and live
    ARCHIVED = "ARCHIVED"  # retired; running items finish, new ones cannot start


WorkflowStatusEnum = graphene.Enum.from_enum(WorkflowStatusChoices)


# ── Workflow item status (one record's journey through a workflow) ───────────
class WorkflowItemStatusChoices(BaseEnum):
    IN_PROGRESS = "IN_PROGRESS"  # sitting at a step, waiting for an actor
    APPROVED = "APPROVED"  # finished successfully
    REJECTED = "REJECTED"  # finished declined
    CANCELLED = "CANCELLED"  # aborted before a verdict


WorkflowItemStatusEnum = graphene.Enum.from_enum(WorkflowItemStatusChoices)
