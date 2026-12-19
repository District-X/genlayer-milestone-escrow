"""Direct-mode tests for MilestoneEscrow.

Run: pytest tests/direct/ -v   (requires genlayer-test + requirements)
Covers: creation + funding, evidence flow, LLM verdicts (mocked),
access control, cancel/refund guards. NOT covered here (Studio
integration tests instead): real GEN movement to EOAs on Studio/Studio
Next, multi-validator consensus on verdicts, and the successful
refund_after_deadline path (needs time travel past the deadline).
Also not asserted here: the contract's GEN balance view — the direct
VM (gltest 0.29) does not credit message value to the contract balance
(its vm source only moves balances via explicit set_balance /
emit_transfer), while on-chain the host credits payable value before
execution. Balance behaviour is exercised by the Studio integration
test instead.
"""

import json

from tests.direct.conftest import to_hex

ONE_GEN = 10**18
HALF_GEN = 5 * 10**17
DEADLINE_FAR_FUTURE = 4102444800  # 2100-01-01, safely after any test clock


def _create(direct_vm, contract, payer, worker_hex, amount=ONE_GEN):
    direct_vm.sender = payer
    direct_vm.value = amount
    return contract.create_escrow(
        worker_hex,
        "Build a landing page",
        "Page is live, responsive, and contains the headline 'Hello, GenLayer!'",
        amount,
        DEADLINE_FAR_FUTURE,
    )


def _setup_verdict_mocks(direct_vm, met, code):
    direct_vm.mock_web(
        r".*example\.com/delivery.*",
        {"status": 200, "body": "Deployed page. Headline: Hello, GenLayer! Mobile responsive."},
    )
    direct_vm.mock_llm(
        r".*Judge whether the delivered work.*",
        json.dumps({"met": met, "code": code}),
    )


def test_create_escrow_locks_funds(direct_vm, direct_deploy, direct_alice, direct_bob):
    contract = direct_deploy("contracts/milestone_escrow.py")
    bob = to_hex(direct_bob)

    escrow_id = _create(direct_vm, contract, direct_alice, bob)

    assert escrow_id == "escrow_0"
    escrow = contract.get_escrow(escrow_id)
    assert escrow["payer"] == to_hex(direct_alice)
    assert escrow["worker"] == bob
    assert escrow["total"] == ONE_GEN
    assert escrow["released"] == 0
    assert escrow["cancelled"] is False
    assert escrow["milestone_count"] == 1
    assert contract.get_escrow_count() == 1

    milestone = contract.get_milestone(escrow_id, 0)
    assert milestone["status"] == "pending"
    assert milestone["amount"] == ONE_GEN


def test_create_requires_exact_value(direct_vm, direct_deploy, direct_alice, direct_bob):
    contract = direct_deploy("contracts/milestone_escrow.py")
    direct_vm.sender = direct_alice
    direct_vm.value = HALF_GEN
    with direct_vm.expect_revert("Sent value must equal the first milestone amount"):
        contract.create_escrow(
            to_hex(direct_bob),
            "Build a landing page",
            "Page is live",
            ONE_GEN,
            DEADLINE_FAR_FUTURE,
        )


def test_add_milestone_only_payer(direct_vm, direct_deploy, direct_alice, direct_bob):
    contract = direct_deploy("contracts/milestone_escrow.py")
    escrow_id = _create(direct_vm, contract, direct_alice, to_hex(direct_bob))

    direct_vm.sender = direct_bob
    direct_vm.value = HALF_GEN
    with direct_vm.expect_revert("Only the payer can add milestones"):
        contract.add_milestone(escrow_id, "Write docs", "README covers setup", HALF_GEN)

    direct_vm.sender = direct_alice
    direct_vm.value = HALF_GEN
    contract.add_milestone(escrow_id, "Write docs", "README covers setup", HALF_GEN)

    escrow = contract.get_escrow(escrow_id)
    assert escrow["total"] == ONE_GEN + HALF_GEN
    assert escrow["milestone_count"] == 2


def test_evidence_and_verify_met_pays_worker(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = direct_deploy("contracts/milestone_escrow.py")
    escrow_id = _create(direct_vm, contract, direct_alice, to_hex(direct_bob))

    direct_vm.sender = direct_bob
    contract.submit_evidence(
        escrow_id, 0, "https://example.com/delivery", "Deployed at example.com."
    )
    assert contract.get_milestone(escrow_id, 0)["status"] == "submitted"

    _setup_verdict_mocks(direct_vm, True, "met")
    contract.verify_milestone(escrow_id, 0)

    milestone = contract.get_milestone(escrow_id, 0)
    assert milestone["status"] == "paid"
    assert milestone["verdict_reason"] == "The evidence satisfies the acceptance criteria."
    assert contract.get_escrow(escrow_id)["released"] == ONE_GEN


def test_verify_not_met_rejects_and_allows_resubmit(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = direct_deploy("contracts/milestone_escrow.py")
    escrow_id = _create(direct_vm, contract, direct_alice, to_hex(direct_bob))

    direct_vm.sender = direct_bob
    contract.submit_evidence(escrow_id, 0, "https://example.com/delivery", "WIP link.")
    _setup_verdict_mocks(direct_vm, False, "not_met")
    contract.verify_milestone(escrow_id, 0)

    milestone = contract.get_milestone(escrow_id, 0)
    assert milestone["status"] == "rejected"
    assert contract.get_escrow(escrow_id)["released"] == 0

    # Worker may resubmit after a rejection.
    direct_vm.sender = direct_bob
    contract.submit_evidence(escrow_id, 0, "https://example.com/delivery", "Fixed link.")
    assert contract.get_milestone(escrow_id, 0)["status"] == "submitted"


def test_only_worker_submits_evidence(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = direct_deploy("contracts/milestone_escrow.py")
    escrow_id = _create(direct_vm, contract, direct_alice, to_hex(direct_bob))

    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("Only the worker can submit evidence"):
        contract.submit_evidence(escrow_id, 0, "https://example.com/delivery", "x")


def test_verify_requires_submitted_evidence(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = direct_deploy("contracts/milestone_escrow.py")
    escrow_id = _create(direct_vm, contract, direct_alice, to_hex(direct_bob))
    with direct_vm.expect_revert("Milestone has no submitted evidence to verify"):
        contract.verify_milestone(escrow_id, 0)


def test_mutual_cancel_refunds_payer(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = direct_deploy("contracts/milestone_escrow.py")
    escrow_id = _create(direct_vm, contract, direct_alice, to_hex(direct_bob))

    # Payer cannot cancel before the worker consents.
    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("Worker has not consented to cancel"):
        contract.cancel_escrow(escrow_id)

    direct_vm.sender = direct_bob
    contract.consent_cancel(escrow_id)

    direct_vm.sender = direct_alice
    contract.cancel_escrow(escrow_id)
    assert contract.get_escrow(escrow_id)["cancelled"] is True


def test_refund_before_deadline_reverts(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = direct_deploy("contracts/milestone_escrow.py")
    escrow_id = _create(direct_vm, contract, direct_alice, to_hex(direct_bob))

    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("Deadline has not passed yet"):
        contract.refund_after_deadline(escrow_id)


def test_claim_with_nothing_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/milestone_escrow.py")
    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("Nothing to claim"):
        contract.claim()


def test_inconsistent_verdict_reverts(direct_vm, direct_deploy, direct_alice, direct_bob):
    # Steward feedback 16 Dec 2026: {"met": true, "code": "not_met"} must
    # be rejected before settlement, never paid.
    contract = direct_deploy("contracts/milestone_escrow.py")
    escrow_id = _create(direct_vm, contract, direct_alice, to_hex(direct_bob))
    direct_vm.sender = direct_bob
    contract.submit_evidence(escrow_id, 0, "https://example.com/delivery", "Done.")
    _setup_verdict_mocks(direct_vm, True, "not_met")
    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("Inconsistent verdict"):
        contract.verify_milestone(escrow_id, 0)
    milestone = contract.get_milestone(escrow_id, 0)
    assert milestone["status"] != "paid"


def test_malformed_verdict_reverts(direct_vm, direct_deploy, direct_alice, direct_bob):
    contract = direct_deploy("contracts/milestone_escrow.py")
    escrow_id = _create(direct_vm, contract, direct_alice, to_hex(direct_bob))
    direct_vm.sender = direct_bob
    contract.submit_evidence(escrow_id, 0, "https://example.com/delivery", "Done.")
    _setup_verdict_mocks(direct_vm, True, "unknown_code")
    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("Malformed verdict"):
        contract.verify_milestone(escrow_id, 0)
