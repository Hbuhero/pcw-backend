"""Enumerations for single sign-on."""

import graphene

from apps.core.enums import BaseEnum


class ClientSystemStatusChoices(BaseEnum):
    ACTIVE = "ACTIVE"  # may sign people in
    DISABLED = "DISABLED"  # the kill-switch: refuses sign-ins and token exchanges


ClientSystemStatusEnum = graphene.Enum.from_enum(ClientSystemStatusChoices)
