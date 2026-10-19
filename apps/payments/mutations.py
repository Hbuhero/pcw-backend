import graphene

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.payments import services
from apps.payments.inputs import CashAccountInput
from apps.payments.permissions import MANAGE_CASH_ACCOUNTS
from apps.payments.types import CashAccountType


class CreateCashAccount(graphene.Mutation):
    class Arguments:
        input = CashAccountInput(required=True)

    Output = Response.get_response_type(CashAccountType)

    @classmethod
    @has_permission(permissions=[MANAGE_CASH_ACCOUNTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        row = services.create_cash_account(actor=current_user(info), **input)
        return Response.build_response(code=9001, info=info, data=row)


class UpdateCashAccount(graphene.Mutation):
    class Arguments:
        uid = graphene.UUID(required=True)
        input = CashAccountInput(required=True)

    Output = Response.get_response_type(CashAccountType)

    @classmethod
    @has_permission(permissions=[MANAGE_CASH_ACCOUNTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid, input):
        row = services.update_cash_account(
            actor=current_user(info),
            uid=uid,
            name=input.name,
            account_type=input.account_type,
            currency=input.currency,
        )
        return Response.build_response(code=9001, info=info, data=row)


class DeactivateCashAccount(graphene.Mutation):
    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(CashAccountType)

    @classmethod
    @has_permission(permissions=[MANAGE_CASH_ACCOUNTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        row = services.deactivate_cash_account(actor=current_user(info), uid=uid)
        return Response.build_response(code=9001, info=info, data=row)


class Mutation(graphene.ObjectType):
    create_cash_account = CreateCashAccount.Field(
        description="Create a cash account. permissions=['can_manage_cash_accounts']"
    )
    update_cash_account = UpdateCashAccount.Field(
        description="Update a cash account. permissions=['can_manage_cash_accounts']"
    )
    deactivate_cash_account = DeactivateCashAccount.Field(
        description="Deactivate a cash account. permissions=['can_manage_cash_accounts']"
    )
