# MilestoneEscrow — LLM-verified milestone escrow (GenLayer Intelligent Contract)

A reusable primitive for paying for deliverable work without a human arbiter.
The payer locks GEN against milestones; the worker submits evidence; an LLM
verdict — reached by validator consensus through the equivalence principle —
decides whether the acceptance criteria are met, and the contract releases the
funds automatically when they are.

## Why this is not another example contract

- It moves real value: payable creation/top-up, `emit_transfer` release, and a
  **pull-payment fallback** (`claimable` balances) so funds are never stranded
  by a failed transfer message.
- The judge is the delivery itself: the contract fetches the evidence URL and
  asks the LLM to rule against plain-language criteria — not a vote, not a
  hardcoded source.
- Safety valves are part of the design, not an afterthought: mutual-cancel
  (worker consents, payer cancels, unreleased balance refunded), payer refund
  after the deadline, and resubmission after a rejected verdict.

## How it works

| Step | Method | Who |
| --- | --- | --- |
| Create escrow + first milestone (locks GEN) | `create_escrow(worker, description, criteria, amount, deadline)` — payable | payer |
| Add a milestone (locks GEN) | `add_milestone(escrow_id, description, criteria, amount)` — payable | payer |
| Submit evidence (URL and/or text) | `submit_evidence(escrow_id, index, evidence_url, evidence_text)` | worker |
| Verify (LLM verdict, auto-release on pass) | `verify_milestone(escrow_id, index)` | anyone |
| Consent to cancel | `consent_cancel(escrow_id)` | worker |
| Cancel + refund unreleased balance | `cancel_escrow(escrow_id)` | payer, needs worker consent |
| Refund after deadline | `refund_after_deadline(escrow_id)` | payer, after `deadline` |
| Withdraw fallback balance | `claim()` | anyone with claimable GEN |

Views: `get_escrow`, `get_milestone`, `get_claimable`, `get_escrow_count`,
`get_contract_balance`. Amounts are GEN in wei (`u256`); deadlines are unix
timestamps.

## Validation status (honest)

- [x] Python syntax checked (`py_compile`), 8 Dec 2026.
- [ ] `genvm-lint check contracts/milestone_escrow.py` — run before deploy.
- [ ] Direct tests: `pytest tests/direct/ -v` — needs `genlayer-test`
  installed; **not yet run** (not installed in this VM).
- [ ] Studio integration test + deploy on Studio Next (chain 61997),
  then a real end-to-end escrow with test GEN.
- [ ] Deploy address recorded here and in the contribution ledger.

Pre-deploy checklist — four runtime assumptions taken from verified
on-chain/docs examples, to confirm in the Studio run, not assumed:

1. `gl.message_raw["datetime"]` returns the consensus unix timestamp
   (same source as the on-chain AgentSpaceDebris escrow).
2. `gl.get_contract_at(addr).emit_transfer(value=u256(...))` sends GEN to an
   EOA (docs: Value Transfers).
3. `TreeMap[str, u256].get(key, 0)` default reads behave as in the
   football-bets example (`TreeMap[Address, u256].get(addr, 0)`).
4. `direct_vm.value` funds payable calls in direct mode (genlayer-test docs).

## Deploy

Via GenLayer Studio / Portal (Studio Next): deploy
`contracts/milestone_escrow.py`, constructor takes no arguments. Deployment is
signed by the user's wallet — never by an agent key.

## License

MIT. Author: Malaka (District-X), December 2026. Built as the first artifact
for the GenLayer Builder 2-contributions/week target — artifact first,
publication as evidence only after it exists (anti-idea-execution rule).

## Deployment — GenLayer Studio (studionet, chain 61999)

- Contract: `0x4f7b8380f96d98DA6Af4442DA0D49df6B54d298a`
- Deploy tx: `0x0d184d1c297b128c7b6d41b288751ca526faaebd0409d7a9ed1c28c5457b2757`
- Deployer: `0xE652dB539508F19AE0D2A62aFE66476bA1394cD0` (author's own wallet,
  signed in Rabby via `genlayer deploy --wallet browser`)
- Date: 8 Dec 2026 — consensus status ACCEPTED
- Verified onchain at deploy: `get_escrow_count() == 0`,
  `get_contract_balance() == 0`
