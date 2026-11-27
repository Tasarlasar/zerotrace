# M5 investigation check engine and M6 customer resolution

M5 adds a deterministic check library and plan builder, separate hypothesis and verified-cause records, CAPA, closure learning and a risk score with an uncertainty term kept apart. M6 adds a policy-driven remedy engine, fact-locked drafts with an `.eml`-only send path, SLA clocks and a safety escalation. Review is based on the commit, `docs/VERIFICATION_G3.md` and one spot-check (send path in `resolution/drafts.py` and the network-client scan).

Watch for: the check-library and risk weights were tuned by looking at the two seed scenarios, so AT-S2-03 is a consistency check, not an independent result (confirmed, disclosed). The Ollama client has never produced text from a real model (confirmed, disclosed).

**Verdict**: APPROVED

## High-level view

Hard gates are enforced in code and the database, not only in the UI layer. Verification of a cause is limited to a QM, requires non-complaint high-weight evidence with no unresolved contradiction, and is backed by a database CHECK. Remedies, containment and drafts remain proposed until a permitted role approves. Sending requires an approved draft and an approved remedy, and writes only an `.eml` file.

Safety complaints open an urgent QM task and a critical alert, create a Tier S remedy, and block drafts and approvals until a QM acknowledges.

The LLM is optional. Drafts come from templates with fact-lock validation, and an unreachable model falls back to the template. FR coverage for M5/M6 is mapped in `docs/FR_COVERAGE.md` and exercised by 14 new acceptance tests (25 pass) plus 117 new unit tests, with 94% coverage on the three G3 packages.

<details>
<summary>Issues (3)</summary>

1. **Seed-tuned weights (confirmed)**: check relevance and `XCT-01` priors were adjusted against the two scenarios. Validate on held-out or real ABT-CPD data before trusting rankings.
2. **LLM never run against a real model (confirmed)**: only the unreachable-port fallback and a stub were tested. Run once against a local Ollama before demo.
3. **Tier 2/3 approval roles untestable (confirmed, deviation 18)**: customer service lead roles do not exist, so those paths are covered only by the 403 and stays-proposed tests.

</details>

<details>
<summary>Details</summary>

## Approval gates on send and verification

`send_approved` is the single send path. It refuses without a person-approved draft, refuses while a safety review is open, and for remedy offers refuses until the remedy itself is approved. The only network client in `src` is the localhost LLM call in `llm_gateway.py`. Retries are bounded (3 tries), then the draft is marked `send_failed` with an alert and the draft is kept (confirmed by reading `drafts.py` and the source scan).

## Residual risk in tuned ranking

The author disclosed that the match with AT-S2-03 followed weight changes made while looking at the scenarios. A model label now counts toward an incident category only at confidence 0.55 or more, which is a sensible guard. The sweep rule for novel incidents was changed so scenario 2 at full volume keeps the torque check on top. The remaining exposure is overfitting to two synthetic cases (likely).

## LLM fallback

Fact-lock rejects six kinds of bad output and falls back to the template. The real-model path is unverified (confirmed gap), but failure is fail-safe: no text yields the template draft, which still needs approval.

</details>

<details>
<summary>File map</summary>

Commit 1d53c09: `investigation/` (check library, plan, hypotheses, CAPA), `risk/scoring.py`, `resolution/` (policy, remedies, drafts, llm_gateway, SLA, safety), tests under `tests/acceptance/test_at_g3.py` and unit tests, `docs/VERIFICATION_G3.md`, `docs/DEVIATIONS.md`, `docs/FR_COVERAGE.md`. Full diff: `git show 1d53c09`.

</details>
