import logging

import graphene

from apps.core.decorators import authenticated, has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.core.graphql.search import GenericSpecificationSearch
from apps.sso import selectors
from apps.sso.models import ClientSystemProfile
from apps.sso.permissions import MANAGE_SSO_CLIENTS, VIEW_SSO_CLIENTS
from apps.sso.types import ClientSystemType, ConnectedSystemType

logger = logging.getLogger(__name__)


class Query(graphene.ObjectType):
    get_client_systems_pageable = Page(
        ClientSystemType,
        search_dto=SearchDataDto(),
        description=(
            "Registered external client systems with connection counts. "
            "permissions=['can_view_sso_clients','can_manage_sso_clients']"
        ),
    )
    get_client_system = Response(
        ClientSystemType,
        uid=graphene.UUID(required=True),
        description="One client system. permissions=['can_view_sso_clients','can_manage_sso_clients']",
    )
    get_my_connected_systems = Response(
        ConnectedSystemType,
        description="External systems I have signed in to with my account here. Any authenticated user.",
    )

    @staticmethod
    @has_permission(permissions=[VIEW_SSO_CLIENTS, MANAGE_SSO_CLIENTS])
    @log_errors_and_warnings
    def resolve_get_client_systems_pageable(root, info, search_dto):
        filters = GenericSpecificationSearch.build_search_filters(search_dto, model=ClientSystemProfile)
        data = selectors.client_systems_queryset(filters)
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=data)

    @staticmethod
    @has_permission(permissions=[VIEW_SSO_CLIENTS, MANAGE_SSO_CLIENTS])
    @log_errors_and_warnings
    def resolve_get_client_system(root, info, uid):
        from apps.sso.services import get_client_system

        return Response.build_response(code=9001, info=info, data=get_client_system(uid))

    @staticmethod
    @authenticated()
    @log_errors_and_warnings
    def resolve_get_my_connected_systems(root, info):
        user = current_user(info)
        return Response.build_response(code=9001, info=info, data_list=list(selectors.my_connections(user)))
