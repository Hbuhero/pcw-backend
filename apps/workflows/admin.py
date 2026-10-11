"""Admin registrations for the workflow domain."""

from django.contrib import admin

from apps.workflows.models import (
    Workflow,
    WorkflowEvent,
    WorkflowItem,
    WorkflowStep,
    WorkflowTransition,
)


class WorkflowStepInline(admin.TabularInline):
    model = WorkflowStep
    extra = 0
    fields = ("order", "name", "entity_status", "sla_hours")
    ordering = ("order",)
    show_change_link = True


@admin.register(Workflow)
class WorkflowAdmin(admin.ModelAdmin):
    list_display = ("name", "key", "status", "active", "created_at")
    list_filter = ("status", "active")
    search_fields = ("name", "key", "description")
    readonly_fields = ("uid",)
    inlines = (WorkflowStepInline,)


class WorkflowTransitionInline(admin.TabularInline):
    model = WorkflowTransition
    fk_name = "step"
    extra = 0
    fields = ("action", "to_step", "requires_comment")
    autocomplete_fields = ("to_step",)


@admin.register(WorkflowStep)
class WorkflowStepAdmin(admin.ModelAdmin):
    list_display = ("name", "workflow", "order", "entity_status", "sla_hours", "active")
    list_filter = ("workflow",)
    search_fields = ("name", "workflow__name", "workflow__key")
    autocomplete_fields = ("workflow",)
    inlines = (WorkflowTransitionInline,)


@admin.register(WorkflowItem)
class WorkflowItemAdmin(admin.ModelAdmin):
    list_display = ("entity_uid", "entity_type", "workflow", "current_step", "status", "due_at")
    list_filter = ("status", "workflow")
    search_fields = ("entity_uid", "entity_type")
    autocomplete_fields = ("workflow", "current_step")
    readonly_fields = ("uid",)


@admin.register(WorkflowEvent)
class WorkflowEventAdmin(admin.ModelAdmin):
    list_display = ("item", "action", "from_step_name", "to_step_name", "role_name", "created_at")
    list_filter = ("action",)
    search_fields = ("item__entity_uid", "role_name", "comment")
    # Append-only audit view — every field read-only.
    readonly_fields = [f.name for f in WorkflowEvent._meta.fields]
