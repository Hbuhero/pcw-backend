"""Signals emitted by the workflow engine.

The engine never touches host-app tables; instead it broadcasts every move so
domain apps stay decoupled and react in their own receivers::

    from django.dispatch import receiver
    from apps.workflows.signals import workflow_advanced, workflow_closed

    @receiver(workflow_advanced)
    def stamp_leave_status(sender, item, event, entity_status, **kwargs):
        if item.entity_type == "leave-request" and entity_status:
            LeaveRequest.objects.filter(uid=item.entity_uid).update(status=entity_status)

Every signal carries:
    * ``item``          — the :class:`~apps.workflows.models.WorkflowItem`
    * ``event``         — the :class:`~apps.workflows.models.WorkflowEvent` just logged
    * ``entity_status`` — the new step's ``entity_status`` (or the item's final
      status for ``workflow_closed``) — the label the host entity should carry.
"""

import django.dispatch

workflow_started = django.dispatch.Signal()  # an item entered its start step
workflow_advanced = django.dispatch.Signal()  # an item moved to another step
workflow_closed = django.dispatch.Signal()  # an item finished (approved/rejected/cancelled)
