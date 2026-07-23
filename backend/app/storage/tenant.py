from __future__ import annotations

from typing import Any

from app.dsl.ast import PolicyModule
from app.storage.sqlite import SQLiteRepository, StorageNotFoundError


class TenantScopedRepository:
    """Tenant-enforcing facade over a repository.

    Ownership is recorded separately from domain payloads so legacy policy bundles
    remain byte-for-byte stable. Every root resource receives one immutable tenant
    binding. Cross-tenant reads intentionally return not-found semantics.
    """

    def __init__(self, repository: SQLiteRepository, tenant_id: str) -> None:
        if not tenant_id.strip():
            raise ValueError("tenant_id is required")
        self.repository = repository
        self.tenant_id = tenant_id

    def _bind(self, resource_type: str, resource_id: str) -> None:
        self.repository.bind_resource_tenant(
            resource_type=resource_type,
            resource_id=resource_id,
            tenant_id=self.tenant_id,
        )

    def _assert(self, resource_type: str, resource_id: str) -> None:
        self.repository.assert_resource_tenant(
            resource_type=resource_type,
            resource_id=resource_id,
            tenant_id=self.tenant_id,
        )

    def save_document(self, document: Any, *, actor: str = "system") -> Any:
        result = self.repository.save_document(document, actor=actor)
        self._bind("DOCUMENT", document.document_id)
        return result

    def save_structured_document(self, document: Any, *, actor: str = "system") -> Any:
        result = self.repository.save_structured_document(document, actor=actor)
        self._bind("DOCUMENT", document.document.document_id)
        return result

    def list_documents(self, *, limit: int = 100) -> list[dict[str, Any]]:
        if limit < 1 or limit > 10_000:
            raise ValueError("limit must be between 1 and 10000")
        allowed = set(
            self.repository.list_tenant_resource_ids(
                tenant_id=self.tenant_id, resource_type="DOCUMENT"
            )
        )
        # Fetch extra rows before filtering, while still respecting the caller limit.
        values = self.repository.list_documents(limit=max(limit, min(5000, len(allowed) + limit)))
        return [item for item in values if item["document_id"] in allowed][:limit]

    def get_document(self, document_id: str) -> Any:
        self._assert("DOCUMENT", document_id)
        return self.repository.get_document(document_id)

    def get_structured_document(self, document_id: str) -> Any:
        self._assert("DOCUMENT", document_id)
        return self.repository.get_structured_document(document_id)

    def create_policy_version(
        self,
        module: PolicyModule,
        *,
        actor: str,
        note: str | None = None,
        parent_version_id: str | None = None,
    ) -> Any:
        for document_id in module.source_document_ids:
            self._assert("DOCUMENT", document_id)
        owner = self.repository.resource_tenant(
            resource_type="POLICY_MODEL", resource_id=module.module_id
        )
        if owner is not None and owner != self.tenant_id:
            raise StorageNotFoundError(f"policy model not found: {module.module_id}")
        if parent_version_id is not None:
            self._assert("POLICY_VERSION", parent_version_id)
        result = self.repository.create_policy_version(
            module,
            actor=actor,
            note=note,
            parent_version_id=parent_version_id,
        )
        self._bind("POLICY_MODEL", result.model_id)
        self._bind("POLICY_VERSION", result.version_id)
        return result

    def get_policy_version(self, version_id: str) -> Any:
        self._assert("POLICY_VERSION", version_id)
        return self.repository.get_policy_version(version_id)

    def list_policy_versions(self, model_id: str) -> list[Any]:
        self._assert("POLICY_MODEL", model_id)
        return self.repository.list_policy_versions(model_id)

    def assess_publication_readiness(self, version_id: str, **kwargs: Any) -> Any:
        self._assert("POLICY_VERSION", version_id)
        return self.repository.assess_publication_readiness(version_id, **kwargs)

    def publish_policy_version(self, version_id: str, **kwargs: Any) -> Any:
        self._assert("POLICY_VERSION", version_id)
        return self.repository.publish_policy_version(version_id, **kwargs)

    def create_policy_build(self, **kwargs: Any) -> Any:
        document_id = str(kwargs["document_id"])
        model_id = str(kwargs["model_id"])
        self._assert("DOCUMENT", document_id)
        owner = self.repository.resource_tenant(resource_type="POLICY_MODEL", resource_id=model_id)
        if owner is not None and owner != self.tenant_id:
            raise StorageNotFoundError(f"policy model not found: {model_id}")
        base_version_id = kwargs.get("base_version_id")
        if base_version_id is not None:
            self._assert("POLICY_VERSION", str(base_version_id))
        result = self.repository.create_policy_build(**kwargs)
        self._bind("POLICY_MODEL", model_id)
        self._bind("POLICY_BUILD", result.build_id)
        return result

    def get_policy_build(self, build_id: str) -> Any:
        self._assert("POLICY_BUILD", build_id)
        return self.repository.get_policy_build(build_id)

    def lease_next_span_job(self, **kwargs: Any) -> Any:
        build_id = kwargs.get("build_id")
        if build_id is not None:
            self._assert("POLICY_BUILD", str(build_id))
            result = self.repository.lease_next_span_job(**kwargs)
        else:
            result = None
            build_ids = self.repository.list_tenant_resource_ids(
                tenant_id=self.tenant_id, resource_type="POLICY_BUILD"
            )
            for candidate in build_ids:
                scoped = dict(kwargs)
                scoped["build_id"] = candidate
                result = self.repository.lease_next_span_job(**scoped)
                if result is not None:
                    break
        if result is not None:
            self._bind("SPAN_JOB", result.job_id)
        return result

    def get_span_job(self, job_id: str) -> Any:
        self._assert("SPAN_JOB", job_id)
        return self.repository.get_span_job(job_id)

    def heartbeat_span_job(self, **kwargs: Any) -> Any:
        self._assert("SPAN_JOB", str(kwargs["job_id"]))
        return self.repository.heartbeat_span_job(**kwargs)

    def fail_span_job(self, **kwargs: Any) -> Any:
        self._assert("SPAN_JOB", str(kwargs["job_id"]))
        return self.repository.fail_span_job(**kwargs)

    def update_policy_build_span(self, **kwargs: Any) -> Any:
        self._assert("POLICY_BUILD", str(kwargs["build_id"]))
        return self.repository.update_policy_build_span(**kwargs)

    def save_policy_build_composition(self, **kwargs: Any) -> Any:
        self._assert("POLICY_BUILD", str(kwargs["build_id"]))
        return self.repository.save_policy_build_composition(**kwargs)

    def record_review_decision(self, **kwargs: Any) -> Any:
        self._assert("POLICY_VERSION", str(kwargs["version_id"]))
        return self.repository.record_review_decision(**kwargs)

    def list_review_decisions(self, version_id: str) -> Any:
        self._assert("POLICY_VERSION", version_id)
        return self.repository.list_review_decisions(version_id)

    def get_review_summary(self, version_id: str) -> Any:
        self._assert("POLICY_VERSION", version_id)
        return self.repository.get_review_summary(version_id)

    def create_policy_test_suite(self, **kwargs: Any) -> Any:
        self._assert("POLICY_VERSION", str(kwargs["version_id"]))
        result = self.repository.create_policy_test_suite(**kwargs)
        self._bind("POLICY_TEST_SUITE", result.suite_id)
        return result

    def list_policy_test_suites(self, version_id: str) -> Any:
        self._assert("POLICY_VERSION", version_id)
        return self.repository.list_policy_test_suites(version_id)

    def set_policy_test_suite_status(self, **kwargs: Any) -> Any:
        self._assert("POLICY_TEST_SUITE", str(kwargs["suite_id"]))
        return self.repository.set_policy_test_suite_status(**kwargs)

    def run_policy_test_suite(self, **kwargs: Any) -> Any:
        self._assert("POLICY_TEST_SUITE", str(kwargs["suite_id"]))
        return self.repository.run_policy_test_suite(**kwargs)

    def get_latest_policy_test_run(self, suite_id: str) -> Any:
        self._assert("POLICY_TEST_SUITE", suite_id)
        return self.repository.get_latest_policy_test_run(suite_id)

    def record_verification(self, **kwargs: Any) -> Any:
        module = kwargs["module"]
        owner = self.repository.resource_tenant(
            resource_type="POLICY_MODEL", resource_id=module.module_id
        )
        if owner is not None and owner != self.tenant_id:
            raise StorageNotFoundError(f"policy model not found: {module.module_id}")
        result = self.repository.record_verification(**kwargs)
        self._bind("POLICY_MODEL", module.module_id)
        self._bind("VERIFICATION", result.verification_id)
        return result

    def get_verification(self, verification_id: str) -> Any:
        self._assert("VERIFICATION", verification_id)
        return self.repository.get_verification(verification_id)

    def save_verification_bundle(self, bundle: Any, **kwargs: Any) -> Any:
        self._assert("VERIFICATION", bundle.verification_id)
        result = self.repository.save_verification_bundle(bundle, **kwargs)
        self._bind("VERIFICATION_BUNDLE", bundle.bundle_hash)
        return result

    def get_verification_bundle(self, verification_id: str) -> Any:
        self._assert("VERIFICATION", verification_id)
        return self.repository.get_verification_bundle(verification_id)

    def record_refinement(self, **kwargs: Any) -> Any:
        module = kwargs["module"]
        owner = self.repository.resource_tenant(
            resource_type="POLICY_MODEL", resource_id=module.module_id
        )
        if owner is not None and owner != self.tenant_id:
            raise StorageNotFoundError(f"policy model not found: {module.module_id}")
        result = self.repository.record_refinement(**kwargs)
        self._bind("POLICY_MODEL", module.module_id)
        self._bind("REFINEMENT", result.refinement_id)
        return result

    def get_refinement(self, refinement_id: str) -> Any:
        self._assert("REFINEMENT", refinement_id)
        return self.repository.get_refinement(refinement_id)

    def record_translation_run(self, **kwargs: Any) -> str:
        model_id = str(kwargs["model_id"])
        self._assert("POLICY_MODEL", model_id)
        run_id = self.repository.record_translation_run(**kwargs)
        self._bind("TRANSLATION_RUN", run_id)
        return run_id

    def save_symbol_embeddings(self, **kwargs: Any) -> int:
        self._assert("POLICY_MODEL", str(kwargs["model_id"]))
        return self.repository.save_symbol_embeddings(**kwargs)

    def load_symbol_embeddings(self, **kwargs: Any) -> Any:
        self._assert("POLICY_MODEL", str(kwargs["model_id"]))
        return self.repository.load_symbol_embeddings(**kwargs)

    def revoke_token(
        self,
        *,
        token_id: str,
        user_id: str,
        expires_at: int,
        actor: str,
    ) -> None:
        if user_id != actor:
            raise ValueError("a principal may only revoke its own token")
        self.repository.revoke_token(
            token_id=token_id,
            tenant_id=self.tenant_id,
            user_id=user_id,
            expires_at=expires_at,
            actor=actor,
        )
        self._bind("TOKEN", token_id)

    def list_audit_events(
        self, *, aggregate_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        if aggregate_id is not None and aggregate_id != self.tenant_id:
            if not self.repository.tenant_owns_any_resource_id(
                tenant_id=self.tenant_id, resource_id=aggregate_id
            ):
                raise StorageNotFoundError(f"aggregate not found: {aggregate_id}")
        return self.repository.list_audit_events_for_tenant(
            tenant_id=self.tenant_id,
            aggregate_id=aggregate_id,
            limit=limit,
        )

    def verify_audit_chain(self, *, force: bool = False, full: bool = False) -> bool:
        return self.repository.verify_audit_chain(force=force, full=full)

    def audit_chain_head(self) -> str | None:
        return self.repository.audit_chain_head()

    def create_annotation_project(self, project: Any, cases: Any, *, actor: str) -> Any:
        result = self.repository.create_annotation_project(project, cases, actor=actor)
        self._bind("ANNOTATION_PROJECT", result.project_id)
        return result

    def get_annotation_project(self, project_id: str) -> Any:
        self._assert("ANNOTATION_PROJECT", project_id)
        return self.repository.get_annotation_project(project_id)

    def list_annotation_projects(self, *, limit: int = 100) -> Any:
        allowed = self.repository.list_tenant_resource_ids(
            tenant_id=self.tenant_id, resource_type="ANNOTATION_PROJECT"
        )
        return self.repository.list_annotation_projects_for_ids(allowed, limit=limit)

    def list_annotation_project_cases(self, project_id: str) -> Any:
        self._assert("ANNOTATION_PROJECT", project_id)
        return self.repository.list_annotation_project_cases(project_id)

    def get_annotation_project_case(self, project_id: str, case_id: str) -> Any:
        self._assert("ANNOTATION_PROJECT", project_id)
        return self.repository.get_annotation_project_case(project_id, case_id)

    def get_annotation_case_context(self, project_id: str, case_id: str) -> Any:
        self._assert("ANNOTATION_PROJECT", project_id)
        return self.repository.get_annotation_case_context(project_id, case_id)

    def set_annotation_project_status(self, project_id: str, status: Any, *, actor: str) -> Any:
        self._assert("ANNOTATION_PROJECT", project_id)
        return self.repository.set_annotation_project_status(project_id, status, actor=actor)

    def claim_annotation_assignment(self, **kwargs: Any) -> Any:
        project_id = str(kwargs["project_id"])
        self._assert("ANNOTATION_PROJECT", project_id)
        result = self.repository.claim_annotation_assignment(**kwargs)
        if result is not None:
            self._bind("ANNOTATION_ASSIGNMENT", result.assignment_id)
        return result

    def get_annotation_assignment(self, assignment_id: str) -> Any:
        self._assert("ANNOTATION_ASSIGNMENT", assignment_id)
        return self.repository.get_annotation_assignment(assignment_id)

    def list_annotation_assignments(self, project_id: str) -> Any:
        self._assert("ANNOTATION_PROJECT", project_id)
        return self.repository.list_annotation_assignments(project_id)

    def release_annotation_assignment(self, assignment_id: str, **kwargs: Any) -> Any:
        self._assert("ANNOTATION_ASSIGNMENT", assignment_id)
        return self.repository.release_annotation_assignment(assignment_id, **kwargs)

    def submit_case_annotation(self, **kwargs: Any) -> Any:
        self._assert("ANNOTATION_ASSIGNMENT", str(kwargs["assignment_id"]))
        return self.repository.submit_case_annotation(**kwargs)

    def list_case_annotations(self, project_id: str, **kwargs: Any) -> Any:
        self._assert("ANNOTATION_PROJECT", project_id)
        return self.repository.list_case_annotations(project_id, **kwargs)

    def submit_case_adjudication(self, **kwargs: Any) -> Any:
        self._assert("ANNOTATION_PROJECT", str(kwargs["project_id"]))
        return self.repository.submit_case_adjudication(**kwargs)

    def list_case_adjudications(self, project_id: str) -> Any:
        self._assert("ANNOTATION_PROJECT", project_id)
        return self.repository.list_case_adjudications(project_id)

    def get_annotation_project_progress(self, project_id: str) -> Any:
        self._assert("ANNOTATION_PROJECT", project_id)
        return self.repository.get_annotation_project_progress(project_id)

    def get_adjudication_queue(self, project_id: str) -> Any:
        self._assert("ANNOTATION_PROJECT", project_id)
        return self.repository.get_adjudication_queue(project_id)
