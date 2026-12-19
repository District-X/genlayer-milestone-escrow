# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }

# MilestoneEscrow — an LLM-verified milestone escrow primitive for GenLayer.
#
# Problem: paying a stranger (or an agent) for deliverable work needs a judge
# that can read the actual delivery. Traditional escrows need a trusted human
# arbiter; GenLayer's Internet Court judges whole disputes, but there is no
# small reusable primitive that ties *release of funds* to *an LLM verdict on
# the delivered evidence itself*.
#
# This contract is that primitive:
#   1. A payer locks GEN against one or more milestones, each with a plain
#      language description, acceptance criteria, amount, and deadline.
#   2. The worker submits evidence (URL and/or text) per milestone.
#   3. Anyone can trigger verification: the contract fetches the evidence URL,
#      an LLM judges it against the criteria, and validators reach consensus
#      through the equivalence principle. On "met", funds release to the
#      worker automatically; on "not met", the milestone is rejected and the
#      worker may resubmit.
#   4. Safety valves: mutual-cancel (worker consents, payer cancels, payer is
#      refunded the unreleased balance), payer refund after the deadline, and
#      pull-payment (claimable balances) if a push transfer ever fails, so
#      funds can never be stranded by a failed message.
#
# Value is GEN (wei, 1 GEN = 10^18 wei). Amounts use u256 throughout.
# Network target: GenLayer Studio Next (chain 61997) / Studio (61999).
# Author: Malaka (District-X) — first Builder contribution, Dec 2026.

import json
from datetime import datetime

from dataclasses import dataclass
from genlayer import *


@allow_storage
@dataclass
class Milestone:
    description: str
    criteria: str
    amount: u256
    status: str  # pending | submitted | verified | paid | rejected
    evidence_url: str
    evidence_text: str
    verdict_reason: str


@allow_storage
@dataclass
class Escrow:
    id: str
    payer: Address
    worker: Address
    total: u256
    released: u256
    deadline: u256  # unix timestamp; payer may refund after this time
    cancelled: bool
    worker_consents_cancel: bool
    milestone_count: u256


class MilestoneEscrow(gl.Contract):
    escrows: TreeMap[str, Escrow]
    milestones: TreeMap[str, Milestone]
    claimable: TreeMap[str, u256]
    escrow_count: u256

    def __init__(self):
        self.escrow_count = 0

    # -- internal helpers -------------------------------------------------

    def _now(self) -> int:
        # Trusted timestamp from consensus context (same source as the
        # on-chain AgentSpaceDebris escrow example: gl.message_raw['datetime']).
        # The value arrives as an ISO-8601 string on current runtimes and as
        # epoch seconds on others; accept both.
        raw = gl.message_raw["datetime"]
        if isinstance(raw, (int, float)):
            return int(raw)
        return int(datetime.fromisoformat(str(raw)).timestamp())

    def _milestone_key(self, escrow_id: str, index: int) -> str:
        return f"{escrow_id}:{index}"

    def _get_escrow(self, escrow_id: str) -> Escrow:
        if escrow_id not in self.escrows:
            raise gl.vm.UserError("Escrow not found")
        return self.escrows[escrow_id]

    def _get_milestone(self, escrow_id: str, index: int) -> Milestone:
        key = self._milestone_key(escrow_id, index)
        if key not in self.milestones:
            raise gl.vm.UserError("Milestone not found")
        return self.milestones[key]

    def _pay(self, recipient: Address, amount: u256) -> None:
        # Push payment with pull-payment fallback: if the transfer message
        # fails, the amount becomes claimable instead of being lost.
        if amount <= 0:
            return
        try:
            gl.get_contract_at(recipient).emit_transfer(value=u256(int(amount)))
        except Exception:
            key = recipient.as_hex
            self.claimable[key] = self.claimable.get(key, 0) + amount

    def _judge_delivery(
        self, description: str, criteria: str, evidence_url: str, evidence_text: str
    ) -> dict:
        def judge() -> str:
            if evidence_url == "":
                web_data = "(no URL provided)"
            else:
                web_data = gl.nondet.web.render(evidence_url, mode="text")

            task = f"""
Judge whether the delivered work satisfies the acceptance criteria.

Milestone: {description}

Acceptance criteria:
{criteria}

Evidence URL content:
{web_data}

Evidence text submitted by the worker:
{evidence_text}

Respond in JSON:
{{
    "met": bool, // true only if the evidence clearly shows the criteria are met
    "code": str // exactly one of: "met" (criteria clearly met), "not_met" (evidence shows the criteria are not met), "insufficient" (evidence is missing, unreachable, or too thin to judge). Use "met" if and only if met is true.
}}

It is mandatory that you respond only using the JSON format above,
nothing else. Don't include any other words or characters,
your output must be only JSON without any formatting prefix or suffix.
This result should be perfectly parsable by a JSON parser without errors.
        """

            result = gl.nondet.exec_prompt(task, response_format="json")
            return json.dumps(result, sort_keys=True)

        result_json = json.loads(gl.eq_principle.strict_eq(judge))
        return result_json

    # -- escrow lifecycle -------------------------------------------------

    @gl.public.write.payable
    def create_escrow(
        self,
        worker: str,
        description: str,
        criteria: str,
        amount: u256,
        deadline: u256,
    ) -> str:
        # Creates the escrow with its first milestone. The GEN sent with
        # this call must equal the first milestone's amount exactly.
        if gl.message.value != amount:
            raise gl.vm.UserError("Sent value must equal the first milestone amount")
        if amount <= 0:
            raise gl.vm.UserError("Milestone amount must be positive")
        if deadline <= self._now():
            raise gl.vm.UserError("Deadline must be in the future")

        escrow_id = f"escrow_{self.escrow_count}"
        self.escrow_count += 1

        escrow = Escrow(
            id=escrow_id,
            payer=gl.message.sender_address,
            worker=Address(worker),
            total=amount,
            released=0,
            deadline=deadline,
            cancelled=False,
            worker_consents_cancel=False,
            milestone_count=1,
        )
        self.escrows[escrow_id] = escrow

        self.milestones[self._milestone_key(escrow_id, 0)] = Milestone(
            description=description,
            criteria=criteria,
            amount=amount,
            status="pending",
            evidence_url="",
            evidence_text="",
            verdict_reason="",
        )
        return escrow_id

    @gl.public.write.payable
    def add_milestone(
        self, escrow_id: str, description: str, criteria: str, amount: u256
    ) -> None:
        # Payer-only top-up: appends a milestone and locks its amount.
        escrow = self._get_escrow(escrow_id)
        if escrow.cancelled:
            raise gl.vm.UserError("Escrow is cancelled")
        if gl.message.sender_address != escrow.payer:
            raise gl.vm.UserError("Only the payer can add milestones")
        if gl.message.value != amount:
            raise gl.vm.UserError("Sent value must equal the milestone amount")
        if amount <= 0:
            raise gl.vm.UserError("Milestone amount must be positive")

        index = int(escrow.milestone_count)
        self.milestones[self._milestone_key(escrow_id, index)] = Milestone(
            description=description,
            criteria=criteria,
            amount=amount,
            status="pending",
            evidence_url="",
            evidence_text="",
            verdict_reason="",
        )
        escrow.milestone_count += 1
        escrow.total += amount

    @gl.public.write
    def submit_evidence(
        self, escrow_id: str, index: int, evidence_url: str, evidence_text: str
    ) -> None:
        # Worker-only. A rejected milestone may be resubmitted.
        escrow = self._get_escrow(escrow_id)
        if escrow.cancelled:
            raise gl.vm.UserError("Escrow is cancelled")
        if gl.message.sender_address != escrow.worker:
            raise gl.vm.UserError("Only the worker can submit evidence")
        milestone = self._get_milestone(escrow_id, index)
        if milestone.status not in ("pending", "rejected"):
            raise gl.vm.UserError("Milestone cannot accept evidence in its current status")
        if evidence_url == "" and evidence_text == "":
            raise gl.vm.UserError("Provide an evidence URL, evidence text, or both")

        milestone.status = "submitted"
        milestone.evidence_url = evidence_url
        milestone.evidence_text = evidence_text
        milestone.verdict_reason = ""

    @gl.public.write
    def verify_milestone(self, escrow_id: str, index: int) -> None:
        # Anyone may trigger verification. The LLM verdict is reached by
        # validator consensus (equivalence principle). On "met" the funds
        # release to the worker in the same call.
        escrow = self._get_escrow(escrow_id)
        if escrow.cancelled:
            raise gl.vm.UserError("Escrow is cancelled")
        milestone = self._get_milestone(escrow_id, index)
        if milestone.status != "submitted":
            raise gl.vm.UserError("Milestone has no submitted evidence to verify")

        verdict = self._judge_delivery(
            milestone.description,
            milestone.criteria,
            milestone.evidence_url,
            milestone.evidence_text,
        )
        # The consensus payload is deliberately small and enumerable
        # (met + a fixed verdict code) so strict equality can hold across
        # validators; the stored reason is mapped deterministically here.
        met = verdict.get("met")
        code = str(verdict.get("code", ""))
        if not isinstance(met, bool) or code not in (
            "met",
            "not_met",
            "insufficient",
        ):
            raise gl.vm.UserError("Malformed verdict")
        if met is not (code == "met"):
            raise gl.vm.UserError("Inconsistent verdict")
        milestone.verdict_reason = {
            "met": "The evidence satisfies the acceptance criteria.",
            "not_met": "The evidence does not satisfy the acceptance criteria.",
            "insufficient": "The evidence is insufficient to confirm the criteria.",
        }[code]

        if met:
            milestone.status = "verified"
            self._pay(escrow.worker, milestone.amount)
            milestone.status = "paid"
            escrow.released += milestone.amount
        else:
            milestone.status = "rejected"

    @gl.public.write
    def consent_cancel(self, escrow_id: str) -> None:
        # Worker-only: signals agreement to cancel and refund the payer.
        escrow = self._get_escrow(escrow_id)
        if escrow.cancelled:
            raise gl.vm.UserError("Escrow is cancelled")
        if gl.message.sender_address != escrow.worker:
            raise gl.vm.UserError("Only the worker can consent to cancel")
        escrow.worker_consents_cancel = True

    @gl.public.write
    def cancel_escrow(self, escrow_id: str) -> None:
        # Payer-only, requires the worker's consent. Refunds the unreleased
        # balance to the payer; already-paid milestones stay paid.
        escrow = self._get_escrow(escrow_id)
        if escrow.cancelled:
            raise gl.vm.UserError("Escrow is cancelled")
        if gl.message.sender_address != escrow.payer:
            raise gl.vm.UserError("Only the payer can cancel the escrow")
        if not escrow.worker_consents_cancel:
            raise gl.vm.UserError("Worker has not consented to cancel")

        remaining = escrow.total - escrow.released
        escrow.cancelled = True
        self._pay(escrow.payer, remaining)

    @gl.public.write
    def refund_after_deadline(self, escrow_id: str) -> None:
        # Payer-only. Once the deadline has passed, the payer may reclaim
        # the unreleased balance even without worker consent — the worker
        # had until the deadline to get milestones verified.
        escrow = self._get_escrow(escrow_id)
        if escrow.cancelled:
            raise gl.vm.UserError("Escrow is cancelled")
        if gl.message.sender_address != escrow.payer:
            raise gl.vm.UserError("Only the payer can refund after the deadline")
        if self._now() <= int(escrow.deadline):
            raise gl.vm.UserError("Deadline has not passed yet")

        remaining = escrow.total - escrow.released
        escrow.cancelled = True
        self._pay(escrow.payer, remaining)

    @gl.public.write
    def claim(self) -> None:
        # Pull-payment: withdraw GEN that fell back to claimable when a push
        # transfer failed.
        sender = gl.message.sender_address
        key = sender.as_hex
        amount = self.claimable.get(key, 0)
        if amount <= 0:
            raise gl.vm.UserError("Nothing to claim")
        self.claimable[key] = 0
        gl.get_contract_at(sender).emit_transfer(value=u256(int(amount)))

    # -- views ------------------------------------------------------------

    @gl.public.view
    def get_escrow(self, escrow_id: str) -> dict:
        escrow = self._get_escrow(escrow_id)
        return {
            "id": escrow.id,
            "payer": escrow.payer.as_hex,
            "worker": escrow.worker.as_hex,
            "total": int(escrow.total),
            "released": int(escrow.released),
            "deadline": int(escrow.deadline),
            "cancelled": escrow.cancelled,
            "worker_consents_cancel": escrow.worker_consents_cancel,
            "milestone_count": int(escrow.milestone_count),
        }

    @gl.public.view
    def get_milestone(self, escrow_id: str, index: int) -> dict:
        milestone = self._get_milestone(escrow_id, index)
        return {
            "description": milestone.description,
            "criteria": milestone.criteria,
            "amount": int(milestone.amount),
            "status": milestone.status,
            "evidence_url": milestone.evidence_url,
            "evidence_text": milestone.evidence_text,
            "verdict_reason": milestone.verdict_reason,
        }

    @gl.public.view
    def get_claimable(self, account: str) -> int:
        return int(self.claimable.get(Address(account).as_hex, 0))

    @gl.public.view
    def get_escrow_count(self) -> int:
        return int(self.escrow_count)

    @gl.public.view
    def get_contract_balance(self) -> int:
        return int(self.balance)
