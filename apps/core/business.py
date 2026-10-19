"""Shared boundaries for business commands and register queries."""

from collections.abc import Collection, Mapping
from types import SimpleNamespace
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser

from apps.core.exceptions import PermissionDeniedError, ValidationError
from apps.core.graphql.pagination import SearchDataDto
from apps.core.hooks import resolve_permissions
from apps.core.utils import Utils, camel_to_snake


def require_permission(*, actor: AbstractBaseUser, permission: str) -> None:
    """Authorize a business operation using the application's permission rules."""
    if permission not in resolve_permissions(actor):
        raise PermissionDeniedError()


def split_save_input(
    supplied_input: Mapping,
    *,
    required_on_create: Collection[str],
) -> tuple[UUID | None, dict]:
    """Separate identity from supplied fields and preserve explicit null updates."""
    supplied_values = dict(supplied_input)
    uid = supplied_values.pop("uid", None)

    if uid is None and not Utils.empty_and_null_checker(
        SimpleNamespace(**supplied_values),
        required_on_create,
    ):
        raise ValidationError("Supply the required values.", code=9005)

    return uid, supplied_values


def validate_pageable(
    search_dto: SearchDataDto,
    *,
    sortable: Collection[str],
    searchable: Collection[str],
) -> None:
    """Restrict generic register lookups to explicitly exposed field names."""
    sort_field = camel_to_snake(search_dto.pageable_param.sort_by or "id")
    if sort_field not in sortable:
        raise ValidationError("Select a supported sort field.")

    for clause in search_dto.search_fields or []:
        if camel_to_snake(clause.field_name) not in searchable:
            raise ValidationError("Select a supported search field.")
