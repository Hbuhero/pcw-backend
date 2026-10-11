"""The GraphQL surface of the workflow module: design, publish, run."""

import pytest

pytestmark = pytest.mark.django_db

PAGE = {"searchDto": {"pageableParam": {"pageNumber": 1, "itemsPerPage": 20}}}
ENTITY = "00000000-0000-7000-8000-00000000abcd"


@pytest.fixture
def designer(make_user, grant):
    person = make_user(account_type="Internal")
    grant(
        person,
        "can_view_workflows",
        "can_create_workflow",
        "can_edit_workflow",
        "can_delete_workflow",
        "can_approve_workflow",
        "can_manage_workflow_steps",
        "can_view_workflow_executions",
    )
    return person


@pytest.fixture
def reviewer_role(make_role):
    return make_role("Reviewers", [])


def design_query(uid, role_uid):
    return {
        "input": {
            "workflowUid": uid,
            "steps": [
                {
                    "name": "Review",
                    "order": 1,
                    "entityStatus": "IN_REVIEW",
                    "slaHours": 24,
                    "transitions": [
                        {"action": "APPROVE", "toStep": "Done", "roles": [role_uid]},
                        {"action": "REJECT", "roles": [role_uid], "requiresComment": True},
                    ],
                },
                {
                    "name": "Done",
                    "order": 2,
                    "entityStatus": "DONE",
                    "transitions": [{"action": "ACKNOWLEDGE", "roles": [role_uid]}],
                },
            ],
        }
    }


def test_designing_publishing_and_running_a_workflow(gql, designer, reviewer_role, make_user, catalogue):
    created = gql(
        "mutation C($input: WorkflowInput!) { createWorkflow(input: $input) { code data { uid key status stepCount } } }",
        {"input": {"key": "leave-approval", "name": "Leave approval", "description": "Who approves leave."}},
        user=designer,
    )
    assert (
        created["code"] == 9001 and created["data"]["status"] == "DRAFT" and created["data"]["stepCount"] == 0
    )
    uid = created["data"]["uid"]
    assert (
        gql(
            "mutation C($input: WorkflowInput!) { createWorkflow(input: $input) { code } }",
            {"input": {"key": "x"}},
            user=designer,
        )["code"]
        == 9005
    )

    renamed = gql(
        "mutation U($input: WorkflowInput!) { updateWorkflow(input: $input) { code data { name } } }",
        {"input": {"uid": uid, "name": "Annual leave approval"}},
        user=designer,
    )
    assert renamed["data"]["name"] == "Annual leave approval"

    # An empty design cannot be published.
    assert (
        gql("mutation P($uid: UUID!) { publishWorkflow(uid: $uid) { code } }", {"uid": uid}, user=designer)[
            "code"
        ]
        != 9001
    )

    saved = gql(
        "mutation S($input: SaveWorkflowDesignInput!) { saveWorkflowDesign(input: $input) { code data { stepCount steps { name transitions { action toStepName isTerminal requiresComment roles { name } } } } } }",
        design_query(uid, str(reviewer_role.uid)),
        user=designer,
    )
    assert saved["code"] == 9001 and saved["data"]["stepCount"] == 2
    review = saved["data"]["steps"][0]
    assert review["transitions"][0] == {
        "action": "APPROVE",
        "toStepName": "Done",
        "isTerminal": False,
        "requiresComment": False,
        "roles": [{"name": "Reviewers"}],
    }
    assert review["transitions"][1]["isTerminal"] and review["transitions"][1]["requiresComment"]

    published = gql(
        "mutation P($uid: UUID!) { publishWorkflow(uid: $uid) { code data { status } } }",
        {"uid": uid},
        user=designer,
    )
    assert published["data"]["status"] == "PUBLISHED"
    fetched = gql(
        "query G($uid: UUID!) { getWorkflow(uid: $uid) { code data { key status steps { name } } } }",
        {"uid": uid},
        user=designer,
    )
    assert [step["name"] for step in fetched["data"]["steps"]] == ["Review", "Done"]
    listed = gql(
        "query L($searchDto: SearchDataDto!, $filtering: WorkflowFilterInput) { getWorkflowsPageable(searchDto: $searchDto, filtering: $filtering) { content { key } page { totalElements } } }",
        {**PAGE, "filtering": {"status": "PUBLISHED"}},
        user=designer,
    )
    assert listed["content"] == [{"key": "leave-approval"}]
    verbs = gql("query { getWorkflowActionCatalog { dataList { action endsWorkflowAs } } }", user=designer)[
        "dataList"
    ]
    assert {"action": "APPROVE", "endsWorkflowAs": "APPROVED"} in verbs

    # Running it: anyone may start; only the transition's roles may act.
    requester = make_user()
    reviewer = make_user(account_type="Internal")
    catalogue.grant_role(reviewer, reviewer_role)
    started = gql(
        'mutation S($uid: UUID!) { startWorkflow(workflowKey: "leave-approval", entityUid: $uid, entityType: "leave") { code data { status currentStepName workflowKey } } }',
        {"uid": ENTITY},
        user=requester,
    )
    assert started["data"] == {
        "status": "IN_PROGRESS",
        "currentStepName": "Review",
        "workflowKey": "leave-approval",
    }
    assert (
        gql(
            'mutation S($uid: UUID!) { startWorkflow(workflowKey: "leave-approval", entityUid: $uid) { code } }',
            {"uid": ENTITY},
            user=requester,
        )["code"]
        != 9001
    )

    state = gql(
        "query W($uid: UUID!) { getEntityWorkflowState(entityUid: $uid) { code data { item { status } availableActions { action isTerminal requiresComment } history { action } } } }",
        {"uid": ENTITY},
        user=reviewer,
    )
    assert [row["action"] for row in state["data"]["availableActions"]] == ["APPROVE", "REJECT"]
    assert (
        gql(
            "query W($uid: UUID!) { getEntityWorkflowState(entityUid: $uid) { data { availableActions { action } } } }",
            {"uid": ENTITY},
            user=requester,
        )["data"]["availableActions"]
        == []
    )
    assert (
        gql(
            "query W($uid: UUID!) { getEntityWorkflowState(entityUid: $uid) { code } }",
            {"uid": "00000000-0000-7000-8000-000000000000"},
            user=requester,
        )["code"]
        == 9003
    )

    refused = gql(
        "mutation A($uid: UUID!) { executeWorkflowAction(entityUid: $uid, action: APPROVE) { code } }",
        {"uid": ENTITY},
        user=requester,
    )
    assert refused["code"] == 9000  # not one of the transition's roles
    moved = gql(
        "mutation A($uid: UUID!) { executeWorkflowAction(entityUid: $uid, action: APPROVE) { code data { status currentStepName } } }",
        {"uid": ENTITY},
        user=reviewer,
    )
    assert moved["data"] == {"status": "IN_PROGRESS", "currentStepName": "Done"}
    closed = gql(
        'mutation A($uid: UUID!) { executeWorkflowAction(entityUid: $uid, action: ACKNOWLEDGE, comment: "noted") { code data { status currentStepName } } }',
        {"uid": ENTITY},
        user=reviewer,
    )
    assert closed["data"]["status"] == "APPROVED" and closed["data"]["currentStepName"] is None

    items = gql(
        "query I($searchDto: SearchDataDto!, $filtering: WorkflowItemFilterInput) { getWorkflowItemsPageable(searchDto: $searchDto, filtering: $filtering) { content { status entityType } page { totalElements } } }",
        {**PAGE, "filtering": {"status": "APPROVED", "entityType": "leave"}},
        user=designer,
    )
    assert items["page"]["totalElements"] == 1
    events = gql(
        "query E($searchDto: SearchDataDto!, $filtering: WorkflowEventFilterInput) { getWorkflowEventsPageable(searchDto: $searchDto, filtering: $filtering) { content { action actorName } page { totalElements } } }",
        {**PAGE, "filtering": {"entityUid": ENTITY}},
        user=designer,
    )
    assert [row["action"] for row in events["content"]] == ["ACKNOWLEDGE", "APPROVE", "SUBMIT"] or events[
        "page"
    ]["totalElements"] == 3
    assert (
        gql(
            "query I($searchDto: SearchDataDto!) { getWorkflowItemsPageable(searchDto: $searchDto) { code } }",
            PAGE,
            user=requester,
        )["code"]
        == 9000
    )

    # Lifecycle of the design afterwards.
    assert (
        gql(
            "mutation R($uid: UUID!) { revertWorkflowToDraft(uid: $uid) { code data { status } } }",
            {"uid": uid},
            user=designer,
        )["data"]["status"]
        == "DRAFT"
    )
    assert (
        gql("mutation P($uid: UUID!) { publishWorkflow(uid: $uid) { code } }", {"uid": uid}, user=designer)[
            "code"
        ]
        == 9001
    )
    assert (
        gql(
            "mutation X($uid: UUID!) { archiveWorkflow(uid: $uid) { code data { status } } }",
            {"uid": uid},
            user=designer,
        )["data"]["status"]
        == "ARCHIVED"
    )
    assert (
        gql("mutation D($uid: UUID!) { deleteWorkflow(uid: $uid) { code } }", {"uid": uid}, user=requester)[
            "code"
        ]
        == 9000
    )
    assert (
        gql("mutation D($uid: UUID!) { deleteWorkflow(uid: $uid) { code } }", {"uid": uid}, user=designer)[
            "code"
        ]
        == 9001
    )


def test_a_design_is_linted_before_it_is_saved(gql, designer, reviewer_role):
    uid = gql(
        "mutation C($input: WorkflowInput!) { createWorkflow(input: $input) { data { uid } } }",
        {"input": {"key": "broken", "name": "Broken"}},
        user=designer,
    )["data"]["uid"]
    dangling = design_query(uid, str(reviewer_role.uid))
    dangling["input"]["steps"][0]["transitions"][0]["toStep"] = "Nowhere"
    refused = gql(
        "mutation S($input: SaveWorkflowDesignInput!) { saveWorkflowDesign(input: $input) { code message } }",
        dangling,
        user=designer,
    )
    assert refused["code"] != 9001 and "Nowhere" in refused["message"]
    unknown_role = design_query(uid, "00000000-0000-7000-8000-000000000000")
    assert (
        gql(
            "mutation S($input: SaveWorkflowDesignInput!) { saveWorkflowDesign(input: $input) { code } }",
            unknown_role,
            user=designer,
        )["code"]
        != 9001
    )
