from __future__ import annotations

from app.documents.normalization import normalize_document
from app.examples import park_policy
from app.storage.sqlite import PolicyVersionStatus, SQLiteRepository


def test_document_policy_version_and_hash_chained_audit() -> None:
    repository = SQLiteRepository(":memory:")
    try:
        document = normalize_document("Admission is $50.", source_name="policy.txt")
        repository.save_document(document, actor="alice")
        loaded = repository.get_document(document.document_id)
        assert loaded == document

        first = repository.create_policy_version(park_policy(), actor="alice", note="initial")
        published = repository.publish_policy_version(first.version_id, actor="reviewer")
        assert published.status == PolicyVersionStatus.PUBLISHED

        second = repository.create_policy_version(
            park_policy(), actor="alice", parent_version_id=first.version_id
        )
        repository.publish_policy_version(second.version_id, actor="reviewer")
        versions = repository.list_policy_versions(park_policy().module_id)
        status_by_id = {item.version_id: item.status for item in versions}
        assert status_by_id[first.version_id] == PolicyVersionStatus.ARCHIVED
        assert status_by_id[second.version_id] == PolicyVersionStatus.PUBLISHED

        events = repository.list_audit_events(limit=20)
        assert {item["event_type"] for item in events} >= {
            "DOCUMENT_INGESTED",
            "POLICY_VERSION_CREATED",
            "POLICY_VERSION_PUBLISHED",
        }
        assert repository.verify_audit_chain()
    finally:
        repository.close()


def test_draft_rules_cannot_be_published() -> None:
    from app.dsl.ast import PolicyModule, ReviewStatus
    from app.storage.sqlite import PublicationError

    repository = SQLiteRepository(":memory:")
    try:
        module = park_policy()
        draft_rule = module.rules[0].model_copy(update={"review_status": ReviewStatus.DRAFT})
        draft_module = PolicyModule(
            module_id="draft_publication_test",
            source_document_ids=module.source_document_ids,
            declarations=module.declarations,
            rules=(draft_rule, *module.rules[1:]),
        )
        version = repository.create_policy_version(draft_module, actor="alice")
        try:
            repository.publish_policy_version(version.version_id, actor="reviewer")
        except PublicationError as error:
            assert "still DRAFT" in str(error)
        else:
            raise AssertionError("draft rule was published")
    finally:
        repository.close()
