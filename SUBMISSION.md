# Submission package — Contribution 1 of 2, week of 8 Dec 2026 (Mon–Sun UTC)

Status: PREPARED — artifact built, NOT yet deployed, NOT yet published,
NOT yet submitted. Deploy + publish + submit each need the user's go-ahead
(deploy also needs his wallet signature in Rabby).

## Form fields (Portal: submit-contribution)

- Category: Intelligent Contracts (0–500 PTS)
- Title: MilestoneEscrow — LLM-verified milestone escrow primitive
- Contribution date: (date of deploy, to fill in)
- Notes (≤1,000 chars — draft below, 589 chars):

MilestoneEscrow: a reusable GenLayer primitive that locks GEN against
milestones and releases payment only when an LLM verdict — reached by
validator consensus — confirms the delivered evidence meets plain-language
acceptance criteria. Includes pull-payment fallback so funds are never
stranded, mutual-cancel, and deadline refunds. Built to give freelance and
agent task markets a trustless judge without a human arbiter. Contract +
direct tests in repo; deploy + integration test on Studio Next before
production use.

- Evidence items:
  1. GitHub repo — District-X/genlayer-milestone-escrow (TO PUBLISH)
  2. Studio/Explorer contract — deployed address (TO FILL AFTER DEPLOY)

## Steps remaining (in order)

1. Run `genvm-lint` + `pytest tests/direct/` (needs genlayer-test installed).
2. Deploy `contracts/milestone_escrow.py` on Studio Next via Portal — user
   signs in Rabby. Record contract address + tx hash.
3. Publish repo to GitHub as District-X/genlayer-milestone-escrow (public).
4. Submit the form above with the two evidence URLs.
5. Record outcome in `~/workspace/goals/genlayer-portal-daily-work-open-tasks-leaderboard/hidden_files/builder-contributions-ledger.md`.

## Anti-idea-execution compliance

Artifact first: contract + tests + README exist locally with a timestamped
git commit before anything is published. No raw idea has been posted
anywhere; the submission evidence points at the built artifact only.
