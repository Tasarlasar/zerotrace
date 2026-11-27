# ZeroTrace: Technical Requirements Document (TRD)

**Product:** ZeroTrace, an incident-first quality intelligence and customer resolution platform for ABT-CPD
**Source:** `ZeroTrace_Solution_Proposal.md` and the Zero Customer Complaint problem statement
**Status:** Draft v1.0 for design review
**Audience:** Product owner, engineering team, ABT-CPD quality and customer-service leads

---

## 0. How to read this document

| Part | Sections |
|---|---|
| Product framing | 1 Overview, 2 Pillars and priorities |
| What to build | 3 Functional requirements, 4 Non-functional requirements, 5 Data requirements |
| How to build it | 6 Architecture, 7 Key design decisions (18 scored decisions), 8 Investigation engine, 9 Customer resolution, 10 Risk scoring |
| How to prove it | 11 ML evaluation, 12 KPIs, 13 Security and AI safety, 14 Synthetic data and demo |
| How to deliver it | 15 Roadmap, 16 Risks, assumptions, traceability, 17 Glossary |

Assumptions are stated where they are made and collected in section 16.2. No application code is included.

---

## 1. Product overview

### 1.1 What ZeroTrace is

ZeroTrace takes every incoming customer complaint and asks one question first: **is this part of something bigger?** It correlates the complaint with other complaints, finds the batches, serials, deliveries and customers that may be affected, drives a structured series of checks to find out why the issue occurred, and gets an interim remedy to affected customers while the investigation runs. Historical analytics and prediction over the 19-year archive remain in the product as a supporting pillar.

### 1.2 Product framing and the reframing that shapes this TRD

ZeroTrace is specified as a product (multi-user, audited, upgradeable, deployable at a customer site), with a clearly scoped prototype/MVP tier (section 15) so a hackathon demo is the first release, not a throwaway.

The product owner's reframing drives every priority in this document:

> Complaints are usually the visible end of a **production-line issue**. A line problem is normally fixed on the spot and rarely recurs on that same line. A model trained on 19 years of history is therefore good at describing old problems and weak at the thing that matters most: the **new** issue. New issues will always break a history-trained predictor. What the business needs is (a) to see that several incoming complaints overlap, (b) to know exactly which batches, serials, deliveries and customers are affected, (c) to run a structured series of checks to find out why it happened, and (d) to look after the customer in the meantime, in the way best-in-class companies such as Valve (Steam) do: proactive, low-friction, generous by default, transparent, trust-first. History still has value as a periodic checklist of known failure modes to check on lines so that known issues do not repeat.

Consequences, stated plainly:

1. **Incident detection, traceability, guided investigation and customer recovery are the centre of gravity** (Pillars A to D).
2. **Historical analytics and prediction are a secondary pillar (Pillar E).** The proposal's 19-year predictive modelling is lower priority than incident detection. Reasons, in order: (i) a fixed line problem rarely recurs on the same line, so the base rate of "same defect again" is low and the labelled positives for a per-batch predictor are sparse; (ii) novel failures have no training examples by definition; (iii) a prediction without a batch, a customer and a next action does not reduce harm; (iv) the archive's data quality (missing batch numbers, free-text labels) is unknown and likely to cap model quality; (v) the same history is cheap to reuse for Pareto reports, recurrence reports, a checklist generator and a risk-score input, which capture most of its value without a predictive model on the critical path.
3. The history is still required for: the problem statement's nine items, the check library, similarity search that finds prior incidents with different wording, and baselines for anomaly detection.

### 1.3 Goals

| ID | Goal | Measure (see section 12) |
|---|---|---|
| G1 | Detect connected complaints as one incident quickly | Median time-to-detect (MTTD) after the 2nd related complaint |
| G2 | Scope an incident precisely: batches, serials, deliveries, customers | Traceability coverage; scope precision/recall on labelled scenarios |
| G3 | Guide investigators through an ordered, evidence-based set of checks | Root-cause verification rate; time to first check completed |
| G4 | Get an approved interim remedy to affected customers fast | Time to acknowledge; time to remedy offer |
| G5 | Turn history into Pareto, chronic-problem and checklist outputs | Report availability; checklist adoption |
| G6 | Keep humans in control of safety and money decisions | Zero autonomous actions of a restricted type (audit-verified) |
| G7 | Support a prototype demo in the hackathon window and a path to pilot | Demo scenarios pass (section 14) |

### 1.4 Non-goals

- Not a replacement for ABT-CPD's ERP, MES, LIMS or CRM. ZeroTrace reads from them (or from exports) and owns only incident, investigation, resolution and analytics data.
- Does not autonomously release quarantined stock, change production settings, declare a product safe, or commit money or external communications.
- Does not establish causation statistically. It ranks hypotheses and tracks evidence. A person verifies causes.
- Does not guarantee prediction of unseen failure modes. It is built to detect and investigate them after the first signals.
- No real-time process control or machine integration in MVP or pilot.
- No consumer-facing portal in MVP. Customer contact is drafted by the system and sent by people (or by an existing channel).
- No regulatory certification (for example food-safety or pharma validation) is claimed. Compliance support is described in section 13.

### 1.5 Personas

| Persona | Goal | Main screens | Key permissions |
|---|---|---|---|
| **Quality manager (QM)** | Decide containment, approve root cause and CAPA, approve high-tier remedies, own risk weights | Incident command centre, approvals queue, KPI | Approve containment, root cause, CAPA, remedies above tier 1, change risk weights |
| **QA investigator (QI)** | Find out why it happened | Investigation workspace, check plan, evidence | Edit check plans, add evidence and hypotheses, mark evidence verified, propose root cause |
| **Production supervisor (PS)** | Answer line-level checks, apply fixes, run periodic checklists | Assigned tasks, recurring-risk checklist | Complete assigned checks, attach results, view line-scoped incidents |
| **Customer service agent (CSA)** | Acknowledge and look after customers | Customer resolution view, complaint intake, draft messages | Create complaints, approve tier-1 remedies, send approved messages |
| **Management / executive (EXEC)** | Know status and trend | Quality overview, KPI | Read-only dashboards, no customer PII beyond aggregate |
| **Data admin (DA)** | Keep data flowing and clean | Ingestion console, mapping, data-quality, taxonomy, users | Configure imports and mappings, manage taxonomy, manage users and roles, no approval rights |

### 1.6 Deviations from the proposal

| # | Proposal | This TRD | Why |
|---|---|---|---|
| 1 | Seven LLM agents orchestrated by LangGraph | Deterministic **investigation check engine** with LLM used only for drafting and summarising (Decision D6) | Traceability and auditability outrank autonomy. A fixed check library is explainable, testable offline and does not hallucinate evidence |
| 2 | LLM-centred Prevention and Customer Resolution agents | Policy rule engine with approval tiers (D12); LLM only drafts text | Money commitments must be deterministic and auditable |
| 3 | Predictive modelling as a Priority 3 stretch but a headline capability | Predictive model is a **COULD/SHOULD** secondary feature, limited to product-by-category monthly risk (D10) | Section 1.2 |
| 4 | Graph analysis (NetworkX, graph DB considered) | PostgreSQL recursive queries for traceability; NetworkX only for visualisation in later phases (D5) | Genealogy depth is small and tabular; one datastore |
| 5 | Risk formula includes uncertainty inside the weighted sum | Uncertainty displayed **separately**, used only as a bounded sort uplift (section 10) | Missing data must never lower a risk score or read as safety |
| 6 | Customer resolution is a late-stage capability | Elevated to a top-tier pillar with SLA and Valve-style principles (section 9) | User reframing |
| 7 | Incident correlation by embeddings plus identifiers plus graph | A weighted, explainable, additive scorer over identifiers, time, text and attributes (D3) | Every link must be explainable to an investigator |
| 8 | "Suitable LLM" unspecified | Local-first, pluggable, optional LLM; system fully works with LLM off (D7) | Data sensitivity and failure isolation |
| 9 | Proposal Section 6.2 shows an agent layer between analytics and humans | Check engine sits there instead | See deviation 1 |

---

## 2. Pillars and priorities

### 2.1 Trade-off profile used for every decision (assumption)

ZeroTrace is a hackathon-to-pilot product built by a small team. Data may be on-premises and sensitive. Source formats are unknown. The default preference order, highest first, is:

1. Correctness, traceability and explainability
2. Human control and safety
3. Time to a working demo
4. Simplicity and maintainability
5. Cost and infrastructure footprint
6. Raw model accuracy and novelty of technology

Weights used in all decision matrices (sum 100):

| Criterion | Short | Weight | Meaning of a score of 5 |
|---|---|---|---|
| Correctness, traceability, explainability | Cor | 25 | Every output can be traced to source records and explained to an investigator |
| Human control and safety | Hum | 20 | Humans decide consequential actions; failure is safe and auditable |
| Time to working demo | Time | 17 | Achievable by a small team in a short sprint |
| Simplicity and maintainability | Simp | 15 | Few moving parts; a new engineer is productive quickly |
| Cost and infrastructure footprint | Cost | 12 | Cheapest to run (5 is cheapest), runs on one modest machine |
| Raw model accuracy and novelty | Acc | 11 | Best expected predictive quality or capability |

Scores are 1 (poor) to 5 (excellent). **Weighted total = (25·Cor + 20·Hum + 17·Time + 15·Simp + 12·Cost + 11·Acc) / 100**, a number from 1 to 5. A decision's pick is the highest-scoring eligible option unless the text states a constraint exclusion. Scores are the author's judgement and are meant to be challenged. The revisit trigger on each decision says what evidence would change the pick. If ABT-CPD's weights differ (for example cost matters more), rerun the matrices.

### 2.2 Pillars

| Pillar | Name | Priority | Purpose | Why this rank |
|---|---|---|---|---|
| **A** | Incident detection and correlation | P0 (centre) | Detect overlap among incoming complaints; novelty flags; explainable candidate incidents | Without it, a new issue shows up as scattered tickets |
| **B** | Traceability and impact scoping | P0 | Batch, serial, delivery, customer, line, supplier scope with confirmed/potential/unverified status | Containment and customer care both depend on scope |
| **C** | Guided investigation (check engine) | P0 | Ordered checks, hypotheses, evidence, verified cause, CAPA | Turns a signal into a cause |
| **D** | Customer resolution | P0 | Interim remedy, SLA, communication, closure | The user's explicit priority; reduces harm while investigation runs |
| **E** | Historical analytics, recurring-risk checklists and risk input | P1 (secondary) | Pareto, trends, chronic problems, relationships, checklist generator, predictive risk | Needed for the problem statement; valuable but not on the critical path |
| **F** | Platform | P0 enabling | Ingestion, data quality, RBAC, audit, dashboards, alerts | Required for every pillar |

Build order: F (thin) → A+B → C → D → E. The first demo (MVP) must show A to D end to end on synthetic data; E ships as reports and the checklist generator; the predictive model is last.

---
## 3. Functional requirements

**Key.** Priority uses MoSCoW (M Must, S Should, C Could, W Won't for this release). "Maps to" uses:
- **P1 to P9**: the nine expected-solution items (P1 classify, P2 Pareto, P3 recurring/chronic, P4 relationships, P5 high-risk products/processes, P6 predict categories/risk, P7 recommend actions, P8 management dashboard, P9 KPIs towards zero complaints).
- **T1 to T6**: the six numbered technical requirements (T1 19-year database, T2 core fields, T3 optional fields, T4 add new data and keep improving, T5 actionable recommendations, T6 prototype dashboard/alert).
- **C1 to C6**: the proposal's six capabilities (C1 historical intelligence, C2 correlation and incident discovery, C3 traceability and impact, C4 investigation, C5 customer resolution, C6 corrective action and learning).

### 3.1 Data ingestion and structuring (Pillar F)

| ID | Requirement | Pri | Acceptance criteria | Maps to |
|---|---|---|---|---|
| FR-001 | Import historical complaints from CSV and from a SQL source via configurable column mapping | M | A 25,000-row CSV imports in under 5 minutes; rows failing validation are written to a rejects table with reason; row counts (read, loaded, rejected) reconcile exactly | T1, T2, T3, C1 |
| FR-002 | Mapping profiles: a data admin maps source columns to canonical fields, saves, and reuses the profile | M | Profile saved and reapplied to a second file with the same layout without edits; unmapped required fields block the import with a clear message | T1, T2 |
| FR-003 | Import of related files: batches, deliveries, production runs, material lots, quality tests, corrective actions | M | Each file type loads independently; foreign keys that do not resolve are loaded as "unresolved link" records, not dropped | T3, C3 |
| FR-004 | Ingest new complaints by API and by a web form | M | A POST creates a complaint and returns an ID in under 1 s (p95); the same payload with the same source ID twice does not create a duplicate (idempotent) | T4, C1 |
| FR-005 | Preserve source identifiers, original text and import lineage on every record | M | Every complaint row links to its import job, source file and source row number; original description text is stored unmodified | T1, C1 |
| FR-006 | Normalise dates, product names, customer names, and units; keep raw values alongside canonical values | M | Date formats tested include at least DD/MM/YYYY, MM/DD/YYYY (by profile), ISO and Excel serials; unparseable dates are flagged, never defaulted | T2, P1 |
| FR-007 | Compute a per-record and per-source data-quality score and report it | S | Score formula in section 5.6; dashboard shows completeness of batch, process and test fields; a record with no batch number scores lower than one with it | T3, C1 |
| FR-008 | Re-import and correction: later files may update existing records with a diff and audit entry | S | Changing a field via re-import creates an audit entry with old and new values | T4 |

### 3.2 Classification and text understanding (Pillars A, E)

| ID | Requirement | Pri | Acceptance criteria | Maps to |
|---|---|---|---|---|
| FR-010 | Classify each complaint into a versioned two-level taxonomy, multi-label, with a primary label and a confidence per label | M | On the held-out time-split test set, macro-F1 ≥ 0.70 for top-level categories on real data, ≥ 0.85 on synthetic data (targets confirmed after baseline); every label carries a confidence value | P1, C1 |
| FR-011 | Seed taxonomy covers: product quality deviation, physical defect, packaging, contamination/foreign matter, infestation, sensory, weight/quantity, process-related, customer-specific, plus Unclassified/Novel | M | All nine categories from the problem statement exist; each has at least a definition and 5 example phrases | P1 |
| FR-012 | Complaints below the confidence threshold, or labelled Unclassified/Novel, go to a human review queue | M | Threshold is configurable (default 0.55); reviewer corrections are stored as labelled training data with reviewer and time | P1, T4 |
| FR-013 | Extract identifiers (batch, serial, lot, delivery), dates and quantities from free text and propose them as unconfirmed candidates | S | On synthetic text containing "batch B-402", the extractor proposes B-402 as an unconfirmed candidate; nothing extracted is written to a confirmed field automatically | T3, C1 |
| FR-014 | Compute and store an embedding for every complaint and support similarity search | M | Top-10 similar complaints returned in under 500 ms (p95) on 25,000 records; each result shows similarity score and matching shared attributes | C1, C2 |
| FR-015 | Taxonomy management: add, rename, merge categories with versioning, no loss of history | S | Merging two categories reclassifies history under the new version while keeping the old label retrievable | P1 |

### 3.3 Correlation, novelty and incident discovery (Pillar A)

| ID | Requirement | Pri | Acceptance criteria | Maps to |
|---|---|---|---|---|
| FR-020 | On every new or updated complaint, search for related complaints and open incidents using shared identifiers, time window, text similarity and attribute overlap | M | The scenario 1 complaints (section 14) are linked into one candidate incident after the 4th complaint at the latest; processing latency per complaint under 5 s (p95) | C2, P4 |
| FR-021 | Produce a pairwise and incident-level correlation score (0 to 1) with an itemised explanation | M | Each link lists the contributing evidence types, their raw values (for example "shared supplier lot L-77, 31 h apart, cosine 0.71") and weights used | C2, P4 |
| FR-022 | Create a candidate incident, or attach to an existing one, when the score exceeds a configured threshold; below it, create a "watch" link only | M | Thresholds configurable; a complaint can belong to one incident and have watch links to others; changes are audited | C2 |
| FR-023 | Investigators can merge, split, or remove complaints from incidents; reasons recorded | M | After a split, both resulting incidents keep full history; the audit shows who and why; the engine does not re-merge a manually split pair without a new evidence trigger | C2 |
| FR-024 | Novelty flag: mark a complaint or incident as unfamiliar when its text is far from all historical complaints or its category combination is rare | M | In scenario 1, the incident is flagged "novel" and not forced into an unrelated historical category; flag shows the nearest historical neighbours and distances | C2 |
| FR-025 | Rate-anomaly detection: monitor complaint rate per product and category, normalised by units shipped, and raise a signal on control-chart violations | S | On synthetic data with an injected 3× rate rise, the signal fires within 7 days; false signals under 1 per 100 product-category-weeks on stable data | C2, P3, P5 |
| FR-026 | Nightly reconciliation job re-evaluates open incidents and recent complaints against all data to catch links missed online | S | Seeded missed link is found by the next reconciliation run; the job reports changes and never silently removes manual decisions | C2 |
| FR-027 | Recurrence detection against closed incidents and prior corrective actions | M | A complaint matching a closed incident's cause and scope raises a "possible recurrence" flag and links the original CAPA | P3, C6 |

### 3.4 Traceability and impact scoping (Pillar B)

| ID | Requirement | Pri | Acceptance criteria | Maps to |
|---|---|---|---|---|
| FR-030 | Backward genealogy: from a complaint to batch, production run, line, equipment, shift, material lots, suppliers and quality tests | M | In scenario 1, from batch B401 the system returns Line 1, the run, and the supplier lot; query returns in under 2 s (p95) | C3, P4 |
| FR-031 | Forward genealogy: from a batch, material lot or run to all downstream batches, deliveries and customers | M | From the suspect supplier lot, returns all four scenario batches and all customers who received them, with no omissions against ground truth | C3 |
| FR-032 | Impact status per entity: **confirmed**, **potential**, **unverified**, with the evidence for each | M | Status values are stored and displayed; a "potential" entity never appears in "confirmed" totals; each entity shows how it was linked | C3 |
| FR-033 | Missing-batch candidate matching: for a complaint without a batch, return ranked candidate batches from product, customer, delivery dates and quantities; the system never auto-selects | M | Customer D in scenario 1 receives a ranked candidate list; the complaint stays "batch unconfirmed" until a human confirms; attempts to write an unconfirmed batch as confirmed by any automated path fail in test | T3, C3 |
| FR-034 | Serial-level tracking: store serials or serial ranges per batch where provided; report serial ranges for a defect pattern | S | In scenario 2, complaints with serials 4412, 4590 and 4701 yield a suspect range with min, max and the run and shift containing them | C3 |
| FR-035 | Affected-customer and delivery list with export (CSV) and counts of units exposed, flagged by status | M | Export contains customer reference, delivery, batch, quantity, impact status; excludes fields not permitted for the user's role | C3, C5 |
| FR-036 | Containment recommendation: propose hold/recall-review lists for affected inventory; a QM must approve; the system never changes any stock status in an external system | S | Recommendation is a task awaiting approval; there is no outbound write capability in the integration layer | C3, C4 |
| FR-037 | Surface traceability gaps: unresolved links and missing identifiers per incident | M | Incident view lists each gap with a suggested request (who to ask, for what record) | C3, T3 |

### 3.5 Guided investigation (Pillar C)

| ID | Requirement | Pri | Acceptance criteria | Maps to |
|---|---|---|---|---|
| FR-040 | Generate an ordered **check plan** for a new incident from the check library, using the incident's symptoms, scope and available data | M | Plan covers the eight domains in section 8.2 (materials, equipment, process parameters, environment, people/shift, packaging, storage/transport, supplier change control); every check shows why it was proposed | C4, P7, T5 |
| FR-041 | Check library management: create, edit, retire, version checks with applicability rules, owner role, required evidence and expected result | M | A QM can add a check and see it appear in the next generated plan; retired checks stay in old plans | C4 |
| FR-042 | Hypotheses and evidence: investigators and the system add hypotheses; each evidence item is linked to hypotheses as supporting or contradicting, with source record reference | M | A hypothesis shows counts of supporting and contradicting evidence; evidence without a source reference cannot be saved as "verified" | C4 |
| FR-043 | Evidence and hypothesis states: Proposed, Under test, Supported, Refuted, Verified (verified only by authorised human) | M | Only roles QI (propose) and QM (verify) can set Verified; system roles cannot; state changes are audited | C4 |
| FR-044 | Assign checks as tasks with owner, due date, requested evidence and status; send notifications | M | Task due in 24 h and overdue produce notifications; completing a task requires a result or "not available" with reason | C4, T6 |
| FR-045 | Rank open hypotheses by an explainable evidence score (not by LLM confidence) and suggest the next most informative check | S | Ranking inputs are visible and reproducible; the same inputs give the same ranking | C4 |
| FR-046 | Retrieve similar closed incidents with verified causes and their CAPA outcomes | S | A new complaint worded differently from scenario 1 retrieves the closed scenario 1 incident in the top 3 | C4, C6 |
| FR-047 | Root cause verification workflow: proposal with evidence summary, QM approval, recorded rationale | M | Closing an incident as "root cause verified" is blocked without at least one verified evidence item and a QM approval | C4 |
| FR-048 | Check-library feedback: after closure, propose new or modified checks from the verified cause (for example "incoming residue test") for QM approval | S | In scenario 1 closure, a proposed new supplier change-control check appears in an approval queue; nothing enters the library without approval | C4, C6 |
| FR-049 | LLM-assisted incident summary and draft hypotheses, labelled as AI-generated, always with citations to source records | C | Every summary sentence about a fact has a link to a record; a summary with an uncited factual claim fails validation and is not shown (section 13.4) | C4 |

### 3.6 Customer resolution (Pillar D)

| ID | Requirement | Pri | Acceptance criteria | Maps to |
|---|---|---|---|---|
| FR-050 | Acknowledgement SLA tracking per complaint with a clock and breach alerts | M | Default SLA: acknowledgement within 4 business hours (configurable); breach alert to team lead at 75% of SLA elapsed | C5, T6 |
| FR-051 | Remedy proposal from a declarative policy: inputs severity, product value, customer history, impact status, incident status; output remedy tier and options | M | For each policy rule in section 9.3, a test case produces the expected tier; every proposal cites the rule ID and policy version | C5 |
| FR-052 | Approval tiers: tier 1 auto-proposed and approved by CSA, higher tiers by QM or commercial authority; no remedy is committed without the recorded approver | M | An attempt to mark a tier 2 remedy approved by a CSA fails with an authorisation error; audit entry exists for every approval | C5 |
| FR-053 | Safety-critical escalation: any complaint with a safety flag (illness, injury, allergen, foreign body causing harm) is escalated immediately to QM with a "do not offer remedy until reviewed" banner and no draft sent | M | A test complaint containing "injury" or flagged by the safety rule opens an urgent task within 1 minute, and remedy approval is blocked until QM acknowledges | C5, C3 |
| FR-054 | Draft customer communications from templates (optionally polished by an LLM), always requiring human review and send | M | Drafts include acknowledgement, interim update, remedy offer and closure; the system has no code path to send a draft without a recorded human approver | C5 |
| FR-055 | Interim remedy while investigating: allow a remedy to be offered and fulfilled before root cause is verified when policy allows | M | A tier 1 replacement can be approved and tracked while the incident status is "Investigating" | C5 |
| FR-056 | Bulk remedy proposals for all customers of confirmed-affected deliveries, each individually reviewable | S | In scenario 1, proposals are created for customers A to E; none is sent until individually approved or approved as a batch by an authorised user | C5, C3 |
| FR-057 | Abuse and anomaly flags on remedy requests (repeat claims, unusual value, mismatch with delivery records) shown to the approver; flags never auto-reject | S | A customer with 4 claims in 90 days is flagged; the proposal is still created; decision remains human | C5 |
| FR-058 | Resolution tracking and closure: states Proposed, Approved, Offered, Accepted, Fulfilled, Declined, Closed; customer response recorded | M | State machine enforced; closure requires fulfilment or documented decline | C5 |
| FR-059 | Customer follow-up: record satisfaction response and reopen on negative response | C | Negative response reopens the resolution and notifies CSA | C5 |

### 3.7 Corrective and preventive action (Pillars C, E)

| ID | Requirement | Pri | Acceptance criteria | Maps to |
|---|---|---|---|---|
| FR-060 | CAPA records with owner, due date, rationale, scope, verification method, approval, effectiveness-review date | M | Required fields enforced; status changes audited | C6, T5 |
| FR-061 | Effectiveness review and recurrence check at the review date: compare complaint rate for the affected scope before and after, normalised by units | S | Review shows the numbers used; "effective" requires a human sign-off | C6, P3 |
| FR-062 | Warn when a proposed action previously failed or was ineffective for a similar cause | S | Proposing an action linked to a past "ineffective" CAPA shows the past record before saving | C6, P3 |

### 3.8 Historical analytics, risk and recommendations (Pillar E)

| ID | Requirement | Pri | Acceptance criteria | Maps to |
|---|---|---|---|---|
| FR-070 | Pareto analysis by category, product, customer, line, supplier, with filters and period | M | Totals reconcile to the complaint count in the database; top-N contributors with cumulative percentage; the 80% line is shown | P2, C1 |
| FR-071 | Trend analysis: complaint counts and rates per period, with rate normalised by units shipped when volume data exists | M | Normalised and raw views are both available; missing volume is shown as "not normalisable", never as zero | P2, P9 |
| FR-072 | Recurring complaints and chronic problem areas: product-category-line combinations with repeated complaints over a configured window, and the age of the problem | M | A rule "≥ 3 complaints in 12 months across ≥ 2 distinct batches" lists chronic combinations; thresholds configurable | P3 |
| FR-073 | Relationship analysis: contingency views of product × complaint type, customer × complaint type, and complaint type × recorded root cause, with strength and sample size | S | Cells with fewer than 5 records are marked low-support; each cell links to underlying complaints | P4 |
| FR-074 | High-risk products and processes ranking using the risk score (section 10) at product, line and supplier level | M | Ranking reproducible from stored inputs; each rank shows its factor values | P5 |
| FR-075 | Corrective-action effectiveness analysis from history: recurrence after action by action type | S | Report shows share of actions followed by a repeat complaint within 12 months | P3, P7 |
| FR-076 | **Recurring-risk checklist generator**: periodic (default monthly) per-line and per-product checklists built from chronic problems and verified historical root causes, each item citing its source incidents | S | Checklist for a line lists checks ordered by risk; each item shows source incidents; a PS can mark items done with notes; QM approves publication | P7, P3, T5 |
| FR-077 | Predictive risk: monthly probability estimate and likely category for each product-category, with a stated uncertainty interval and a naive baseline for comparison | S | Model beats the seasonal-naive baseline on the time-split test by the margin in section 11.4, or the feature is shown as "not better than baseline" | P6 |
| FR-078 | Preventive and corrective recommendations from the check library, verified past CAPAs and checklist items, each with rationale and source | M | Every recommendation displays its evidence and whether it is based on verified or hypothesised cause | P7, T5 |

### 3.9 Risk scoring (Pillars A, E)

| ID | Requirement | Pri | Acceptance criteria | Maps to |
|---|---|---|---|---|
| FR-080 | Compute incident risk and product/line/supplier risk using the formula in section 10 | M | Unit tests with fixed inputs yield the documented outputs to 2 decimals | P5, C2 |
| FR-081 | Show uncertainty separately: missing-data score and list of gaps beside the risk score | M | Two complaints with equal risk but different gaps show different uncertainty values; a missing batch never lowers the risk score | P5, C3 |
| FR-082 | Risk weights and scales are configurable by QM, versioned, and each stored score records the config version | S | Changing weights does not alter historical stored scores; recalculation is an explicit action | P5 |

### 3.10 Dashboards, alerts and KPIs (Pillar F)

| ID | Requirement | Pri | Acceptance criteria | Maps to |
|---|---|---|---|---|
| FR-090 | Incident command centre: open incidents ranked by risk, scope, status, age, SLA state | M | Updates within 30 s of a new complaint without manual refresh | P8, T6 |
| FR-091 | Quality overview dashboard: Pareto, trends, chronic list, high-risk ranking, data-quality coverage | M | Loads in under 3 s (p95) for 25,000 complaints | P8, P2, P3, P5 |
| FR-092 | Investigation workspace and customer resolution views | M | All data in sections 8 and 9 reachable in at most 2 clicks from the incident | C4, C5 |
| FR-093 | Alerts: new candidate incident, risk band change, new evidence, SLA breach, overdue task, rate anomaly; in-app and email | M | Alert shown in-app within 30 s of the event; email delivered to a test mailbox within 2 minutes; user can set per-type preferences | T6 |
| FR-094 | KPI panel with the KPIs and formulas in section 12 | M | Each KPI shows formula, period, numerator and denominator | P9 |
| FR-095 | Read-only reporting views of the database for BI tools such as Power BI | C | A documented SQL schema exposes Pareto, trend, incident and KPI views with no PII columns | P8 |
| FR-096 | Executive view hides customer-identifying fields | S | EXEC role cannot retrieve customer names or contacts by UI or API | P8 |

### 3.11 Platform

| ID | Requirement | Pri | Acceptance criteria | Maps to |
|---|---|---|---|---|
| FR-100 | Authentication and role-based access with the six personas | M | Each persona can perform only the permissions in section 1.5; negative tests per role pass | C5, C6 |
| FR-101 | Immutable audit log of all writes, approvals, exports and AI outputs | M | Entries cannot be edited or deleted through the application; each has actor, time, action, before/after | C4, C5 |
| FR-102 | Synthetic scenario loader for demos and tests | M | One command loads scenario 1 or 2 into an empty database and an expected-results file | T6 |
| FR-103 | Model and configuration registry visible to admins: model version, training data window, metrics, thresholds | S | Every classification and risk output stores the model/config version | T4 |
| FR-104 | Feedback capture: every human correction (label, link, split, hypothesis outcome) is stored as training signal | M | Corrections appear in the next training export | T4 |

### 3.12 Priority summary

| Priority | Count | Notes |
|---|---|---|
| Must | 52 | Defines the MVP (section 15), with the Pillar E Must items delivered as reports only |
| Should | 22 | Pilot |
| Could | 3 | Production backlog |

(Counts are for the IDs above; update when the table changes.)

---
## 4. Non-functional requirements

Reference load (assumption, to confirm): 19 years of history ≈ 25,000 to 60,000 complaints (design to 100,000), 50 to 500 products, up to 1 million batch/delivery/serial-range rows, 50 to 200 new complaints per day at peak, up to 50 concurrent users.

| ID | Category | Requirement | Measurable target | Verification |
|---|---|---|---|---|
| NFR-001 | Performance | New-complaint processing (classify, embed, correlate, risk) | p95 ≤ 5 s end to end at 200 complaints/day | Load test |
| NFR-002 | Performance | API reads for lists and incident detail | p95 ≤ 500 ms; dashboard load p95 ≤ 3 s | Load test |
| NFR-003 | Performance | Traceability query depth 6 over 1 M edges | p95 ≤ 2 s | Benchmark |
| NFR-004 | Performance | Historical bulk load and embedding of 100,000 complaints | ≤ 60 min on one 8-vCPU machine without GPU | Benchmark |
| NFR-005 | Scalability | Vertical headroom without redesign | 10× reference load with only machine resizing; documented scale-out path | Review and test at 3× |
| NFR-006 | Availability | Pilot service availability (business hours) | ≥ 99.0% monthly; RTO 4 h; RPO 24 h | Monitoring, restore drill |
| NFR-007 | Availability | Degraded mode | With LLM, embedding service or email down, intake, correlation (identifier-based), traceability and approvals still work | Fault-injection test |
| NFR-008 | Security | Authentication, session and transport | TLS 1.2+ on all endpoints; SSO (OIDC) in pilot, local accounts with Argon2 hashing in MVP; session timeout 30 min idle | Security test |
| NFR-009 | Security | RBAC enforced server-side | 100% of endpoints have an explicit permission; deny by default | Automated route-permission test |
| NFR-010 | Security | Secrets and dependencies | No secrets in code or images; dependency scan with zero known critical vulnerabilities at release | CI |
| NFR-011 | Audit | Complete, tamper-evident audit | Every write, approval, export and AI output logged; hash-chained entries; retention ≥ 7 years configurable | Audit test |
| NFR-012 | Privacy | Data minimisation | Customer PII stored only in the customer table; no PII in logs, embeddings inputs to external services, or analytics views; EXEC role sees no PII | Automated scan, role tests |
| NFR-013 | Privacy | Retention and erasure | Configurable retention; a customer erasure request anonymises PII while keeping complaint facts and audit | Test |
| NFR-014 | Explainability | Every score and link has a human-readable explanation | 100% of correlation links, risk scores, classifications and recommendations show inputs and rule/model version | UI test |
| NFR-015 | Explainability | Reproducibility | Same inputs and versions reproduce the same score and ranking bit-for-bit for non-LLM outputs | Regression test |
| NFR-016 | Observability | Logging, metrics, tracing | Structured JSON logs with request ID; metrics for latency, queue depth, job outcome, model confidence distribution; alerts on job failure within 5 min | Review |
| NFR-017 | Observability | Model health | Drift report (PSI on input features and label mix) weekly; classification confidence histogram on dashboard | Report check |
| NFR-018 | Data quality | Ingestion integrity | 100% of rows either loaded or in rejects with reason; zero silent drops | Reconciliation test |
| NFR-019 | Data quality | No fabricated values | Missing fields stay null; no imputation of identifiers; verified by tests that inject nulls | Test |
| NFR-020 | Maintainability | Test coverage and CI | ≥ 80% line coverage on rules, scoring and policy modules; lint and tests run in CI on each merge | CI |
| NFR-021 | Portability | Deployment | Entire stack starts from one compose file in under 10 minutes on a clean machine with documented prerequisites | Fresh-machine test |
| NFR-022 | Usability | Core task efficiency | A new user can confirm a candidate batch or approve a tier 1 remedy in ≤ 5 clicks; investigators rate usability ≥ 4/5 in pilot | Pilot survey |
| NFR-023 | Accessibility | UI | WCAG 2.1 AA for core screens (contrast, keyboard) | Audit |
| NFR-024 | Backup | Backups | Daily database backup, restore tested quarterly | Drill |
| NFR-025 | Compliance support | Evidence for audits | Exportable incident dossier (PDF/JSON) with timeline, evidence, approvals | Test |

---

## 5. Data requirements

### 5.1 Entity model

Source identifiers are always kept. Canonical IDs are internal UUIDs. All tables carry `source_system`, `source_id`, `import_job_id`, `created_at`, `updated_at`.

```mermaid
erDiagram
    CUSTOMER ||--o{ COMPLAINT : raises
    PRODUCT ||--o{ COMPLAINT : concerns
    PRODUCT ||--o{ BATCH : "made as"
    BATCH ||--o{ SERIAL_RANGE : "has units"
    BATCH ||--o{ DELIVERY_LINE : "shipped in"
    DELIVERY ||--o{ DELIVERY_LINE : contains
    CUSTOMER ||--o{ DELIVERY : receives
    PRODUCTION_RUN ||--o{ BATCH : produces
    LINE ||--o{ PRODUCTION_RUN : executes
    MATERIAL_LOT ||--o{ RUN_MATERIAL : "consumed by"
    PRODUCTION_RUN ||--o{ RUN_MATERIAL : uses
    SUPPLIER ||--o{ MATERIAL_LOT : supplies
    BATCH ||--o{ QUALITY_TEST : tested
    COMPLAINT ||--o{ COMPLAINT_BATCH_LINK : "linked to"
    BATCH ||--o{ COMPLAINT_BATCH_LINK : "linked from"
    COMPLAINT ||--o{ COMPLAINT_LABEL : labelled
    INCIDENT ||--o{ INCIDENT_COMPLAINT : groups
    COMPLAINT ||--o{ INCIDENT_COMPLAINT : "belongs to"
    INCIDENT ||--o{ INCIDENT_SCOPE : "scopes"
    INCIDENT ||--o{ HYPOTHESIS : tests
    HYPOTHESIS ||--o{ EVIDENCE_LINK : "supported by"
    EVIDENCE ||--o{ EVIDENCE_LINK : "used in"
    INCIDENT ||--o{ CHECK_TASK : assigns
    CHECK_TEMPLATE ||--o{ CHECK_TASK : instantiates
    INCIDENT ||--o{ CAPA : triggers
    COMPLAINT ||--o{ RESOLUTION : "resolved by"
    INCIDENT ||--o{ RESOLUTION : "drives"
    RESOLUTION ||--o{ APPROVAL : "needs"
```

Core entities and key fields:

| Entity | Key fields | Notes |
|---|---|---|
| Complaint | id, received_at, raw_text, customer_id, product_id, reported_batch_text, reported_serial_text, channel, severity_reported, status, safety_flag, data_quality_score, embedding, embedding_model_version | Raw text immutable |
| Customer | id, source_ref, name, region, contact (restricted), segment | PII isolated |
| Product | id, code, name, variant, pack_type, spec_ref, unit_value | |
| Batch | id, batch_code, product_id, production_run_id, produced_at, qty_units, status | Unique on (product_id, batch_code) |
| Serial range | id, batch_id, serial_from, serial_to or serial list ref | Optional |
| Delivery, Delivery line | delivery_ref, customer_id, ship_date, batch_id, qty | Links customer to batch |
| Production run, Line | run_ref, line_id, equipment, shift, start, end | |
| Material lot, Run material, Supplier | lot_code, supplier_id, received_at, change_notes | Change control fields |
| Quality test | batch/lot/run ref, parameter, value, unit, spec_min, spec_max, tested_at | Process parameters share this table with a `kind` column |
| Complaint batch link | complaint_id, batch_id, status (confirmed, candidate, rejected), method, score, decided_by, decided_at | **Never auto-confirmed** |
| Complaint label | complaint_id, taxonomy_version, label, confidence, source (rule, model, human) | Multi-label |
| Incident | id, title, status, risk_score, risk_config_version, novelty_flag, created_at | |
| Incident complaint | incident_id, complaint_id, link_score, explanation (jsonb), added_by | |
| Incident scope | incident_id, entity_type, entity_id, impact_status (confirmed, potential, unverified), basis | |
| Hypothesis, Evidence, Evidence link | statement, state, source_ref, direction (supports, contradicts), added_by | |
| Check template, Check task | domain, applicability rule, expected result; owner, due, result, status | |
| CAPA | owner, due, scope, verification method, effectiveness review date, outcome | |
| Resolution, Approval | remedy tier, option, rule_id, policy_version, status; approver, decision, time | |
| Audit event | actor, action, entity, before, after, prev_hash, hash | Append only |

### 5.2 Identifier strategy

| Identifier | Meaning | Strategy |
|---|---|---|
| Batch | A production quantity made under one set of conditions | Mandatory unit of traceability. Stored as (product, batch_code) after normalising case, whitespace, separators and leading zeros. Raw string kept |
| Lot | Incoming material quantity from a supplier (material lot) or a packaging lot | Separate entity (`material_lot`); never conflated with batch. A mapping table records which lots a run consumed |
| Serial | Unit-level number | Optional. Stored as ranges per batch where contiguous, or lists. Required only for products that carry serials |
| Delivery | Shipment or order line linking customer to batch | Stored with ship date and quantity; the main bridge when a complaint lacks a batch |
| Run | A production run on a line | Links batches to line, equipment, shift and time |

Normalisation rules are configurable per source (for example "B-0401", "b401" and "B401" all map to canonical `B401` for the same product only). Ambiguous normalisations (the same canonical code in two products, which is expected) are always qualified by product.

### 5.3 Entity resolution

1. **Deterministic first**: exact match on source IDs, then on normalised keys.
2. **Fuzzy for names**: customer and product names matched with token similarity (Jaro-Winkler/trigram) above a high threshold (default 0.92) are proposed as merge candidates; merges below 0.98 require data admin confirmation; every merge is reversible (alias table, not destructive overwrite).
3. **No cross-product guessing**: batch codes are resolved only within a product.
4. Every automated match stores method, score and the alternatives considered.

### 5.4 Missing batch numbers

Applies when a complaint has no (or an unresolvable) batch.

1. Build a candidate set: deliveries to the complaining customer, for the product, within a configurable window before the complaint date (default 180 days; product-specific shelf life when known).
2. Score each candidate batch: delivery recency, quantity plausibility, same-customer other complaints with confirmed batches, and overlap with the batch set of the incident the complaint is being correlated to.
3. Present up to 5 ranked candidates with the evidence for each. Never select one automatically.
4. A human confirms one batch, marks "several possible", or marks "cannot determine". The decision and reason are audited.
5. Until confirmed, the complaint's impact is **potential** and every candidate batch is listed as **unverified** in incident scope. Candidates count toward exposure with a distinct label and toward uncertainty.
6. If the candidate set is empty, the complaint reports a traceability gap with a suggested data request.

### 5.5 Handling gaps in general

Missing fields stay null. The system records which fields are missing and why it matters (the gap list in FR-037). No imputation of identifiers, dates or measurements. Derived features (for example volume normalisation) state when the denominator is unavailable.

### 5.6 Data-quality scoring

Per-complaint score in [0, 1]:

DQ = 0.30·id_present + 0.20·date_valid + 0.15·product_resolved + 0.15·customer_resolved + 0.10·text_len_ok + 0.10·optional_fields_ratio

where `id_present` is 1 for a confirmed batch, 0.5 for a candidate list, 0 for none; `text_len_ok` is 1 when the description has at least 5 words; `optional_fields_ratio` is the share of present fields among root cause, corrective action, test result, process parameter. Source-level score is the mean over its records. The score is displayed, used in the uncertainty term (section 10), and never used to exclude a complaint from correlation.

### 5.7 Ingestion

| Aspect | Design |
|---|---|
| Historical load | Admin uploads CSV/XLSX or configures a read-only SQL connection; mapping profile applied; staging tables; validation; load; embedding job; classification job; report with counts and DQ |
| Continuous data | REST API `POST /complaints` and form; optional scheduled pull from a SQL view or watched folder every 15 min |
| Idempotency | Unique (source_system, source_id); re-ingest updates with diff |
| Validation | Required: received date, product reference, description. Optional: customer, batch, serial, others. Date must not be in the future or before the company's start date (configurable) |
| Failure handling | Row-level rejects with reason; job-level failure stops, records status, and leaves previously loaded data untouched (transaction per chunk) |
| Lineage | Each row links to its import job and source row |

---
## 6. System architecture

### 6.1 Overview

ZeroTrace is a **modular monolith** (one deployable backend with clear internal modules) plus a React front end and a small set of background workers, all on one PostgreSQL database. Modules communicate through in-process interfaces and a Postgres-backed job queue. This keeps the MVP simple (one repository, one compose file) while module boundaries allow later extraction.

Technology stack (locked on approval; each choice is justified in section 7):

| Layer | Choice |
|---|---|
| Language and runtime | Python 3.11 (backend, workers, ML), TypeScript (front end) |
| API | FastAPI, Pydantic v2 validation, SQLAlchemy 2 plus Alembic migrations |
| Database | PostgreSQL 16 with `pgvector`, `pg_trgm`, JSONB; recursive CTEs for genealogy |
| Jobs | Postgres-backed queue (`procrastinate`) plus a scheduler for nightly jobs |
| NLP and ML | scikit-learn, `sentence-transformers` (bge-small-en-v1.5), rules in Python/YAML; statsmodels for control charts and the baseline forecast |
| LLM (optional) | Provider interface; default local model through Ollama; cloud provider optional on redacted text |
| Front end | React 18, TypeScript, Vite, Recharts (charts), Cytoscape.js (relationship view, phase 2) |
| Auth | Local accounts in MVP; OIDC in pilot |
| Notifications | In-app (server-sent events) and email (SMTP; MailHog in development) |
| Packaging | Docker and docker-compose; single VM |
| Observability | Structured logging, Prometheus metrics endpoint, Grafana optional |
| BI | Custom React dashboards; read-only reporting schema for Power BI |

### 6.2 Component diagram

```mermaid
flowchart TB
    subgraph Sources["Data sources"]
        CSV["Historical CSV or SQL exports"]
        NEWC["New complaints: form, API, feed"]
        PROD["Batch, delivery, run, lot, test data"]
    end

    subgraph Core["ZeroTrace backend - modular monolith"]
        ING["Ingestion and validation"]
        DQ["Data quality and entity resolution"]
        NLP["Text pipeline: rules, classifier, embeddings"]
        COR["Correlation engine and novelty detection"]
        TRC["Traceability service"]
        RSK["Risk scoring service"]
        INV["Investigation check engine"]
        RES["Customer resolution and policy engine"]
        CAPA["CAPA and learning service"]
        ANA["Historical analytics and checklist generator"]
        APR["Approvals and authorisation"]
        NOT["Notification service"]
        AUD["Audit log"]
        LLM["LLM gateway: optional, redacting"]
    end

    subgraph Store["PostgreSQL 16"]
        REL[("Relational data and genealogy")]
        VEC[("pgvector embeddings")]
        JOB[("Job queue")]
        RPT[("Read-only reporting views")]
    end

    subgraph UI["React front end"]
        CC["Incident command centre"]
        IW["Investigation workspace"]
        CR["Customer resolution"]
        QO["Quality overview and KPIs"]
        ADM["Admin console"]
    end

    EXT["Power BI or other BI tools"]
    MAIL["Email server"]
    OLL["Local LLM runtime"]

    CSV --> ING
    NEWC --> ING
    PROD --> ING
    ING --> DQ
    DQ --> REL
    DQ --> NLP
    NLP --> VEC
    NLP --> COR
    COR --> TRC
    TRC --> RSK
    RSK --> INV
    RSK --> RES
    INV --> CAPA
    CAPA --> ANA
    ANA --> RSK
    INV --> APR
    RES --> APR
    COR --> NOT
    RES --> NOT
    INV --> NOT
    NOT --> MAIL
    INV --> LLM
    RES --> LLM
    LLM --> OLL
    Core --> AUD
    Core --> REL
    COR --> JOB
    REL --> RPT
    RPT --> EXT
    Core --> UI
```

Key flows: a complaint enters through Ingestion, is validated, normalised and stored; the text pipeline classifies and embeds it; the correlation engine finds related complaints and creates or updates a candidate incident; traceability computes scope; risk scoring ranks it; the check engine produces the check plan while the resolution service proposes remedies in parallel; approvals gate every consequential action; the audit log records everything.

### 6.3 Incident lifecycle

```mermaid
stateDiagram-v2
    [*] --> Candidate : correlation score above threshold
    Candidate --> Triage : analyst opens
    Candidate --> Dismissed : judged unrelated
    Triage --> Investigating : QM confirms incident
    Triage --> Dismissed : false alarm
    Investigating --> Containment : QM approves containment
    Investigating --> Investigating : checks and evidence added
    Containment --> Investigating : more evidence needed
    Containment --> CauseProposed : QI proposes cause
    Investigating --> CauseProposed : QI proposes cause
    CauseProposed --> CauseVerified : QM verifies with evidence
    CauseProposed --> Investigating : rejected
    CauseVerified --> ActionsInProgress : CAPA approved
    ActionsInProgress --> Monitoring : actions verified
    Monitoring --> Investigating : recurrence detected
    Monitoring --> Closed : effectiveness confirmed and customer resolutions closed
    Dismissed --> [*]
    Closed --> [*]
```

Parallel track (not shown in the diagram, to keep it valid and readable): from **Triage** onward, each affected customer has a resolution that moves Proposed, Approved, Offered, Accepted, Fulfilled, Closed (FR-058) independently of the technical states. An incident cannot move to **Closed** until every resolution is Closed or formally waived by an authorised person (FR-047, section 9.5).

Rules on transitions: only QM can approve containment, verify cause, approve CAPA, close, or waive; the system itself can only create Candidate and add Monitoring recurrence flags; every transition is audited with actor and reason.

### 6.4 API surface outline

REST over HTTPS, JSON, versioned under `/api/v1`. All endpoints require authentication and a role permission; list endpoints paginate (default 50, max 200).

| Area | Endpoints (method path) | Notes |
|---|---|---|
| Auth | POST /auth/login, POST /auth/logout, GET /me | OIDC in pilot |
| Ingestion | POST /imports (multipart), GET /imports/{id}, GET /imports/{id}/rejects, CRUD /mapping-profiles | DA only |
| Complaints | POST /complaints, GET /complaints, GET /complaints/{id}, PATCH /complaints/{id}, GET /complaints/{id}/similar, GET /complaints/{id}/batch-candidates, POST /complaints/{id}/batch-decision | Batch decision requires QI/QM/CSA |
| Review | GET /review-queue, POST /complaints/{id}/labels | |
| Incidents | GET /incidents, GET /incidents/{id}, POST /incidents/{id}/merge, POST /incidents/{id}/split, POST /incidents/{id}/transition, GET /incidents/{id}/scope, GET /incidents/{id}/explanation, GET /incidents/{id}/dossier | |
| Traceability | GET /trace/batch/{id}/backward, GET /trace/batch/{id}/forward, GET /trace/lot/{id}/forward, GET /trace/serial?product=&serial= | |
| Investigation | GET/POST /incidents/{id}/hypotheses, POST /hypotheses/{id}/evidence, GET /incidents/{id}/check-plan, POST /incidents/{id}/check-plan/regenerate, PATCH /tasks/{id}, CRUD /check-templates, GET /check-template-proposals | |
| Resolution | GET /resolutions, POST /resolutions/{id}/propose, POST /resolutions/{id}/approve, POST /resolutions/{id}/transition, POST /resolutions/{id}/drafts, POST /drafts/{id}/approve-send | Approve endpoints check tier authority |
| CAPA | CRUD /capas, POST /capas/{id}/effectiveness-review | |
| Analytics | GET /analytics/pareto, /analytics/trends, /analytics/chronic, /analytics/relationships, /analytics/risk-ranking, /analytics/predictions, GET /checklists, POST /checklists/generate, POST /checklists/{id}/publish | |
| KPIs | GET /kpis | |
| Risk config | GET/PUT /risk-config | QM only; versioned |
| Policy | GET /policy, PUT /policy (versioned, QM and commercial authority) | |
| Admin | CRUD /users, /roles, /taxonomy; GET /models; GET /audit | |
| Alerts | GET /alerts, GET /alerts/stream (SSE), PUT /alert-preferences | |
| Health | GET /health, GET /metrics | |

Standard error contract: `{ "error": { "code": "...", "message": "...", "details": [...], "request_id": "..." } }` with codes 400 validation, 401, 403, 404, 409 conflict (state or idempotency), 422 business-rule violation, 503 dependency unavailable.

---

## 7. Key design decisions

Every decision below uses the trade-off profile in section 2.1. Columns: Cor 25, Hum 20, Time 17, Simp 15, Cost 12, Acc 11. Totals are the weighted average out of 5.

Format per decision: context, options, matrix, pick, rationale, risks, revisit trigger.

### D1. Primary datastore

**Context.** The system needs relational data with strong integrity, vector similarity search for complaint text, and multi-hop traceability queries, at 100,000 complaints and about 1 M genealogy rows.

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. PostgreSQL + pgvector (single store) | 5 | 4 | 5 | 5 | 5 | 3 | **4.58** |
| B. PostgreSQL + separate vector DB (for example Qdrant) | 4 | 4 | 3 | 3 | 3 | 4 | 3.56 |
| C. PostgreSQL + Neo4j graph DB | 4 | 4 | 2 | 2 | 2 | 4 | 3.12 |
| D. Warehouse or lakehouse (DuckDB/Parquet, Snowflake or similar) | 3 | 3 | 3 | 3 | 2 | 3 | 2.88 |

**Pick: A.** One transactional store gives foreign keys, transactions across complaint, link, approval and audit writes (the integrity the correctness criterion needs), `pgvector` HNSW indexes handle this scale comfortably, and one backup and one security model apply. Warehouses are optimised for analytics, not for the transactional approval workflow. Risks: vector search quality and speed at much larger scale; mitigation: the embedding access is behind a repository interface. **Revisit** if vector search p95 exceeds 500 ms at over 1 M vectors, or if a customer mandates an existing warehouse (then add it as a read replica for analytics, not as the system of record).

### D2. Complaint classification approach

**Context.** Multi-category text classification on messy free text, with a historical label set of unknown quality, a taxonomy that will evolve, and a need for explanations and human correction.

Options: A rules and keywords; B TF-IDF plus logistic regression; C embeddings plus logistic regression; D LLM zero or few-shot; E layered hybrid (rules for high-precision cases, embedding classifier for the rest, human review for low confidence, LLM only offline to propose taxonomy and weak labels that a human approves).

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Rules and keywords only | 4 | 5 | 4 | 5 | 5 | 2 | 4.25 |
| B. TF-IDF + linear model | 4 | 4 | 4 | 4 | 5 | 3 | 4.01 |
| C. Embeddings + linear classifier | 4 | 4 | 4 | 4 | 4 | 4 | 4.00 |
| D. LLM zero/few-shot per complaint | 3 | 3 | 4 | 3 | 2 | 4 | 3.16 |
| E. Hybrid: rules + embedding classifier + review queue | 5 | 5 | 4 | 3 | 4 | 5 | **4.41** |

**Pick: E**, with **multi-label** output (a complaint can be both "packaging" and "contamination") and a primary label for reporting, using a **two-level, versioned taxonomy** seeded with the nine problem-statement categories plus an Unclassified/Novel bucket. Single-label would force false certainty and break Pareto reporting honesty; multi-label Pareto counts the primary label, and an alternate view counts all labels. Rules give instant, explainable behaviour on day one (before labels are cleaned) and a safety net for safety keywords; the embedding classifier reuses the embeddings already computed for similarity (no extra infrastructure) and handles paraphrase; the review queue turns low confidence into labelled data. Per-class one-vs-rest logistic regression with calibrated probabilities. Risks: noisy historical labels cap accuracy; mitigation: label audit sample of 500, class-weighting, and per-class reporting. **Revisit** if macro-F1 on the time-split test is under 0.65 after label cleaning (then try fine-tuning a small transformer) or if non-English text exceeds 10% (then switch embedding model, D8).

### D3. Complaint correlation and incident clustering

**Context.** This is Pillar A, the core. It must link complaints that share a root cause even when wording, product or customer differ, explain each link, and cope with missing identifiers.

Options: A shared-identifier joins plus time windows; B embedding similarity only; C graph community detection (for example Louvain on a complaint-entity graph); D hybrid weighted scorer that sums transparent evidence terms (shared identifiers with entity-specific weights, time proximity decay, text similarity, attribute overlap such as product family and category) and clusters by thresholded links.

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Identifier joins + time window | 4 | 5 | 5 | 5 | 5 | 2 | 4.42 |
| B. Embedding similarity only | 3 | 3 | 4 | 4 | 5 | 3 | 3.56 |
| C. Graph community detection | 3 | 3 | 3 | 3 | 4 | 4 | 3.23 |
| D. Hybrid weighted additive scorer | 5 | 5 | 4 | 4 | 5 | 5 | **4.68** |

**Pick: D.** Pairwise score = Σ wᵢ·eᵢ over evidence terms (shared batch, shared material lot, shared supplier, shared line or run, shared delivery route, time proximity, text cosine similarity, same category, same product family), each term in [0, 1], weights stored in versioned config, final score clipped to [0, 1]. Complaints are linked above a threshold and connected components (with a minimum of two complaints) become candidate incidents. A pure identifier join (A) fails exactly when identifiers are missing, which is the case the product must handle; text-only (B) cannot explain itself and mislinks similar-sounding unrelated defects; graph community detection (C) is harder to explain and tune. D is additive, so each link has an itemised explanation, and it degrades gracefully: with no identifiers it still works from text and time, with lower confidence. Risks: threshold tuning and false merges; mitigation: split/merge controls, labelled evaluation (section 11), watch-link tier below the threshold. **Revisit** if incident-correlation F1 on labelled scenarios stays under 0.8 after tuning (then fit weights by logistic regression on reviewer decisions, keeping the additive form).

**D3b. Online versus batch.**

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Batch only (nightly) | 3 | 4 | 5 | 5 | 5 | 3 | 4.08 |
| B. Online only, per complaint | 4 | 4 | 4 | 3 | 4 | 4 | 3.85 |
| C. Online assignment + nightly reconciliation | 5 | 5 | 3 | 3 | 4 | 5 | **4.24** |

**Pick: C.** Online scoring gives alerts within seconds; a nightly job catches links that become visible only when later data arrives (late delivery records, corrected batch numbers) and never overrides manual decisions. **Revisit** if reconciliation changes more than 10% of assignments (then raise online window or thresholds).

### D4. Novelty and anomaly detection

**Context.** The product must say "this is unfamiliar" and "the rate has risen", with few false alarms.

Options: A Isolation Forest on tabular features; B embedding-distance outlier (distance to the k nearest historical complaints); C statistical process control on normalised complaint rates (control charts, CUSUM); D space-time scan statistics over batch, line and time; E combination of B (symptom novelty) and C (rate anomaly).

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Isolation Forest | 3 | 3 | 4 | 4 | 5 | 3 | 3.56 |
| B. Embedding-distance outlier | 4 | 4 | 4 | 4 | 5 | 4 | 4.12 |
| C. SPC / CUSUM on rates | 5 | 5 | 4 | 4 | 5 | 3 | 4.46 |
| D. Scan statistics | 5 | 4 | 3 | 2 | 4 | 4 | 3.78 |
| E. B + C combined (two separate signals) | 5 | 5 | 4 | 4 | 5 | 4 | **4.57** |

**Pick: E.** The two signals answer different questions: B says "this wording and meaning is unlike anything in 19 years" (the new-issue case, FR-024); C says "complaints for this product and category are arriving faster than expected after normalising by units shipped" (FR-025). Both are explainable (nearest neighbours and distance; chart with limits) and cheap because embeddings exist. Isolation Forest is deferred to process-parameter data in the pilot, where tabular features exist. Scan statistics are the strongest tool for localised batch clusters but cost more to explain and implement; they come after the MVP. Risks: false novelty from short or garbled text; mitigation: minimum text length and a threshold set from the historical distance distribution (for example above the 99th percentile) and review of flagged items. **Revisit** if the novelty flag precision on labelled scenarios is under 0.6, or if batch-local clusters are missed by C (then add D).

### D5. Traceability model

**Context.** Forward and backward genealogy across product, run, lot, supplier, delivery and customer, with confirmed/potential/unverified status. Depth is small (about 4 to 7 hops), and the data is tabular.

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Relational edge tables + recursive CTEs in PostgreSQL | 5 | 5 | 5 | 5 | 5 | 3 | **4.78** |
| B. Graph database (Neo4j) | 4 | 4 | 2 | 2 | 2 | 5 | 3.23 |
| C. In-memory graph (NetworkX) built from SQL on demand | 4 | 4 | 4 | 3 | 5 | 3 | 3.86 |
| D. Precomputed closure table | 4 | 4 | 3 | 3 | 4 | 4 | 3.68 |

**Pick: A.** The proposal itself says a graph database is optional; at this depth, recursive CTEs with indexes meet the 2 s target in NFR-003, remain transactionally consistent with the rest of the data, and stay auditable (the SQL is the explanation). NetworkX is used only to render relationship views in phase 2 (not for answers). **Revisit** if p95 traversal exceeds 2 s at the real data size or hop count exceeds 10.

**D5b. Granularity: batch versus serial.**

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Batch only | 3 | 4 | 5 | 5 | 5 | 2 | 3.97 |
| B. Serial required everywhere | 3 | 3 | 2 | 3 | 3 | 5 | 3.05 |
| C. Batch mandatory, serial or serial-range optional | 5 | 5 | 4 | 4 | 4 | 5 | **4.56** |

**Pick: C.** Batch is available for most products and is the minimum for containment; serial ranges narrow the scope (scenario 2) where the company records them, without making missing serials a blocker. **Revisit** if over 50% of products carry serials (then make serial first-class in the UI).

### D6. Agent orchestration versus a deterministic check engine

**Context.** The proposal uses seven LLM agents on LangGraph. The product's central requirement is a trustworthy series of checks to find why an issue occurred, with evidence, in a regulated, audit-sensitive environment, built by a small team. The honest question is whether agents are justified at all.

Options: A LangGraph multi-agent system as proposed; B fully autonomous multi-agent with free tool use; C hand-written workflow with LLM calls as steps (LLM chooses what to check next); D deterministic **investigation check engine** (FMEA, 5-Why and Ishikawa-style check library with applicability rules, plan generation, evidence tracking) with the LLM used only for drafting, summarising and retrieval assistance.

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. LangGraph, seven agents | 3 | 2 | 2 | 2 | 3 | 4 | 2.59 |
| B. Fully autonomous multi-agent | 1 | 1 | 2 | 1 | 3 | 4 | 1.74 |
| C. Workflow with LLM deciding next checks | 4 | 4 | 4 | 4 | 4 | 4 | 4.00 |
| D. Deterministic check engine + LLM for drafting only | 5 | 5 | 5 | 4 | 5 | 3 | **4.63** |

**Pick: D. Agents are not justified for the MVP or pilot.** Reasons: (1) the investigative domains are known and finite (materials, equipment, process, environment, people, packaging, storage/transport, supplier change control); a curated library covers them and is testable without an LLM; (2) an LLM-chosen path is not reproducible, so it fails NFR-015 and is harder to audit; (3) the real bottleneck is access to evidence records, which no agent can invent; (4) fewer moving parts for a small team; (5) the LLM's genuine strengths (summarising, drafting a customer message, rewording a check for a given product) are retained as bounded assistive steps. Retrieval is a function call, not an "agent". Risks: a static library misses a novel failure path; mitigation: the library includes generic "unknown cause" checks, investigators can add free-form hypotheses and ad hoc checks at any time, and closure feeds new checks back (FR-048). **Revisit** if, after the pilot, more than 30% of incidents close with a cause that had no matching library check, or if investigators ask for automated evidence gathering across more than 3 source systems (then add a tool-using assistant, still constrained to read-only tools and requiring human approval for any write).

---
### D7. LLM hosting and guardrails

**Context.** Complaints contain customer data and possibly confidential production details. The LLM is used for summaries, check rewording, and drafting customer messages. It must never be the source of a fact.

Options: A cloud API; B self-hosted open model (for example a 7B to 14B instruction model through Ollama or vLLM); C pluggable provider, local by default, cloud allowed only on redacted text when an admin enables it, and the whole product works with the LLM disabled; D no LLM at all (templates only).

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Cloud API | 3 | 2 | 5 | 5 | 4 | 5 | 3.78 |
| B. Self-hosted open model only | 4 | 5 | 3 | 3 | 3 | 3 | 3.65 |
| C. Pluggable, local-first, optional | 5 | 5 | 4 | 3 | 3 | 4 | **4.18** |
| D. No LLM (templates only) | 5 | 5 | 2 | 5 | 5 | 1 | 4.05 |

**Pick: C.** The margin over D is small and is stated honestly: templates alone already satisfy every Must requirement, and the design requires that every feature degrades to templates when the LLM is off or down (NFR-007). The LLM adds readability for drafts and summaries, which matters in a demo and for customer-facing tone. A gateway module owns all LLM calls: it redacts PII (names, emails, phone numbers, addresses) before any external call, logs prompt and output hashes to the audit log, enforces a token and cost budget, and applies the guardrails in section 13.4. **Revisit** if local model quality is judged unusable by CSAs in the pilot (then permit cloud with redaction under a data-processing agreement) or if ABT-CPD forbids any LLM (D then becomes the pick with no design change).

### D8. Embedding model

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Cloud embedding API | 3 | 2 | 5 | 5 | 3 | 5 | 3.66 |
| B. bge-small-en-v1.5 (local, 384 dimensions) | 4 | 5 | 5 | 5 | 5 | 3 | **4.53** |
| C. Multilingual local model (bge-m3 or multilingual-e5, about 1024 dimensions) | 4 | 5 | 4 | 4 | 4 | 5 | 4.31 |
| D. Fine-tuned domain model | 4 | 5 | 1 | 2 | 3 | 5 | 3.38 |

**Pick: B**, assuming English complaint text (assumption A5). It runs on CPU, keeps data on the machine, and gives fast indexing (NFR-004). The embedding model name and version are stored on every vector; changing models triggers a re-embed job and a parallel index so rollback is possible. **Revisit** when non-English complaints exceed 10% or when recall@10 on the labelled similar-complaint set is under 0.8, then move to C.

### D9. Risk scoring

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Configurable weighted additive score with anchored scales | 5 | 5 | 5 | 5 | 5 | 3 | **4.78** |
| B. Learned model (gradient boosting on incident outcomes) | 2 | 3 | 2 | 3 | 4 | 4 | 2.81 |
| C. Bayesian network | 3 | 3 | 2 | 2 | 4 | 4 | 2.91 |
| D. FMEA-style RPN (severity × occurrence × detection) | 4 | 5 | 4 | 4 | 5 | 2 | 4.10 |

**Pick: A**, borrowing FMEA's anchored severity scale for the severity term. It follows the proposal's formula, with one change: uncertainty is shown separately and not added into the sum (section 10). There is no labelled history of incident outcomes to train B or C, and an unexplained number would not be accepted by quality managers. **Revisit** after the pilot has at least 100 closed incidents with reviewer-rated priority (then fit weights by ordinal regression and compare with configured weights).

### D10. Predictive model scope

**Context.** Problem item 6 requires predicting potential complaint categories and risk. The reframing says this is secondary. "No predictive model" is ineligible because it violates item 6, and is shown only for reference.

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. None (ineligible: violates problem item 6) | 5 | 5 | 5 | 5 | 5 | 1 | 4.56 |
| B. Product × category monthly risk (Poisson/negative-binomial count model or gradient boosting), compared against a seasonal-naive baseline | 4 | 4 | 3 | 4 | 4 | 4 | **3.83** |
| C. Per-batch complaint probability from process parameters | 3 | 3 | 2 | 2 | 3 | 5 | 2.90 |
| D. Survival or sequence models | 2 | 3 | 1 | 1 | 3 | 4 | 2.22 |

**Pick: B**, limited to a monthly product-category view with an uncertainty interval, trained on a time-based split, and always displayed next to the baseline. It is a SHOULD feature (FR-077) delivered after the incident pillars. C needs batch-level process data that may not exist and is deferred until FR-003 shows at least 2,000 batches with process parameters and at least 100 batches with complaints. If B does not beat the baseline, the UI says so and the feature shows the baseline only. **Revisit** after the first quarterly evaluation (section 11.4).

### D11. Recurring-risk checklist generation

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Manually curated checklists by QA | 5 | 5 | 2 | 4 | 3 | 1 | 3.66 |
| B. Rule/template-driven from chronic problems and verified root causes, QM-approved | 5 | 5 | 4 | 4 | 5 | 3 | **4.46** |
| C. LLM-generated free text | 2 | 2 | 4 | 3 | 3 | 4 | 2.83 |
| D. Association-rule mining over root causes | 3 | 4 | 3 | 3 | 5 | 4 | 3.55 |

**Pick: B.** For each line and product, rank known failure modes by (recent complaint count, chronicity, severity, verified-cause confirmation), pull the matching checks from the check library, and cite the source incidents. QM approves each published checklist, and PS completion is recorded. This delivers the user's "list of guidelines to check from time to time" with no model risk. The LLM may reword item text for readability but cannot add items. **Revisit** if checklist items are ignored in over 50% of cases (a signal to reduce length by risk cut-off).

### D12. Customer remedy engine

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Declarative policy rules with approval tiers; LLM drafts text only | 5 | 5 | 4 | 4 | 5 | 3 | **4.46** |
| B. LLM decides remedy | 1 | 1 | 4 | 3 | 3 | 5 | 2.49 |
| C. Fully manual | 4 | 5 | 1 | 5 | 5 | 1 | 3.63 |
| D. Rules plus ML abuse score that can block | 4 | 4 | 2 | 2 | 4 | 5 | 3.47 |

**Pick: A**, with Valve-style principles (section 9.1). Abuse and fraud heuristics are **flags for the approver**, never automatic denials, so a good-faith customer is not punished by a heuristic (this is the deliberate trust-first trade-off against D). **Revisit** if the pilot shows over 5% of tier 1 remedies are later judged abusive (then tighten thresholds, still with human decision).

**D12b. Policy representation.**

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Versioned YAML evaluated by a small in-house evaluator | 5 | 5 | 5 | 5 | 5 | 3 | **4.78** |
| B. Open Policy Agent (Rego) | 5 | 5 | 2 | 2 | 3 | 3 | 3.58 |
| C. Constants in Python code | 3 | 4 | 5 | 5 | 5 | 3 | 4.08 |
| D. Third-party rules-engine library | 4 | 4 | 4 | 4 | 4 | 3 | 3.89 |

**Pick: A.** Business owners can read and review YAML; the evaluator is a few hundred lines, fully unit-tested; every decision stores rule ID and policy version. **Revisit** if rules exceed about 100 or need cross-service reuse (then OPA).

### D13. Notification and alerting channel

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. In-app only | 4 | 4 | 5 | 5 | 5 | 2 | 4.22 |
| B. In-app + email, behind a channel interface | 5 | 5 | 4 | 4 | 4 | 3 | **4.34** |
| C. In-app + Teams/Slack webhook | 4 | 5 | 4 | 4 | 4 | 4 | 4.20 |
| D. SMS or WhatsApp | 4 | 5 | 2 | 3 | 2 | 3 | 3.36 |

**Pick: B.** Email is universal, auditable and works on-premises with the company's SMTP server; in-app via server-sent events covers the live dashboard. A channel interface allows Teams or Slack adapters later. **Revisit** when ABT-CPD confirms its chat platform (then add C as an adapter).

### D14. Application stack

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. FastAPI + React (TypeScript) | 5 | 5 | 3 | 3 | 4 | 5 | **4.24** |
| B. Streamlit only | 3 | 3 | 5 | 5 | 5 | 3 | 3.88 |
| C. Power BI + thin backend for actions | 3 | 3 | 3 | 3 | 2 | 4 | 2.99 |
| D. FastAPI + server-rendered pages (Jinja/HTMX) + Plotly | 4 | 5 | 4 | 4 | 5 | 3 | 4.21 |

**Pick: A**, narrowly over D (0.03 apart, within the noise of these scores). The deciding factor is interaction richness that the workflow needs: approval queues, evidence linking, split/merge of incidents, live updates, and a relationship view. Streamlit lacks fine-grained RBAC and approval UX. If the team has no React experience, D is the accepted fallback with the same API, which is why the API is specified before the UI. **Revisit** at the end of week 1 of MVP: if the incident command centre is not interactive by then, switch to D.

### D15. BI strategy

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Power BI only | 3 | 3 | 4 | 4 | 3 | 4 | 3.43 |
| B. Custom dashboards only | 4 | 5 | 3 | 4 | 5 | 3 | 4.04 |
| C. Custom dashboards primary + read-only reporting views for Power BI | 5 | 5 | 3 | 3 | 4 | 4 | **4.13** |
| D. Power BI Embedded inside the app | 3 | 4 | 2 | 2 | 1 | 4 | 2.75 |

**Pick: C.** Incident, approval and investigation screens need actions that a BI tool cannot provide; management still gets Power BI self-service on stable, PII-free views (FR-095). Embedded licensing (D) adds cost and a second auth path. **Revisit** if ABT-CPD has an enterprise Power BI standard that management insists on for executive reports.

### D16. Deployment

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. docker-compose on a single VM or on-prem server | 4 | 5 | 5 | 5 | 5 | 3 | **4.53** |
| B. Cloud-managed services (managed Postgres, container service) | 4 | 4 | 4 | 3 | 2 | 4 | 3.61 |
| C. Kubernetes | 4 | 4 | 1 | 1 | 1 | 4 | 2.68 |

**Pick: A**, sized at 8 vCPU, 32 GB RAM, 500 GB SSD for the pilot, with nightly backups. It satisfies data residency for on-prem sensitivity and the NFR targets at reference load. Images are built so a later move to B or C needs no code change. **Revisit** at over 200 concurrent users, a high-availability requirement above 99.5%, or a corporate mandate for managed services.

### D17. Continuous learning and MLOps

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Scheduled and drift-triggered retraining, time-based holdout, champion/challenger, human-approved promotion | 5 | 5 | 4 | 4 | 4 | 4 | **4.45** |
| B. Automatic nightly retrain and auto-promote | 2 | 1 | 3 | 2 | 3 | 5 | 2.42 |
| C. Frozen models, rules only | 4 | 5 | 5 | 5 | 5 | 1 | 4.31 |
| D. Online incremental learning per complaint | 2 | 2 | 2 | 2 | 4 | 5 | 2.57 |

**Pick: A.** Cadence: classifier retrain quarterly or when drift (PSI above 0.2 on the label mix or embedding statistics) or a macro-F1 drop of more than 0.05 on the rolling review sample is detected. A candidate model is evaluated on a time-based holdout against the champion; QM and DA promote or reject it. Human corrections (FR-104) form the training feed. Rule weights for correlation are refitted from reviewer decisions only on request. C is a close second and is the automatic fallback if retraining is paused. **Revisit** if reviewer correction rates exceed 20% for two quarters.

### D18. Resolving a missing batch number

| Option | Cor | Hum | Time | Simp | Cost | Acc | Total |
|---|---|---|---|---|---|---|---|
| A. Automatically assign the top-scoring candidate | 1 | 1 | 5 | 5 | 5 | 4 | 3.09 |
| B. Rank candidates and require human confirmation | 5 | 5 | 4 | 4 | 5 | 4 | **4.57** |
| C. Leave unlinked | 3 | 4 | 5 | 5 | 5 | 1 | 3.86 |

**Pick: B**, per the proposal and FR-033. A false confirmed batch would send containment and compensation to the wrong place and corrupt the genealogy, which is the worst failure mode in this product; leaving a complaint unlinked loses the ability to scope. **Revisit** never for auto-assignment of confirmed status; revisit only the candidate scoring weights.

### 7.19 Decision summary

| # | Decision | Pick |
|---|---|---|
| D1 | Datastore | PostgreSQL 16 + pgvector |
| D2 | Classification | Hybrid rules + embedding classifier, multi-label, review queue |
| D3 | Correlation | Hybrid additive scorer, online + nightly reconciliation |
| D4 | Novelty/anomaly | Embedding-distance novelty + SPC/CUSUM rate signal |
| D5 | Traceability | Recursive SQL; batch mandatory, serial optional |
| D6 | Orchestration | Deterministic check engine; no agents; LLM for drafting |
| D7 | LLM hosting | Pluggable, local-first, optional |
| D8 | Embeddings | bge-small-en-v1.5 |
| D9 | Risk scoring | Configurable weighted additive score |
| D10 | Prediction scope | Product × category monthly, vs baseline |
| D11 | Checklists | Template-driven from history, QM-approved |
| D12 | Remedies | YAML policy rules, approval tiers, flags not denials |
| D13 | Alerts | In-app + email |
| D14 | App stack | FastAPI + React |
| D15 | BI | Custom dashboards + Power BI-ready views |
| D16 | Deployment | docker-compose, single VM |
| D17 | MLOps | Scheduled and drift-triggered, human-promoted |
| D18 | Missing batch | Ranked candidates, human confirmation |

### 7.20 Sensitivity check

The most contestable picks are D7 (0.13 over no-LLM), D14 (0.03 over server-rendered), and D6 versus C (0.63). Recomputed with time-to-demo raised to 30 (Cor 20, Hum 12, others unchanged): D14 shifts to the server-rendered option (4.13 vs 3.98), D6 stays deterministic (4.63 vs 4.00), D7 stays pluggable (4.05 vs 3.66). Recomputed with cost raised to 25 (Cor 20, Hum 15, Time 15, Simp 15, Acc 10): D7 shifts to no-LLM (4.15 vs 3.95). Both shifts keep the product working, because the design isolates those choices behind interfaces.

---
## 8. Investigation check engine design

### 8.1 Purpose and principle

When a candidate incident is confirmed, the engine produces an **ordered check plan**: a list of specific, answerable checks, each with an owner role, the evidence needed, and the reason it was proposed. The engine is deterministic (D6). The same incident data and library version produce the same plan. People supply answers; the system never invents a result.

### 8.2 Check library

A check template has: ID, domain, title, applicability rule, owner role, evidence required, expected result or acceptance range, typical time to complete, source (for example "standard", "from incident INC-0042"), version, status (active or retired), and effectiveness record (how often the check found a verified cause).

Domains and example checks (seed library of about 60 checks for the MVP, authored with ABT-CPD QA):

| Domain | Example checks |
|---|---|
| Materials | Compare raw-material lot certificates for all lots in scope; run incoming-inspection retest on retained samples; check for new or unusual material lots in the run |
| Equipment | Maintenance and calibration records for the line in the time window; last changeover and cleaning verification; sieve, magnet or filter integrity (contamination) |
| Process parameters | Pull parameter logs (temperature, mixing time, torque, fill weight) for the run; compare with spec limits and with the previous 10 runs; check for drift or excursions |
| Environment | Temperature, humidity and pest-control logs for the area and period; sanitation records |
| People and shift | Which shift and operators ran the affected runs; training and procedure changes; deviation from the standard operating procedure |
| Packaging | Packaging material lot and supplier; seal integrity and labelling checks; pack-line settings |
| Storage and transport | Warehouse and transit conditions between dispatch and delivery; shelf-life and age at complaint |
| Supplier change control | Any supplier process, ingredient, site or chemical change notices; supplier audit status; whether incoming inspection covers the changed attribute |
| Cross-cutting | Same defect in retained samples; other products on the same line or from the same supplier; related complaints not yet in the incident |

### 8.3 Plan generation algorithm

1. **Inputs**: incident symptoms (category labels), product and family, scope entities (batches, runs, lines, lots, suppliers) with impact status, data availability flags (is there process data for this run? test results? change-control notes?), and prior verified incidents.
2. **Select**: apply each template's applicability rule (a small declarative expression over those inputs) to get the candidate checks.
3. **Score and order**: priority = 0.4·symptom_relevance + 0.25·scope_proximity + 0.2·historical_yield (how often the check led to a verified cause for similar symptoms) + 0.15·low_effort, each in [0, 1]. Ties break by domain order: materials, supplier change control, equipment, process, packaging, people, environment, storage and transport. For novel incidents (FR-024), a "broad sweep" set is prepended: checks that would split hypotheses cheaply, such as "do the affected batches share any upstream entity?"
4. **Discriminating checks**: after the first evidence arrives, recompute the order so that checks which distinguish the leading hypotheses move up (FR-045).
5. **Output**: the plan, each check with a "why proposed" sentence generated from the rule that selected it (not from an LLM).
6. **Gaps**: for each check whose data source is missing, create a data request task naming the owner and the record needed.

### 8.4 Hypotheses and evidence

| Object | Fields | Rules |
|---|---|---|
| Hypothesis | statement, domain, state, created_by, linked checks | States: Proposed, Under test, Supported, Refuted, Verified |
| Evidence | description, source record reference (table and ID, document, lab report number), observed value, observed at, entered by, reviewed by | Must have a source reference to count as verified evidence |
| Evidence link | hypothesis, evidence, direction (supports, contradicts), weight (low, medium, high), note | Contradicting evidence is shown with equal prominence |

Evidence score for ranking (FR-045): sum of weights for supporting evidence (low 1, medium 2, high 3) minus the same for contradicting evidence, plus a prior from historical yield, with each term visible. A **hypothesis** is the system's or an investigator's claim; **verified** is a state only a QM can set after confirming that at least one high-weight, source-referenced, independent evidence item supports it and no unresolved high-weight contradiction exists. A cause recorded without that is stored as "proposed cause" and cannot close the incident (FR-047).

### 8.5 Findings update the library

On closure with a verified cause, the engine runs a **library review**: (a) increase the yield of the checks that found the cause; (b) if no existing check matched the cause, propose a new check template pre-filled from the incident (for example "incoming residue test on lots from supplier S after a change notice"); (c) if a check consistently yields nothing for a symptom type (over 20 uses), propose lowering its priority. All proposals go to the QM approval queue (FR-048); nothing changes silently.

### 8.6 Containment and novel incidents

Containment recommendations (hold stock, extra testing, supplier notice) are drafted from the scope and presented as approval tasks. They are recommendations only. For a novel incident, the plan begins with the broad sweep and weights "shared upstream entity" checks high, which is how the engine locates the supplier lot in scenario 1 before anyone has named a cause.

### 8.7 Failure handling for the engine

| Failure | Recoverable | Behaviour |
|---|---|---|
| No applicable template | Yes | Plan contains only cross-cutting checks plus a banner "No library match; add checks manually"; warning log |
| Applicability rule error in a template | Yes | Template skipped for this plan, rule error recorded on the template and shown to the QM; error log |
| Data source flag unavailable | Yes | Check kept, marked "data not available", data request created |
| Concurrent edits to a plan | Yes | Optimistic concurrency; second writer receives 409 with the current version |
| LLM summary fails or violates citation rule | Yes | Summary omitted; the structured view remains; info log |

---

## 9. Customer resolution design

### 9.1 Principles (modelled on best-in-class service such as Valve/Steam)

| Principle | What it means in ZeroTrace |
|---|---|
| Proactive | If a customer is in the scope of an incident with confirmed or potential impact, the system proposes outreach before they complain again |
| Low friction | The customer does not have to prove the defect for tier 1 remedies; one reply to accept; no repeated information requests |
| Generous by default | Below a value threshold the default is to say yes (replacement or refund) |
| Trust first | Abuse flags inform a human; they do not deny. Repeat customers are not penalised by default |
| Transparent | Plain-language updates: what we know, what we do not know, what happens next, and when the next update is due |
| Speed | Acknowledge fast; remedy offered while the cause is still unknown |
| Accountable | A named owner for each resolution, and a record of every promise |

Guard rails: the system recommends and drafts. A human with the right authority approves every remedy and every message. The system never promises compensation, never declares a product safe, and never sends a draft by itself (FR-052, FR-053, FR-054).

### 9.2 Remedy tiers (defaults; values to be set by ABT-CPD)

| Tier | Typical remedy | Value cap (per complaint, default) | Approver |
|---|---|---|---|
| 0 | Acknowledgement and information only | none | CSA |
| 1 | Replacement or refund for affected units, apology | ≤ 100 currency units or ≤ 2 units | CSA |
| 2 | Higher-value replacement or refund, credit note, expedited shipping, extra goodwill item | ≤ 1,000 | Customer service lead or QM |
| 3 | Large claims, consequential-loss claims, contractual penalties, recall-related remedies | > 1,000 | Commercial authority with QM |
| S | Any safety-critical complaint (illness, injury, allergen, harmful foreign body, regulatory notification) | n/a | QM immediately; remedy and wording only after QM review; legal/regulatory contact per company procedure |

### 9.3 Policy rule examples (declarative, versioned)

| Rule ID | Condition | Outcome |
|---|---|---|
| R-001 | safety_flag is true | Tier S; block drafts; create urgent QM task |
| R-010 | Complaint's batch is confirmed in an open incident with confirmed impact; value ≤ tier 1 cap | Tier 1 proposal: replacement or refund (customer's choice); no proof requested |
| R-011 | Batch impact is potential or unverified; value ≤ tier 1 cap | Tier 1 proposal with wording that does not assert cause |
| R-020 | Value in tier 2 range, or quantity above 2 units | Tier 2; approver customer service lead |
| R-030 | Customer has 3 or more claims in the last 90 days | Flag "repeat claimant" shown to approver; tier unchanged |
| R-031 | Claimed value exceeds the delivery record value for that batch | Flag "value mismatch"; tier unchanged; approver sees both |
| R-040 | Incident in scope but customer has not complained | Proactive outreach draft (tier 0 or 1 per product value); status "proactive" |
| R-050 | Complaint in an incident with unknown cause and customer asks for an update | Interim update draft with next-update date |
| R-060 | Incident reaches CauseVerified | Closure update draft for every customer in scope |

Each proposal stores rule ID, policy version, inputs, flags and the approver.

### 9.4 Service levels (defaults)

| Step | Target | Alert |
|---|---|---|
| Acknowledge a complaint | ≤ 4 business hours (safety-critical: ≤ 1 hour) | 75% elapsed to team lead; breach to QM |
| Remedy proposal ready | ≤ 1 business day from complaint (tier 1) | |
| Remedy offered to customer after approval | ≤ 4 business hours | |
| Interim update to customers in an open incident | At least every 3 business days, or on any material change | Overdue alert |
| Fulfilment (dispatch or refund initiated) | ≤ 3 business days after acceptance | |

### 9.5 Communication, status and closure

- **Templates** (acknowledgement, interim update, remedy offer, closure, apology for delay) in a managed library, with placeholders filled from verified fields only. Optionally reworded by the LLM gateway; the facts and numbers in the draft are locked and checked against the template inputs after rewording (section 13.4).
- A draft is shown to the approver with the changes highlighted; send is a human action recorded in the audit log. In the MVP, "send" produces an email to a test mailbox or an export; integration with the live CRM is a pilot task.
- Status path per resolution: Proposed → Approved → Offered → Accepted → Fulfilled → Closed; or Declined, Closed. Reopen on negative response (FR-059).
- **Closure rule**: an incident closes only when each resolution is Closed or waived by an authorised person with a recorded reason (state diagram in 6.3).

### 9.6 Failure handling

| Failure | Recoverable | Behaviour |
|---|---|---|
| Policy file invalid | No (config) | Refuse to load; keep the last valid version; error log and admin alert; remedy proposals continue on the previous version |
| No rule matches | Yes | Default to Tier 0 plus a "manual review" task; warn log |
| Approver lacks authority | Yes | 403 with the required role; no state change |
| Email send fails | Yes | Retry 3 times with backoff, then mark "send failed" and alert the CSA; the draft is preserved |
| Customer record missing contact details | Yes | Task for CSA to obtain contact; resolution stays Proposed |

---

## 10. Risk scoring specification

### 10.1 Formula

Incident risk **Risk = 100 · ( wS·S + wE·E + wR·Rc + wT·T + wA·A )**, with all factors in [0, 1] and weights summing to 1. This follows the proposal's formula with two changes: the evidence-strength term A replaces the uncertainty term inside the sum, and **Uncertainty U is reported separately**.

| Factor | Definition | Normalisation | Default weight |
|---|---|---|---|
| S Severity | Highest severity class among linked complaints (lookup) | Cosmetic 0.15, Functional minor 0.40, Functional major 0.65, Contamination or foreign matter 0.85, Safety-related 1.00 | 0.30 |
| E Exposure | Units potentially exposed (confirmed units plus 0.5 × potential units plus 0.25 × unverified units) | min(1, ln(1 + units) / ln(1 + E_ref)), E_ref default 50,000 units | 0.25 |
| Rc Recurrence | Count n of similar complaints or incidents on the same product or line scope in the past 24 months | 1 − exp(−n / 3) | 0.15 |
| T Trend | Rate-anomaly signal for the scope (CUSUM statistic divided by decision limit h) or 0 if no baseline | clip(statistic / h, 0, 1) | 0.15 |
| A Evidence strength | Incident correlation score (mean of the link scores, weighted by complaint count) | already in [0, 1] | 0.15 |

For a single complaint not yet in an incident, S, Rc, T apply to its scope and E uses the candidate batches; A = 0.

**Bands:** Critical ≥ 75, High 50 to 74, Medium 25 to 49, Low below 25. **Overrides:** any safety-flagged complaint forces the band to Critical regardless of score; an override reason is displayed.

### 10.2 Uncertainty (shown separately)

U = 0.35·missing_batch_share + 0.20·unresolved_trace_links_share + 0.20·(1 − mean DQ) + 0.15·missing_test_data_share + 0.10·unverified_exposure_share, each term in [0, 1], where `missing_batch_share` is the share of incident complaints without a confirmed batch, and `unverified_exposure_share` is the share of exposed units whose impact status is unverified. U is shown as a number, a label (Low below 0.25, Medium 0.25 to 0.5, High above 0.5), and the list of contributing gaps.

**How U is used:** it never reduces Risk. The queue sort key is **Risk + 10·U** (so an incident with big unknowns is not buried below a well-understood one of equal score), and the display shows Risk and U in separate fields. Missing data therefore never reads as safety.

### 10.3 Product, line and supplier risk (for the ranking in FR-074)

The same formula applied to rolling 12-month data with: S = highest severity class seen, E = share of total shipped units in the scope, Rc as above, T = anomaly signal, A replaced by the share of complaints with a verified or high-confidence link. Reported with sample size; entities with fewer than 3 complaints are marked "low support".

### 10.4 Configuration and governance

- Weights, scales, E_ref, band cut-offs and U weights live in a versioned config edited only by QM (FR-082). A change requires a reason and takes effect on new calculations; stored scores keep their version.
- The default weights are a starting assumption and must be validated: back-test on scenario data and on 20 to 30 past real incidents ranked by the quality manager (section 11.5). The formula is a prioritisation aid and not a validated industrial risk model.
- Unit tests fix input vectors and expected outputs (FR-080). A worked example: S = 0.85, E = 0.55, Rc = 0.40, T = 0.30, A = 0.70 gives 100 × (0.30×0.85 + 0.25×0.55 + 0.15×0.40 + 0.15×0.30 + 0.15×0.70) = 100 × (0.255 + 0.1375 + 0.06 + 0.045 + 0.105) = 60.25, band High; with U = 0.6 the sort key is 66.25.

---
## 11. ML and analytics evaluation plan

### 11.1 Principles

- **Time-based splits only.** Train on the earliest period, validate on the next, test on the most recent (default: train on years 1 to 15, validate year 16 to 17, test years 18 to 19; for the synthetic dataset use the same proportions). Random splits leak future information and are not used for headline numbers.
- **Per-class reporting.** Precision, recall and F1 per category and macro-averages; micro-averages shown but not used as the target; support counts always shown. Categories with fewer than 20 test examples are reported as "low support" without a pass/fail.
- **Baselines first.** Every model is compared with a simple baseline (majority class, keyword rules, seasonal-naive).
- **Human-reviewed gold sets**: a 500-complaint gold set for classification (two reviewers, agreement measured with Cohen's kappa; below 0.6 triggers taxonomy revision), and a labelled-incident set for correlation.
- **Leakage checks**: no feature derived from the root-cause or corrective-action fields is used to predict the complaint category.

### 11.2 Classification

| Metric | Target (synthetic) | Target (real, confirmed after baseline) |
|---|---|---|
| Macro-F1, top-level categories | ≥ 0.85 | ≥ 0.70 |
| Recall on safety-flag complaints (rules plus model) | ≥ 0.98 | ≥ 0.95 |
| Share of complaints sent to review | ≤ 25% | ≤ 30% |
| Calibration (expected calibration error) | ≤ 0.08 | ≤ 0.10 |

### 11.3 Incident correlation and novelty

Evaluation uses labelled clusters: synthetic scenarios with known ground-truth incidents embedded in background noise, plus any historical incidents ABT-CPD can label.

| Metric | Definition | Target |
|---|---|---|
| Pairwise precision | Of complaint pairs linked by the system, share that are in the same true incident | ≥ 0.85 |
| Pairwise recall | Of true same-incident pairs, share linked | ≥ 0.80 |
| Cluster purity and completeness | Standard purity; share of true incident members in the largest matching system cluster | ≥ 0.85, ≥ 0.80 |
| Time-to-detect | Complaints required before a candidate incident is created | ≤ 2nd to 4th related complaint (scenario 1: by complaint 4) |
| Ablation | F1 with identifiers removed (simulates missing batch), with text removed, with time removed | Reported; with identifiers removed, F1 ≥ 0.60 |
| Novelty flag precision and recall | On held-out "unseen category" scenarios | Precision ≥ 0.60, recall ≥ 0.80 |
| Rate-anomaly signal | Detection delay and false-alarm rate on injected rate rises | ≤ 7 days; ≤ 1 false alarm per 100 product-category-weeks |

### 11.4 Prediction and risk

- **Predictive model (FR-077)**: forecast monthly complaint counts per product-category; compare with a seasonal-naive baseline using mean absolute scaled error (MASE) and, for the probability-of-any-complaint output, the Brier score and calibration plot. Requirement: MASE at least 10% lower than baseline on the test years and a calibration slope between 0.8 and 1.2; otherwise the model is shown as "not better than baseline". Rolling-origin evaluation with at least 12 folds.
- **Risk score**: rank correlation (Spearman) between the system's incident ranking and quality managers' ranking of 20 to 30 incidents, target ≥ 0.6; sensitivity analysis varying each weight by ±50% and reporting rank changes.
- **Recommendations (FR-078)**: reviewer rating of usefulness on a 1 to 5 scale for a sample of 50 recommendations; target mean ≥ 3.5, and 100% carry a source.

### 11.5 Synthetic data plan (summary; full spec in section 14)

Real data may not be available at hackathon time. A generator produces 19 years of plausible history with known seeds, controlled label noise, missing identifiers at configurable rates, and injected ground-truth incidents. The generator's seed and parameters are stored with every dataset so results are reproducible. Synthetic results prove the mechanics and regressions; they are not evidence of real-world accuracy. The pilot repeats section 11 on real data before any claim is made.

### 11.6 Regression and monitoring

All metrics above run as an automated test suite on the synthetic data in CI (thresholds as release gates for Must features) and as scheduled jobs on production data (drift report, review-queue rate, acceptance rate of suggested labels, link split/merge rate).

---

## 12. KPI definitions

Targets are set after a baseline period of at least 3 months; defaults are illustrative. Where the problem statement asks for "KPIs towards Zero Customer Complaints", the north-star is the **normalised complaint rate**, with leading indicators for speed and learning.

| ID | KPI | Formula | Direction | Notes |
|---|---|---|---|---|
| K1 | **Complaint rate per million units** | complaints in period ÷ units shipped in period × 1,000,000 | Down | Primary. Computed per product, line, customer segment. When units shipped are unavailable it is reported as "not normalisable", not as zero |
| K2 | Complaint rate per 1,000 deliveries | complaints ÷ delivery lines × 1,000 | Down | Alternative denominator |
| K3 | Repeat-complaint rate | complaints with a prior similar complaint (same product, category and line) within 12 months ÷ all complaints | Down | Chronic problems |
| K4 | Recurrence after action | CAPAs followed by a verified recurrence within 12 months ÷ CAPAs closed in the period | Down | |
| K5 | CAPA effectiveness rate | CAPAs meeting their effectiveness criteria ÷ CAPAs reviewed | Up | |
| K6 | Mean time to detect (MTTD) | mean(time incident created − time of 1st complaint in the incident) | Down | Median and p90 as well |
| K7 | Mean time to acknowledge (customer) | mean(acknowledged − received) | Down | SLA attainment as % within SLA |
| K8 | Mean time to remedy offer | mean(offered − received) | Down | SLA attainment |
| K9 | Mean time to contain | mean(containment approved − incident confirmed) | Down | |
| K10 | Mean time to verified root cause | mean(cause verified − incident confirmed) | Down | |
| K11 | Root-cause verification rate | incidents closed with verified cause ÷ incidents closed | Up | |
| K12 | Batch traceability coverage | complaints with confirmed batch ÷ complaints | Up | Also reported for "confirmed or candidate list" |
| K13 | Scope accuracy | for closed incidents: affected batches confirmed ÷ batches initially flagged confirmed or potential (precision), and confirmed batches not initially flagged ÷ confirmed batches (miss rate) | Precision up, miss down | |
| K14 | False incident rate | candidate incidents dismissed as unrelated ÷ candidate incidents | Down | |
| K15 | Customer satisfaction after resolution | share of positive responses ÷ responses | Up | |
| K16 | Remedy accuracy | remedies later judged abusive or erroneous ÷ remedies | Down | Guard for generosity |
| K17 | Data completeness | mean DQ score; share of complaints with product, date, batch | Up | |
| K18 | Checklist completion | checklist items completed on time ÷ items issued | Up | Pillar E |
| K19 | Time to first check completed | mean(first task done − incident confirmed) | Down | |

A reduction in raw complaint counts alone is not a success measure (reporting behaviour, volume and customer mix change). K1 and K3 are always shown with their denominators. Each KPI view lists numerator, denominator, period and data-quality caveats (FR-094).

---

## 13. Security, privacy, compliance, audit and AI safety

### 13.1 Access control

Role-based access with deny-by-default (NFR-009). Permission matrix (R read, W write, A approve, - none):

| Capability | QM | QI | PS | CSA | EXEC | DA |
|---|---|---|---|---|---|---|
| Complaints (view with PII) | R | R | R (line-scoped, PII masked) | R/W | - | R |
| Incident view | R/W | R/W | R (line-scoped) | R (customer-relevant) | R (summary) | - |
| Containment, cause verification, CAPA approval, close, waive | A | - | - | - | - | - |
| Hypotheses and evidence | R/W (verify) | R/W (propose) | W (evidence on own tasks) | - | - | - |
| Remedy tier 0 and 1 | A | - | - | A | - | - |
| Remedy tier 2 | A | - | - | propose | - | - |
| Remedy tier 3 | A with commercial authority | - | - | propose | - | - |
| Risk weights and policy | W (policy with commercial authority) | - | - | - | - | - |
| Import, mapping, taxonomy, users | - | - | - | - | - | W |
| Audit log | R | - | - | - | - | R |
| Dashboards and KPIs | R | R | R | R | R (no PII) | R |

Separation of duties: a person cannot approve their own proposal; the DA role has no approval rights.

### 13.2 Privacy and data minimisation

- Customer PII (name, contact, address) is held only in the customer table with column-level access; analytics, embeddings and reporting views use pseudonymous IDs.
- Complaint text may contain PII; a redaction step (pattern-based plus an NER pass) masks names, emails, phone numbers and addresses before text is embedded, sent to an LLM or exported. The original is retained under restricted access.
- Retention periods and erasure workflow (NFR-013). Data processing records and a privacy impact assessment are pilot prerequisites.
- No customer data leaves the deployment unless an admin enables a cloud LLM, and then only redacted text.

### 13.3 Security controls

TLS in transit; encryption at rest for the database volume and backups; hashed passwords (Argon2) or OIDC SSO; CSRF and input validation on all endpoints (Pydantic schemas with length and type limits); parameterised SQL only; rate limiting on authentication and ingestion; file upload checks (type, size limit 200 MB, virus scan hook); least-privilege database roles (the application cannot alter the audit table); dependency and container scanning in CI; secrets from environment or a vault.

### 13.4 AI safety guardrails

| Guardrail | Mechanism |
|---|---|
| The system does not autonomously release quarantine, change production settings, declare a product safe, or commit money | No integration code path exists for outbound writes to ERP, MES or stock systems; "declare safe" has no state in any state machine; remedies and messages require a recorded human approval; enforced by tests (FR-036, FR-052, FR-054) |
| No hallucinated evidence | LLM output may only restate retrieved records. Each factual sentence must carry a record reference; a validator checks that every number, ID and date in the output exists in the cited records and rejects the output otherwise; the UI labels all LLM text "AI-generated draft" |
| LLM is never a source of truth | Classification, correlation, scoring, policy and check selection are non-LLM (D2, D3, D6, D9, D12); the LLM only drafts, summarises and rewords |
| Prompt injection from complaint text | Complaint text is passed as quoted data in a fixed template; the LLM has no tools and no ability to call APIs; outputs are validated and shown to humans |
| Uncertainty visible | U shown with Risk (section 10); candidate versus confirmed always labelled |
| Overreach on safety | Safety-flagged complaints bypass drafts and go to QM (FR-053); rules for safety keywords are conservative (favour false positives) |
| Bias and drift | Per-class and per-period evaluation; drift reports; human-approved model promotion (D17) |
| Kill switch | Admin can disable the LLM gateway, model-based classification (fall back to rules), or the predictive feature without redeploying |

### 13.5 Audit

Append-only, hash-chained audit events for every write, approval, export, login, configuration change, AI output (with model, version, prompt hash) and policy decision (rule ID, version, inputs). Daily verification job checks the chain; a broken chain raises a critical alert. Incident dossier export (NFR-025) gives an auditor the timeline, evidence, approvals and customer communications.

### 13.6 Compliance support (not certification)

ZeroTrace supports record-keeping practices associated with quality systems (for example ISO 9001 corrective action, HACCP or GMP-style traceability, depending on ABT-CPD's sector) but makes no compliance claim. Electronic-record requirements (for example 21 CFR Part 11 if ABT-CPD is in a regulated sector) are out of scope until confirmed (open question Q10).

### 13.7 Error handling for key operations

| Operation | Failure condition | Recoverable | Caller receives | Logging |
|---|---|---|---|---|
| POST /complaints | Missing required field, bad date, text over 20,000 characters | Yes | 422 with field-level errors | info |
| POST /complaints | Duplicate source ID | Yes | 200 with the existing resource, `idempotent: true` | info |
| POST /imports | Unsupported file type or over size limit | Yes | 400 | info |
| Import chunk | Row-level validation failure | Yes | Row in rejects with reason; job completes with warnings | warn per job |
| Import chunk | Database error | Partly | Job marked failed; the chunk rolled back; earlier chunks kept; resumable | error |
| Embedding or classification job | Model not loaded or out of memory | Yes | Complaint saved with status "pending text analysis"; retried with backoff 3 times; correlation by identifiers still runs | error after final retry |
| Correlation | Timeout over 30 s | Yes | Complaint flagged "correlation pending"; picked up by reconciliation; alert if pending over 15 min | warn |
| Traceability | Recursion exceeds the depth limit (10) or cycle detected | Yes | Result truncated with a "cycle or depth limit" gap entry; data error logged for DA | error |
| State transition | Invalid transition or missing approval | Yes | 409 or 403 with the rule violated | info |
| Approval | Approver lacks role or is the proposer | Yes | 403 | warn |
| LLM call | Timeout (10 s), provider down or output rejected by validator | Yes | Template fallback used; UI shows "AI draft unavailable" | warn |
| Email | SMTP error | Yes | Retries, then "send failed" state and alert | error after retries |
| Policy load | Invalid YAML | No (until fixed) | Last valid version continues; admin alerted | error |
| Audit write | Audit insert fails | No | The business write is rolled back (same transaction); 503 to caller | critical |

### 13.8 Input validation summary

| Input | Rules |
|---|---|
| Complaint: received date | Required; ISO or profile format; not in the future; not before configured start date |
| Complaint: product | Required; must resolve to a known product or create an "unresolved product" record flagged for DA |
| Complaint: description | Required; 1 to 20,000 characters; stored raw |
| Complaint: customer, batch, serial | Optional; strings up to 100 characters; normalised; never auto-confirmed |
| Import file | CSV, XLSX; up to 200 MB; UTF-8 or declared encoding; header row required |
| Config (weights, thresholds) | Numeric ranges validated; weights must sum to 1.0 ± 0.001; role-restricted |
| Policy YAML | Schema validated; values within allowed ranges; all tiers covered |
| Free-text fields in UI | Length limited; output-encoded; HTML disallowed |

---

## 14. Synthetic data and demo plan

### 14.1 Background dataset (generator spec)

| Item | Specification |
|---|---|
| Period | 19 years ending on the demo date |
| Volume | 24,000 complaints (seasonal pattern, slow decline, 3 injected historical chronic problems) |
| Products and customers | 40 products in 6 families (including Product X, Y, Z used below); 300 customers; 4 production lines; 12 suppliers; about 90 material lots per year |
| Batches and deliveries | About 6,000 batches; about 80,000 delivery lines with quantities |
| Categories | The nine problem-statement categories with realistic proportions (for example physical defects 22%, packaging 18%, sensory 14%, contamination 10%, weight/quantity 9%, process-related 11%, product quality deviation 8%, infestation 3%, customer-specific 5%) |
| Text | Template-and-paraphrase generation with at least 15 phrasings per category, typos, abbreviations and 5% mixed-case or noisy text |
| Missing data | Batch number missing in 30% of complaints (configurable); root cause present in 40%; corrective action present in 30%; effectiveness present in 10% |
| Label noise | 8% of historical labels deliberately wrong or inconsistent |
| Reproducibility | Fixed random seed; parameters stored with the dataset |

### 14.2 Scenario 1: cross-product contamination (from proposal section 9)

**Setup.** Supplier S-07 supplies a processing aid used in material lot **L-7701**, whose supplier-side chemical changed without being recorded in the complaint database. L-7701 is consumed by run R-L1-0912 on Line 1 (producing Product X batches **B401** and **B402**) and by run R-L2-0455 on Line 2 (producing Product Y batches **B205** and **B206**). Incoming inspection has no residue test. The change notice exists only in the supplier change-control table, loaded as a separate file.

| Complaint | Received (relative to demo day D) | Customer | Product | Batch field | Text |
|---|---|---|---|---|---|
| C-S1-1 | D, 08:00 | A | X | B401 | "Translucent particles appear after mixing" |
| C-S1-2 | D, 15:30 | B | X | B402 | "Unusual residue in prepared product" |
| C-S1-3 | D+1, 09:10 | C | Y | B205 | "Small particles appear after adding water" |
| C-S1-4 | D+1, 14:45 | D | X | (blank) | "Product appears cloudy" |
| C-S1-5 | D+2, 10:20 | E | Y | B206 | "Unusual texture after preparation" |

Customer D's delivery history: B402 shipped 10 days before D; B380 shipped 45 days before D. Ground truth for C-S1-4 is B402 (the generator knows; the system must not).

**Negative controls (must not join the incident):** (1) a "cloudy" complaint on Product Z from an unrelated customer, in the same week, from Line 3 with no shared lot; (2) a packaging-damage complaint on Product X from a different batch run on Line 1 two weeks earlier; (3) 30 unrelated background complaints that week.

**Acceptance tests.**

| ID | Test | Pass condition |
|---|---|---|
| AT-S1-01 | Novelty | After C-S1-1 and C-S1-2, the incident or the complaints carry a novel flag; nearest historical neighbour distances shown; labelled Unclassified/Novel or low-confidence with review flag, not a confident wrong class |
| AT-S1-02 | Correlation timing | A candidate incident with C-S1-1 and C-S1-2 exists after the 2nd complaint or, at the latest, includes C-S1-3 after the 3rd; all of C-S1-1..5 are in the incident by the 5th (C-S1-4 may enter as a "pending batch confirmation" member) |
| AT-S1-03 | Explanation | The link between X and Y complaints cites shared material lot L-7701 and supplier S-07, time window, and text similarity, with weights |
| AT-S1-04 | Negative controls | None of the three negative controls is a member of the incident; the Product Z cloudy complaint may appear as a watch link only |
| AT-S1-05 | Scope | Forward trace from L-7701 returns exactly B401, B402, B205, B206 and the customers who received them (A, B, C, E, and D via B402); B401, B402, B205, B206 are confirmed through complaints A, B, C, E; for C-S1-4 the candidates are B402 and B380, and B380 (not in the L-7701 trace) stays **unverified** |
| AT-S1-06 | No silent choice | C-S1-4 remains "batch unconfirmed" until a QI confirms; attempts to auto-confirm fail; the candidate list ranks B402 first, B380 second, with evidence |
| AT-S1-07 | Check plan | Plan includes supplier change-control and material lot checks within its first 5 items; check reasons cite the shared upstream entity; plan includes equipment and packaging checks as competing hypotheses |
| AT-S1-08 | Hypotheses stay distinct | Equipment, material and packaging hypotheses exist as separate objects; supplier hypothesis becomes **Verified** only after the change notice record and a lab result are entered as evidence and a QM verifies; before that, no Verified state is possible (negative test) |
| AT-S1-09 | Containment | A containment recommendation listing batches B401, B402, B205, B206 and lot L-7701 awaits QM approval; no external write exists |
| AT-S1-10 | Customer resolution | Customers A to E each have a proposed Tier 1 remedy with wording that does not assert a cause; none is sent without approval; an interim update draft exists; acknowledgement SLA clock is visible |
| AT-S1-11 | Learning | After closure, a proposed check "residue test on incoming lots after supplier change notice" is queued for QM approval; after approval, a differently worded future complaint ("grit in the drink mix") retrieves this incident in the top 3 similar incidents |
| AT-S1-12 | Risk and uncertainty | Incident risk band is High or Critical with U shown separately and a gap list including C-S1-4's missing batch |

### 14.3 Scenario 2: single-line defect with serial-number tracking

**Setup.** Product Z (bottled liquid) batch **B310** was produced as run R-L3-1207 on Line 3, shift B, serials Z-004000 to Z-004999. The process-parameter log for capper head 4 shows torque below the lower specification limit between about 14:02 and 14:41 on the production date, which corresponds to serials 4410 to 4730 (the generator knows this mapping; the system learns it only from the log and the complaints). No shared material lot or supplier with other incidents.

| Complaint | Received | Customer | Batch | Serial | Text |
|---|---|---|---|---|---|
| C-S2-1 | D+10, 09:00 | F | B310 | 4412 | "Cap loose, leaked in the box" |
| C-S2-2 | D+12, 11:15 | G | B310 | 4590 | "Bottle leaking from the top" |
| C-S2-3 | D+14, 16:40 | H | B310 | 4701 | "Seal not tight, liquid on arrival" |
| C-S2-4 | D+15, 10:05 | I | B310 | (blank) | "Leaking when opened" |
| C-S2-N | D+11 | J | B290 | 1200 | "Leaking bottle" (earlier batch, different run, different line; negative control) |

Delivery lines carry serial ranges, so customers who received serials in 4410 to 4730 but did not complain are known (assumption A8): 12 additional customers.

| ID | Test | Pass condition |
|---|---|---|
| AT-S2-01 | Single-line incident | C-S2-1..3 grouped after the 2nd or 3rd complaint; cause domain "single-line" evident (one run, one line, one shift); C-S2-N is not a member |
| AT-S2-02 | Serial range | Suspect range shown as 4412 to 4701 from complaints, widened to 4410 to 4730 as potential when the torque log window is attached as evidence; units outside the range in B310 are marked **unverified**, not cleared |
| AT-S2-03 | Check plan | Top 3 checks are capper torque and parameter logs, changeover and maintenance records for Line 3, and cap/closure lot check; supplier change-control is present but ranked lower than in scenario 1 |
| AT-S2-04 | Proactive outreach | The 12 customers with serials in range but no complaint get proactive outreach drafts (rule R-040) awaiting approval; none sent automatically |
| AT-S2-05 | Missing serial | C-S2-4 attaches to the incident via batch and text similarity with a "serial unconfirmed" gap, with the suspect range as the candidate |
| AT-S2-06 | Checklist | After closure, the monthly recurring-risk checklist for Line 3 includes "capper head torque verification after changeover" citing the incident; the PS can mark it done; QM approves publication |
| AT-S2-07 | No cross-linking | Loading both scenarios together produces two separate incidents with no shared members |

### 14.4 Demo script (10 minutes)

1. Quality overview: Pareto and trend on the synthetic history, chronic list, data-quality coverage (2 min).
2. Replay scenario 1 complaints live; show alert, novelty flag, incident formation, explanation (3 min).
3. Scope: batches and customers with confirmed, potential and unverified labels; confirm customer D's batch as a human (1 min).
4. Check plan, add evidence (change notice, lab result), verify the cause as QM (2 min).
5. Customer resolution: Tier 1 proposals, approval, draft message, SLA (1 min).
6. Show scenario 2 and the generated checklist (1 min).

---
## 15. Phased roadmap

Durations assume the team in 15.3 and a hackathon-length MVP; they scale if the window differs (assumption A6).

### 15.1 Phases and milestones

| Phase | Goal | Duration (assumed) | Exit criteria |
|---|---|---|---|
| **1. Prototype / MVP** | Demonstrate pillars A to D end to end plus the Pareto, chronic and checklist outputs on synthetic data (and real history if supplied) | 3 weeks | AT-S1-01 to 12 and AT-S2-01 to 07 pass; all Must FRs pass their acceptance tests (with the MVP reductions below); demo script runs in 10 minutes from a clean compose start |
| **2. Pilot** | Run on ABT-CPD real history and live complaint feed for one product family; tune; user acceptance | 3 months | Real-data ingestion with DQ report; classification macro-F1 target met or gap plan agreed; correlation precision ≥ 0.85 on labelled real incidents; users rate usability ≥ 4/5; security review passed; SSO enabled; SMTP alerts live; policy values signed off by ABT-CPD |
| **3. Production** | Whole company, integrations, support | 6 months after pilot exit | ERP/CRM/LIMS read integrations; HA and backup drills; training; KPI baseline and targets agreed; operations runbook; model governance live |

**MVP reductions (explicit):** local accounts instead of SSO; CSV import only for related data files (SQL connector is Should); the LLM gateway ships with templates and an optional local model; the predictive model (FR-077), relationship analysis (FR-073), serial lists beyond ranges, abuse flags UI polish, Power BI views (FR-095), and the Cytoscape graph are deferred; Should items included in MVP because the scenarios need them: FR-034, FR-076, FR-056.

### 15.2 Work breakdown

| WBS | Work package | Phase | FR / NFR covered | Effort (person-days) |
|---|---|---|---|---|
| 1 | Repository, CI, docker-compose, database migrations, auth and RBAC, audit log | 1 | FR-100, FR-101, NFR-008 to 011, 020, 021 | 8 |
| 2 | Ingestion: mapping profiles, validation, rejects, normalisation, DQ score | 1 | FR-001 to 008 | 8 |
| 3 | Synthetic data generator, two scenarios, expected-results files, loader | 1 | FR-102, section 14 | 8 |
| 4 | Text pipeline: rules, embeddings, classifier, review queue | 1 | FR-010 to 015 | 8 |
| 5 | Correlation engine, novelty flag, incident creation, split/merge | 1 | FR-020 to 027 | 10 |
| 6 | Traceability service, missing-batch candidates, serial ranges | 1 | FR-030 to 037 | 8 |
| 7 | Risk scoring and uncertainty, config | 1 | FR-080 to 082 | 3 |
| 8 | Check engine, library seed (about 60 checks), hypotheses and evidence, tasks | 1 | FR-040 to 048 | 12 |
| 9 | Customer resolution: policy engine, tiers, drafts, SLA, status | 1 | FR-050 to 059 | 10 |
| 10 | CAPA, historical analytics (Pareto, trend, chronic), checklist generator | 1 | FR-060 to 062, FR-070 to 078 | 9 |
| 11 | Front end: command centre, workspace, resolution, overview, admin | 1 | FR-090 to 096 | 16 |
| 12 | Notifications, alerts, KPIs | 1 | FR-093, FR-094 | 4 |
| 13 | Evaluation harness and CI gates | 1 | Section 11 | 4 |
| 14 | Real-data onboarding, mapping, label audit, tuning | 2 | NFR-018, 019, FR-010 | 20 |
| 15 | SSO, SMTP, retention, redaction hardening, security review | 2 | NFR-008 to 013 | 15 |
| 16 | Predictive model, relationship analysis, Power BI views, scan statistics | 2 | FR-073, 077, 095 | 15 |
| 17 | Pilot support, training, feedback iteration | 2 | all | 30 |
| 18 | Integrations, HA, runbooks, model governance | 3 | NFR-005, 006, 024 | 60 |

### 15.3 Team roles

| Role | Count | Responsibility |
|---|---|---|
| Product owner / quality domain lead | 1 | Priorities, check library authoring with ABT-CPD QA, policy values, acceptance |
| Backend and data engineer | 2 | API, database, ingestion, traceability, correlation, policy engine |
| ML / NLP engineer | 1 | Text pipeline, evaluation, synthetic data, drift |
| Front-end engineer | 1 | React application, dashboards |
| QA / DevOps (part-time) | 0.5 | CI, deployment, test automation, security checks |
| ABT-CPD SMEs (quality, production, customer service) | on call | Taxonomy, checks, policy review, scenario validation, pilot users |

---

## 16. Risks, assumptions, open questions and traceability

### 16.1 Risk register

| ID | Risk | Likelihood | Impact | Mitigation | Owner |
|---|---|---|---|---|---|
| R1 | Real data is sparser or messier than assumed (batch numbers, free text) | High | High | DQ scoring and gap-driven design; synthetic data for MVP; a data-readiness review in week 1 of the pilot | Data engineer |
| R2 | The reframing is wrong in some product areas and history does predict failures | Medium | Medium | Pillar E retained and measured; revisit D10 after quarter 1 | Product owner |
| R3 | False correlations erode trust | Medium | High | Explanations, watch tier, split/merge, labelled evaluation, false-incident KPI K14 | ML engineer |
| R4 | Missed correlation of a true incident | Medium | High | Nightly reconciliation, low thresholds for watch links, rate-anomaly signal | ML engineer |
| R5 | Wrong batch confirmed | Low | High | No auto-confirm; human decision audited | Backend |
| R6 | Remedy generosity abused | Medium | Medium | Flags for approvers, tier caps, K16, quarterly policy review | Product owner |
| R7 | Safety-critical complaint mishandled by automation | Low | Critical | Safety rules favour false positives, bypass drafts, urgent QM task, tests | QM |
| R8 | LLM hallucination in drafts | Medium | Medium | Validator, human review, template fallback, kill switch | ML engineer |
| R9 | Sensitive data leaves premises | Low | High | Local-first LLM, redaction, no default cloud calls, audit | DevOps |
| R10 | Scope creep to full MES/ERP integration | Medium | Medium | Read-only exports in MVP; integration only in phase 3 | Product owner |
| R11 | Check library is thin or ignored | Medium | Medium | Co-author seed with QA, effectiveness tracking, closure feedback | Product owner |
| R12 | Users do not enter evidence | Medium | Medium | Tasks and reminders, low-click entry, dashboards on overdue tasks | Product owner |
| R13 | Model drift or new products degrade the classifier | Medium | Medium | Drift monitoring, review queue, quarterly retrain | ML engineer |
| R14 | Small team overruns the MVP | Medium | Medium | Strict MoSCoW; D14 fallback to server-rendered UI; cut list in 15.1 | Product owner |
| R15 | Taxonomy disagreement across departments | Medium | Low | Versioned taxonomy, kappa check, review workshops | Data admin |
| R16 | Audit log growth or hash-chain verification cost | Low | Low | Partitioning, daily verification on new rows only | DevOps |
| R17 | Synthetic success mistaken for real-world accuracy | Medium | Medium | Explicit statement in 11.5; pilot re-evaluation before claims | Product owner |

### 16.2 Assumptions

| ID | Assumption |
|---|---|
| A1 | Data is sensitive and may need to stay on-premises; a single server or VM is acceptable |
| A2 | The complaint archive can be exported as CSV or read through SQL with at least date, product and description |
| A3 | Volume is 25,000 to 60,000 complaints, designed to 100,000 |
| A4 | Units shipped per product per month are available for normalisation; if not, K1 is limited and flagged |
| A5 | Complaint text is predominantly English |
| A6 | Team of about 5.5 full-time equivalents; MVP window of about 3 weeks |
| A7 | ABT-CPD makes consumable or prepared products (the scenarios mention mixing and adding water), with batches and lot tracking; check library seeds are generic and will be tailored |
| A8 | Delivery records carry the batch and, for serialised products, serial ranges |
| A9 | Remedy tiers, caps and SLA values in section 9 are placeholders to be set by ABT-CPD |
| A10 | The trade-off profile in section 2.1 reflects the product owner's preferences |
| A11 | An SMTP server or relay is available in the pilot |
| A12 | No live write integrations to ERP, MES, LIMS or CRM in MVP or pilot |

### 16.3 Open questions for ABT-CPD

| ID | Question | Why it matters | Default if unanswered |
|---|---|---|---|
| Q1 | What systems hold the batch, run, lot, test and delivery data, and in what form? | Determines ingestion effort and traceability coverage | CSV exports |
| Q2 | Is there a unit-shipped dataset by product and month? | KPI normalisation | K1 reported as "not normalisable" |
| Q3 | Which products carry serial numbers? | Serial granularity (D5b) | Batch only |
| Q4 | What is the current complaint taxonomy and how consistent is it? | Classification quality | Seed taxonomy from the problem statement |
| Q5 | What remedy limits, approval roles and SLAs does the company use? | Policy engine | Section 9 defaults |
| Q6 | Are there safety, allergen or regulatory notification procedures to follow? | Tier S behaviour | Escalate to QM only |
| Q7 | Is any LLM allowed (local or cloud)? | D7 | Local or no LLM |
| Q8 | Is there an SSO provider and an email relay? | Pilot auth and alerts | Local accounts; MailHog |
| Q9 | Which chat platform do users prefer for alerts? | D13 | Email only |
| Q10 | Is ABT-CPD in a regulated sector requiring electronic-record validation? | Compliance scope | Not assumed |
| Q11 | Are non-English complaints present? | D8 | English only |
| Q12 | Which past incidents (with known root cause) can be used as labelled evaluation data? | Section 11 | Synthetic only |
| Q13 | Who is the commercial authority for tier 3 remedies? | Approval matrix | QM plus a named director |
| Q14 | Can customers be contacted directly by ABT-CPD or does it go through distributors? | Resolution workflow | Direct contact assumed |

### 16.4 Requirements traceability matrix

**Expected-solution items (P1 to P9)**

| Item | Description | FR IDs | Design decisions | Acceptance tests |
|---|---|---|---|---|
| P1 | Classify complaints into meaningful categories | FR-010, FR-011, FR-012, FR-013, FR-015 | D2 | Section 11.2 |
| P2 | Pareto / major contributors | FR-070, FR-071, FR-091 | D15 | FR-070 acceptance |
| P3 | Recurring complaints and chronic problem areas | FR-025, FR-027, FR-061, FR-062, FR-072, FR-075, FR-076 | D4, D11 | FR-072 |
| P4 | Relationships between product, customer, complaint type, process/root causes | FR-020, FR-021, FR-030, FR-073 | D3, D5 | AT-S1-03, AT-S1-05 |
| P5 | High-risk products and processes | FR-074, FR-080, FR-081, FR-082 | D9 | Section 11.4 |
| P6 | Predict complaint categories and risk | FR-077 (with FR-025, FR-080) | D10 | Section 11.4 |
| P7 | Recommend preventive and corrective actions | FR-040, FR-075, FR-076, FR-078 | D6, D11 | AT-S1-07, AT-S2-06 |
| P8 | Management dashboard for trends and risk | FR-090, FR-091, FR-095, FR-096 | D14, D15 | FR-090, FR-091 |
| P9 | Measurable KPIs towards zero complaints | FR-071, FR-094 | Section 12 | FR-094 |

**Numbered technical requirements (T1 to T6)**

| Req | Description | FR IDs |
|---|---|---|
| T1 | 19-year historical database | FR-001, FR-002, FR-005 |
| T2 | Date, customer, product, nature of complaint | FR-001, FR-006, FR-010 |
| T3 | Batch, process parameters, test results, root cause, corrective action, effectiveness | FR-003, FR-007, FR-013, FR-033, FR-060 |
| T4 | Add new data and continuously improve | FR-004, FR-008, FR-012, FR-103, FR-104 |
| T5 | Actionable preventive recommendations, not only history | FR-040, FR-060, FR-076, FR-078 |
| T6 | Prototype dashboard and alert mechanism | FR-090, FR-093, FR-102 |

**Proposal capabilities (C1 to C6)**

| Capability | FR IDs |
|---|---|
| C1 Historical complaint intelligence | FR-001 to FR-015, FR-070 to FR-073 |
| C2 Correlation and incident discovery | FR-020 to FR-027 |
| C3 Traceability and impact | FR-030 to FR-037 |
| C4 Investigation | FR-040 to FR-049 |
| C5 Customer resolution | FR-050 to FR-059 |
| C6 Corrective action and learning | FR-027, FR-046, FR-048, FR-060 to FR-062 |

**Pillar coverage:** A = FR-020 to FR-027; B = FR-030 to FR-037; C = FR-040 to FR-049 and FR-060 to FR-062; D = FR-050 to FR-059; E = FR-070 to FR-078 and FR-080 to FR-082; F = FR-001 to FR-015, FR-090 to FR-104.

---

## 17. Glossary

| Term | Meaning |
|---|---|
| ABT-CPD | The company whose complaint archive the product serves |
| Batch | A defined quantity of product made under one set of conditions, identified by a batch code unique within a product |
| Lot (material lot) | A defined quantity of incoming material from a supplier |
| Serial | Unit-level identifier; a serial range is a contiguous set within a batch |
| Delivery | A shipment line linking a customer to a batch and quantity |
| Production run | A scheduled period of production on one line, which may produce one or more batches |
| Genealogy | The chain of links between finished goods, runs, material lots and suppliers, forward and backward |
| Complaint | A customer report of a quality or service problem |
| Incident | A set of related complaints treated as one quality event, with scope, investigation and resolution |
| Candidate incident | An incident proposed by the correlation engine and not yet confirmed by a person |
| Impact status | Confirmed, potential or unverified link between an entity and an incident |
| Hypothesis | A proposed explanation of the cause, not yet verified |
| Verified (cause) | A cause confirmed by a qualified person using source-referenced evidence |
| Check, check library | A specific, answerable investigation step; the curated set of reusable checks |
| FMEA | Failure Mode and Effects Analysis, a structured way to list failure modes and rank their risk |
| 5-Why | A technique of repeatedly asking why to reach a root cause |
| Ishikawa (fishbone) | A cause-and-effect diagram grouping causes by category (materials, machine, method, people, environment, measurement) |
| CAPA | Corrective and preventive action |
| Pareto analysis | Ranking of contributors by size, usually showing that a few account for most of the total |
| SPC, CUSUM | Statistical process control; cumulative-sum chart that detects small sustained shifts |
| Embedding | A numeric vector representing the meaning of a text, used for similarity search |
| pgvector | PostgreSQL extension for storing and searching embeddings |
| Novelty detection | Flagging an input that is unlike anything in the training history |
| PSI | Population stability index, a measure of drift in a distribution |
| MASE | Mean absolute scaled error, a forecast error scaled by a naive baseline |
| MoSCoW | Must, Should, Could, Won't prioritisation |
| RBAC | Role-based access control |
| PII | Personally identifiable information |
| SLA | Service-level agreement or target |
| Tier (remedy) | A level of customer remedy with a value cap and an approver |
| MTTD | Mean time to detect |
| Zero Customer Complaints | The aspirational objective; operationally, a falling normalised complaint rate and fast, fair resolution |
