"""Currency commands exposed through GraphQL."""

import graphene

from apps.business_settings import services
from apps.business_settings.inputs import CurrencyInput
from apps.business_settings.permissions import MANAGE_CURRENCIES
from apps.business_settings.types import CurrencyType
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.core.utils import Utils


class CreateUpdateCurrency(graphene.Mutation):
    class Arguments:
        input = CurrencyInput(required=True)

    Output = Response.get_response_type(CurrencyType)

    @classmethod
    @has_permission(permissions=[MANAGE_CURRENCIES])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        actor = current_user(info)
        if "uid" in input and not Utils.empty_and_null_checker(input, ["uid"]):
            return Response.build_response(code=9005, info=info)
        if not Utils.empty_and_null_checker(input, ["code", "name", "decimal_places"]):
            return Response.build_response(code=9005, info=info)

        if input.uid is None:
            currency = services.create_currency(
                actor=actor,
                code=input.code,
                name=input.name,
                symbol=input.symbol,
                decimal_places=input.decimal_places,
            )
            return Response.build_response(code=9001, info=info, data=currency)

        else:
            currency = services.update_currency(
                actor=actor,
                uid=input.uid,
                code=input.code,
                name=input.name,
                symbol=input.symbol,
                decimal_places=input.decimal_places,
            )
            return Response.build_response(code=9001, info=info, data=currency)


class DeactivateCurrency(graphene.Mutation):
    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(CurrencyType)

    @classmethod
    @has_permission(permissions=[MANAGE_CURRENCIES])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        row = services.deactivate_currency(actor=current_user(info), uid=uid)
        return Response.build_response(code=9001, info=info, data=row)


class Mutation(graphene.ObjectType):
    save_currency = CreateUpdateCurrency.Field(
        description="Create or update a currency. permissions=['can_manage_currencies']"
    )
    deactivate_currency = DeactivateCurrency.Field(
        description="Deactivate a currency. permissions=['can_manage_currencies']"
    )
