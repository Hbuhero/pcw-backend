from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model

from apps.core.exceptions import ValidationError
from apps.core.graphql.pagination import Page


def pageable(sort_by, direction="DESC"):
    return SimpleNamespace(sort_by=sort_by, sort_direction=direction, page_number=1, items_per_page=10)


def test_sorting_by_a_field_the_model_lacks_is_a_validation_error_not_a_crash():
    # The user model has date_joined, not created_at: this used to answer 9004 "unexpected error".
    with pytest.raises(ValidationError) as caught:
        Page.build_response(code=9001, pageable=pageable("createdAt"), data=get_user_model().objects.all())
    assert caught.value.code == 9002
    assert "createdAt" in str(caught.value)


@pytest.mark.django_db
def test_a_field_the_model_has_sorts_normally():
    response = Page.build_response(
        code=9001, pageable=pageable("dateJoined", "ASC"), data=get_user_model().objects.all()
    )
    assert response["status"] is True
    assert response["page"] is not None
