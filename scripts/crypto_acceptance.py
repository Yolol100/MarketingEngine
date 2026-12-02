"""Strict synthetic signature acceptance; no installs, credentials or provider calls."""
import importlib.metadata
import platform
import struct
import sys
import sysconfig
import unittest
from pathlib import Path

PINNED = {'cryptography': '50.0.2', 'cffi': '2.1.1', 'pycparser': '3.12'}
REQUIRED = {
    'test_ga4_signer_probe.ProbeTests.test_nonce_and_domain',
    'test_ga4_signer_probe.ProbeTests.test_challenge_cli',
    'test_ga4_signer_probe.ProbeTests.test_signature_and_rejections',
    'test_windows_hello_probe.HelloChallengeTests.test_canonical_domain_and_fresh_nonce',
    'test_windows_hello_probe.HelloChallengeTests.test_invalid_challenge_fields',
    'test_windows_hello_probe.HelloSignatureTests.test_exact_signature_is_not_release',
    'test_windows_hello_probe.HelloSignatureTests.test_challenge_drift_and_time_rejection',
    'test_windows_hello_probe.HelloSignatureTests.test_wrong_key_pin_and_signature',
    'test_windows_hello_probe.HelloSignatureTests.test_other_algorithms_and_signature_encodings_rejected',
    'test_windows_hello_probe.HelloSignatureTests.test_missing_crypto_fails_closed',
    'test_ga4_signer_probe.ProbeTests.test_unsafe_input_is_rejected_without_read',
    'test_ga4_owner_pilot.OwnerPilotTests.test_registry_scope_status_separate_or_exact',
    'test_ga4_owner_pilot.OwnerPilotTests.test_registry_scope_status_rejects_conflicts',
    'test_ga4_owner_pilot.OwnerPilotTests.test_private_document_uses_checked_reader',
    'test_approval_bridge.ApprovalSignatureTests.test_real_signature_redacted_review',
    'test_approval_bridge.ApprovalSignatureTests.test_signature_before_atomic_reservation_no_transport',
    'test_approval_bridge.ApprovalSignatureTests.test_tamper_and_context_binding',
    'test_approval_bridge.ApprovalSignatureTests.test_time_expiry_and_ttl',
    'test_approval_bridge.ApprovalContextTests.test_missing_crypto_fails_closed',
    'test_approval_bridge.ApprovalContextTests.test_payload_binds_exact_request_and_utf8_digest',
    'test_approval_bridge.ApprovalContextTests.test_baseline_scope_budgets_and_types',
    'test_ads_search_approval.SearchApprovalContextTests.test_exact_payload_for_three_supported_actions',
    'test_ads_search_approval.SearchApprovalContextTests.test_unsupported_actions_and_contract_budget_limit_block',
    'test_ads_search_approval.SearchApprovalContextTests.test_missing_crypto_fails_closed',
    'test_ads_search_approval.SearchApprovalSignatureTests.test_signature_all_supported_actions',
    'test_ads_search_approval.SearchApprovalSignatureTests.test_tamper_cross_action_and_expiry',
    'test_ads_search_approval.SearchApprovalSignatureTests.test_legacy_payload_not_interchangeable',
    'test_ads_search_approval.SearchApprovalSignatureTests.test_signature_before_reservation_and_cross_action_replay',
    'test_ads_campaign_approval.SharedCampaignContextTests.test_all_types_bound_and_search_unchanged',
    'test_ads_campaign_approval.SharedCampaignContextTests.test_unknown_types_extra_inputs_and_budget_ceiling_block',
    'test_ads_campaign_approval.SharedCampaignContextTests.test_create_only_and_paused_defense',
    'test_ads_campaign_approval.SharedCampaignContextTests.test_missing_crypto_fails_closed',
    'test_ads_campaign_approval.SharedCampaignSignatureTests.test_all_supported_campaign_signatures_and_ios',
    'test_ads_campaign_approval.SharedCampaignSignatureTests.test_tampering_and_cross_type_signatures_block',
    'test_ads_campaign_approval.SharedCampaignSignatureTests.test_one_replay_ledger_across_builders_no_network',
    'test_ads_campaign_lifecycle.CampaignLifecycleTests.test_four_actions_for_seven_variants',
    'test_ads_campaign_lifecycle.CampaignLifecycleTests.test_scope_and_dependency_checks',
    'test_ads_campaign_lifecycle.CampaignLifecycleTests.test_readiness_and_removal_impact_required',
    'test_ads_campaign_lifecycle.CampaignLifecycleTests.test_no_transport_and_redaction',
    'test_ads_campaign_lifecycle.CampaignLifecycleTests.test_missing_crypto_fails_closed',
    'test_ads_campaign_lifecycle.LifecycleSignatureTests.test_pause_resume_signatures_for_every_variant',
    'test_ads_campaign_lifecycle.LifecycleSignatureTests.test_exact_declarations_and_cross_action_replay',
    'test_ga4_release_guard.ReleaseSignatureTests.test_signed_client_project_scope_and_expiry',
    'test_ga4_release_guard.ReleaseSignatureTests.test_wrong_reviewer_key',
    'test_ga4_release_guard.ReleaseSignatureTests.test_cryptographic_google_identity_and_negative_claims',
    'test_ga4_owner_execution.OwnerExecutionCryptoTests.test_signed_identity_exact_report_and_replay',
    'test_ga4_owner_acceptance.AcceptanceTests.test_unprovisioned_key_blocks_before_read',
    'test_ga4_owner_acceptance.AcceptanceTests.test_signature_and_pinned_key',
    'test_ga4_owner_acceptance.AcceptanceTests.test_public_key_export_accepts_only_p256_public_pem',
    'test_ga4_owner_acceptance.AcceptanceTests.test_observation_must_match_and_be_fresh',
    'test_ga4_owner_acceptance.AcceptanceTests.test_expired_acceptance_blocks',
    'test_ga4_owner_acceptance.AcceptanceTests.test_six_exact_evidence_documents',
    'test_ga4_owner_execution.OwnerExecutionCryptoTests.test_wrong_scope_signature_nonce_or_subject_never_reports',
    'test_ga4_owner_pilot.OwnerPilotTests.test_main_inspection_requires_exact_main_ref_integration_source_and_ci',
    'test_ga4_owner_pilot.OwnerPilotTests.test_main_inspection_rejects_ref_pr_ancestry_and_native_step_drift',
    'test_ga4_owner_pilot.OwnerPilotTests.test_main_workflow_blob_pin_is_separate_from_pilot_workflow',
}
ROOT = Path(__file__).resolve().parents[1]


def check_target():
    if (sys.implementation.name != 'cpython' or sys.version_info[:2] not in ((3, 11), (3, 14))
            or sys.platform not in ('win32', 'linux') or platform.machine().lower() not in ('amd64', 'x86_64')
            or struct.calcsize('P') != 8 or sysconfig.get_config_var('Py_GIL_DISABLED')
            or sys.prefix == sys.base_prefix):
        raise RuntimeError('CRYPTO_TARGET_UNSUPPORTED_OR_NOT_VENV')
    if sys.platform == 'linux':
        name, version = platform.libc_ver()
        try:
            supported = name == 'glibc' and tuple(map(int, version.split('.')[:2])) >= (2, 34)
        except ValueError:
            supported = False
        if not supported:
            raise RuntimeError('CRYPTO_LIBC_UNSUPPORTED')


def check_versions():
    for name, expected in PINNED.items():
        try:
            actual = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            raise RuntimeError('CRYPTO_DEPENDENCY_MISSING: ' + name) from None
        if actual != expected:
            raise RuntimeError('CRYPTO_DEPENDENCY_VERSION_MISMATCH: ' + name)


def test_ids(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from test_ids(item)
        else:
            yield item.id()


def run_suite(suite, runner=None):
    ids = list(test_ids(suite))
    if len(ids) != len(set(ids)) or not REQUIRED.issubset(ids):
        raise RuntimeError('CRYPTO_REQUIRED_TESTS_MISSING_OR_DUPLICATE')
    result = (runner or unittest.TextTestRunner(verbosity=2)).run(suite)
    if (not result.wasSuccessful() or result.skipped or result.expectedFailures
            or result.testsRun != len(ids)):
        raise RuntimeError('CRYPTO_TESTS_FAILED_SKIPPED_OR_INCOMPLETE')
    return result.testsRun


def main():
    try:
        check_target()
        check_versions()
        suite = unittest.TestSuite([
            unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_approval_bridge.py'),
            unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_ads_search_approval.py'),
            unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_ads_campaign_approval.py'),
            unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_ads_campaign_lifecycle.py'),
            unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_ga4_release_guard.py'),
            unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_ga4_owner_execution.py'),
            unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_ga4_owner_acceptance.py'),
            unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_ga4_owner_pilot.py'),
            unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_ga4_signer_probe.py'),
            unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_windows_hello_probe.py'),
        ])
        count = run_suite(suite)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f'CRYPTO_SYNTHETIC_ACCEPTANCE_PASS tests={count} skipped=0 production=BLOCKED')
    return 0


if __name__ == '__main__':
    sys.exit(main())