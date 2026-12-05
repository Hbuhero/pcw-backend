import graphene
from django.contrib.auth import get_user_model
from django.db.models import Q

from apps.core.graphql.pagination import SearchDataDto
from apps.core.graphql.search import GenericSpecificationSearch


def parsed_search_dto(combination: str):
    """The SearchDataDto exactly as a resolver receives it: GraphQL turns enum inputs into members."""
    seen = {}

    class Query(graphene.ObjectType):
        probe = graphene.String(search_dto=SearchDataDto(required=True))

        def resolve_probe(root, info, search_dto):
            seen["dto"] = search_dto
            return "ok"

    fields = (
        '[{fieldName: "firstName", searchType: Like, fieldValue: "sag"},'
        ' {fieldName: "email", searchType: Like, fieldValue: "sag"}]'
    )
    result = graphene.Schema(query=Query).execute(
        "{ probe(searchDto: {pageableParam: {pageNumber: 1, itemsPerPage: 10},"
        f" searchCombinationType: {combination}, searchFields: {fields}}}) }}"
    )
    assert result.errors is None, result.errors
    return seen["dto"]


def test_or_combination_from_graphql_ors_the_fields():
    # The enum arrives as SearchCombinationType.OR, not "OR": comparing it to the string ANDed every search.
    criteria = GenericSpecificationSearch.build_search_filters(
        parsed_search_dto("OR"), model=get_user_model()
    )
    assert criteria == Q(first_name__icontains="sag") | Q(email__icontains="sag")


def test_and_combination_from_graphql_ands_the_fields():
    criteria = GenericSpecificationSearch.build_search_filters(
        parsed_search_dto("AND"), model=get_user_model()
    )
    assert criteria == Q(first_name__icontains="sag") & Q(email__icontains="sag")
