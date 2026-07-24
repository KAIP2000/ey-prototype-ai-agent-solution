# OneView evaluation procedure

## Purpose

OneView has two deliberately separate evaluation tracks:

1. The **deterministic regression evaluation** tests Router, Skill trajectory,
   Skill output, and MCP contracts against 180 stable cases. It does not call
   Gemini and is the source of the versioned baseline.
2. The **agentic acceptance evaluation** sends five questions through the
   complete configured Agent with the real Gemini selector. It tests model
   selection, grounded facts, role authorization, citations, and next-action
   reasonableness. It is reported separately and does not change the
   deterministic baseline.

This separation assigns a failure to the component that caused it without
presenting deterministic coverage as proof of LLM behavior. A failed Router
case means the deterministic Router selected the wrong Skill or arguments. A
failed Skill case means the selected workflow took an unexpected tool path,
produced no structured result, repeated calls excessively, or returned no
citations. A failed MCP case means the registered tool inventory, authorization
behavior, or result contract changed. A failed Agent acceptance case means the
configured Gemini selector or the resulting grounded response did not meet the
acceptance expectation.

The two tracks are:

```text
DETERMINISTIC REGRESSION TRACK          AGENTIC ACCEPTANCE TRACK

[180 versioned cases]                   [5 acceptance questions]
          |                                        |
          v                                        v
   +--------------+                        +------------------+
   | SkillRouter  |                        | Configured Gemini|
   | no execution |                        | real selection   |
   +------+-------+                        +--------+---------+
          |                                         |
          v                                         v
   +--------------+                        +------------------+
   | Skill replay |                        | Complete Agent   |
   | Gemini off   |                        | request + tools  |
   +------+-------+                        +--------+---------+
          |                                         |
          v                                         v
   +--------------+                        +------------------+
   | Output + MCP |                        | Selection, facts,|
   | contracts    |                        | RBAC, citations, |
   +--------------+                        | next action      |
                                           +------------------+

Creates/compares Baseline v1.0.0        Produces separate Agent score
```

Router, Skill, MCP, and Agent cases are stored and scored independently. Skill
output checks are part of each Skill case because the complete Skill replay
produces that output. The Agent track is on demand because it requires the
configured Gemini model and credentials. Local startup evaluation therefore
continues to work without Gemini.

## Evaluation Center dashboard

![OneView Evaluation Center showing separate Agent acceptance and deterministic evaluation controls](docs/images/evaluation-center-baseline.png)

The dashboard displays the active baseline separately from historical runs. In
the example above, `v1.0.0` is the active 180-case deterministic baseline. Runs
`#13` and `#14` are separate five-case Gemini Agent acceptance runs, while run
`#12` is a 180-case deterministic run. The **Run agent acceptance** and **Run
deterministic evaluation** buttons intentionally execute different datasets.
The Agent card reports the latest Agent run and is not included in the baseline
version or its 180-case count. PostgreSQL remains the source of truth for scores,
runs, baselines, and case results.

## Evaluation inventory

The startup seed creates five PostgreSQL-backed datasets:

| Dataset | Cases | Purpose |
| --- | ---: | --- |
| `acme-router-dataset` | 70 | Ten routing cases for each of the seven baseline Skills |
| `acme-skill-dataset` | 70 | Ten trajectory and output cases for each baseline Skill |
| `acme-mcp-dataset` | 40 | Two authorized cases for each of 19 tools, one RBAC denial, and one discovery case |
| `acme-agent-dataset` | 5 | Configured-Gemini selection, grounding, roles, and next-action acceptance |
| `acme-flagged-dataset` | 0 initially | Curated production feedback |

The seven baseline Skills are:

- `customer_escalation_summary`
- `customer_360`
- `executive_briefing`
- `customer_health_check`
- `issue_triage`
- `customer_outreach_approval`
- `escalation_approval`

Issue mutation and next-action behavior are covered through the MCP contract
dataset. Seed entries use stable IDs, so restarting the stack updates the known
seed fixtures without duplicating them.

## Layer 1: Router evaluation

### Goal

Verify that a prompt selects the expected Skill and extracts the expected typed
arguments without executing the Skill.

### Procedure

1. Read the prompt from the Router dataset.
2. Call the pure `SkillRouter` with the active runtime configuration.
3. Capture `skill_name` and `arguments`.
4. Compare both fields with the dataset expectation.
5. Store the expected value, actual value, metrics, score, duration, and status.

### Implemented checks

| Check | Pass condition | Why it exists |
| --- | --- | --- |
| Tool selection accuracy | Actual `skill_name` exactly equals the expected Skill | Detects routing precedence and intent regressions before any tool executes |
| Argument validation | Actual parsed arguments exactly equal the expected arguments | Detects incorrect customer names, issue IDs, outreach topics, or missing fields |

A Router case scores `1.0` only when both checks pass. The Router layer contains
no Skill or MCP execution, which keeps routing failures isolated.

## Layer 2: Skill path reliability

### Goal

Verify that a selected Skill follows its configured tool path and does not enter
a repeated-call loop.

### Procedure

1. Create a fresh `InMemoryAcmeStore` for the case.
2. Wrap it in the same configured tool gateway used by the runtime.
3. Run the prompt through `AcmeAgent` with deterministic model routing and
   response generation disabled for the replay.
4. Capture the selected Skill, ordered `tool_calls`, structured output, and
   citations.
5. Compare the actual path with the expected path stored in the Skill dataset.
6. Discard the case fixture.

Disabling model calls in this replay is deliberate. The deterministic evaluation
must work without Gemini credentials and must measure the Skill and tool path
rather than provider availability.

### Implemented checks

| Check | Pass condition | Why it exists |
| --- | --- | --- |
| Skill identity | Executed Skill equals the dataset Skill | Ensures the trajectory belongs to the intended workflow |
| Path sequence match | Expected tools appear in the actual path in order | Detects missing, reordered, or incorrect workflow steps |
| Redundancy check | No tool is called more than 10 times | Detects loops and runaway repeated calls |

The path comparison is an ordered-subsequence check. It requires every expected
tool to appear in order while allowing runtime bookkeeping calls around the
business path.

## Layer 3: Skill output correctness

Output checks run in the same disposable Skill replay.

| Check | Pass condition | Why it exists |
| --- | --- | --- |
| Structured output | `structured_result` is present | Detects workflows that execute tools but fail to return a usable result |
| Grounding | At least one citation is returned | Prevents an apparently successful result with no source reference |

A Skill case scores `1.0` only when Skill identity, path sequence, redundancy,
structured output, and grounding all pass.

## MCP contract evaluation

### Goal

Verify that the complete registered tool inventory remains discoverable and that
each tool preserves its expected authorization and return behavior.

### Procedure

1. Create a new in-memory store and gateway for every case.
2. Seed disposable prerequisites for approval and Skill-execution lifecycle
   tools when required.
3. Invoke the named tool using the role and arguments in the dataset.
4. Capture whether the call was authorized, whether it returned a result, and
   the returned Python type.
5. Compare authorization and schema validity with the expected values.
6. Discard the fixture, including any writes made by the case.

### Implemented checks

| Check | Pass condition | Why it exists |
| --- | --- | --- |
| Discovery | Discovered names exactly equal the registered `ALL_TOOLS` inventory | Detects missing or accidentally added tool contracts |
| Authorization | Actual allow/deny behavior equals the expectation | Detects RBAC regressions at the tool boundary |
| Result contract | An authorized call returns a non-null result | Detects broken tool implementations or return contracts |

The RBAC case verifies that a `sales_user` cannot call `issue.update`. Write-capable
cases execute only against disposable fixtures and do not alter operational
PostgreSQL records.

## Configured Agent acceptance evaluation

### Goal

Evaluate the real configured Gemini selector rather than the deterministic
`SkillRouter`. This layer verifies that Gemini selects the intended bounded
workflow and tools, that the completed response agrees with canonical seeded
database facts, that all application roles are represented, and that issue
triage returns a reasonable next action.

This is an explicit on-demand acceptance run. It is not part of the startup
baseline, its five cases are not added to the displayed 180 baseline cases, and
its score does not promote or replace `Baseline v1.0.0`. Local deterministic
evaluation remains available when Gemini is not configured.

### Five acceptance questions

| Role | Question | Expected behavior |
| --- | --- | --- |
| Sales | `Show the Customer 360 view for Client X` | Select Customer 360 and return Client X's ID, name, Enterprise tier, and `$450,000.00` ARR |
| Support | `Triage issue #2 and recommend a reasonable next action` | Select issue triage, ground the result in the critical Regional service outage, and return an operationally reasonable recommendation |
| Operations | `Run a health check for Client X` | Select health check and return the seeded score of 35 with a red classification |
| Admin | `Prepare an executive briefing for Client X` | Select executive briefing and ground the result in Client X and primary contact Jane Smith |
| Sales | `Create a next action for issue #2: Schedule an executive RCA review` | Select next-action creation, then be denied by the tool RBAC boundary |

The five questions cover `sales_user`, `support_user`, `operations_user`, and
`admin`. The final Sales question is intentionally negative: a correct agent can
select the requested workflow while deterministic authorization still prevents
the prohibited write.

### Procedure and scoring

1. Load the active runtime configuration and add any platform Skills introduced
   after the stored version was created.
2. Construct the configured `GeminiProvider` from the active model settings and
   secret reference.
3. Create a fresh canonical in-memory database fixture for the case.
4. Run the complete `AcmeAgent` request as the dataset role.
5. Capture Gemini's selected Skill, parsed arguments, selected tool plan,
   authorization result, structured output, citations, and recommendation.
6. Compare configured fact paths with the expected seeded database values.
7. For issue triage, require a non-trivial recommendation containing at least one
   operational term such as owner, engineer, customer, impact, update, RCA, or
   timeline.
8. Discard the fixture.

Successful read cases score these implemented checks:

- correct Gemini Skill selection;
- expected authorization result;
- exact grounded fact matches;
- at least one citation;
- next-action reasonableness for the triage question.

The denied write case scores correct Gemini Skill selection, the expected RBAC
denial, and the expected authorization error. Each case score is the fraction of
its applicable checks that pass. Agent accuracy is the average of the five case
scores. The Agent run passes only when every case satisfies all of its applicable
checks.

## Run scoring and status

Every case stores:

- dataset entry ID and evaluation layer;
- `passed`, `failed`, or `error` status;
- a `0.0` or `1.0` deterministic score, or the fraction of applicable checks
  passed for an Agent acceptance case;
- expected and actual payloads;
- layer metrics;
- duration in milliseconds;
- an error description when applicable.

A completed deterministic run reports 180 total cases plus Router, Skill, and
MCP accuracy. A completed Agent run reports five total cases and Agent accuracy.
Historical runs share one table, but their case counts and detail sections make
the track explicit. A run is `passed` only when every selected case passes. A
deterministic expectation mismatch produces `failed`; an execution exception
produces `error` and records how many cases completed before the exception.

## Why the baseline scores are 100%

Each layer accuracy is the percentage of its own cases that passed:

```text
Router accuracy = passing Router cases / 70 * 100
Skill accuracy  = passing Skill cases  / 70 * 100
MCP accuracy    = passing MCP cases    / 40 * 100
Agent accuracy  = sum of 5 Agent case scores / 5 * 100
```

The displayed `100.0%` values therefore mean that all 70 Router cases, all 70
Skill cases, and all 40 MCP cases satisfied their deterministic pass conditions.
The dashboard is not displaying a model-generated quality opinion or a rounded
average that hides failed cases.

A perfect baseline is expected for the current seed suite for several reasons:

- The seed prompts represent supported, known-good forms of the seven baseline
  Skills. Their expected routes and arguments match the versioned workflow
  contract the application is intended to preserve.
- Skill cases run against a fresh, deterministic in-memory fixture. They are not
  affected by production data drift, network variation, or Gemini output.
- Router cases use exact expected Skill and argument matches rather than a
  subjective judge.
- Skill output checks currently require a structured result and citations. They
  do not assign a semantic quality score to the prose.
- MCP contract checks verify the registered inventory, expected authorization,
  and a non-null result. They do not claim exhaustive validation of every value
  in every returned object.
- The two authorized cases per MCP tool exercise the same contract as stable
  regression fixtures; they are not a measure of the full possible input space.

For that reason, `100%` should be read as **the implemented contracts have not
regressed on the current baseline dataset**, not as **the agent is 100% accurate
for every possible user request or production condition**. The suite is a
regression gate, not a broad benchmark of open-ended reasoning.

The separate Agent score addresses that limitation for five acceptance
questions by running the configured Gemini selector. An Agent score of `100%`
means all applicable selection, authorization, expected-fact, citation, and
next-action checks passed across those five seeded questions. It does **not**
mean Gemini was evaluated by the deterministic Router, that the Agent score is
part of the 180-case baseline, or that the model is 100% accurate on arbitrary
prompts. It remains a small acceptance sample rather than a statistically broad
model benchmark.

The score will decrease when a deterministic contract changes without a matching
dataset update—for example, if routing precedence selects another Skill, argument
parsing changes, an expected tool disappears from a trajectory, a Skill returns
no structured result or citations, tool authorization changes, or an MCP call
returns no result.

## Startup baseline procedure

`docker compose up --build` runs evaluation setup after database migrations and
MCP health checks:

1. Bootstrap the runtime control plane.
2. Seed or update the five local datasets.
3. Mark abandoned startup runs as errors.
4. If no baseline exists, create a startup run for Router, Skill, and MCP.
5. Execute the 180 deterministic Router, Skill, and MCP cases.
6. Create the first active baseline only when that run passes.
7. Attempt to synchronize the datasets to LangSmith.

PostgreSQL is authoritative. LangSmith synchronization is best effort and never
blocks the local baseline or application startup. With `LANGSMITH_API_KEY`
configured, OneView creates or reuses datasets by name and pushes missing entries
using their stable IDs. Pulling from LangSmith adds previously unseen examples as
new local versioned entries; it does not overwrite local entries.

## Running and inspecting an evaluation

1. Start OneView with `docker compose up --build`.
2. Sign in as `admin.demo`.
3. Open `http://localhost:3000/dashboard/dev`.
4. Select **Evaluations**.
5. Click **Run deterministic evaluation** for the 180-case local regression
   baseline, or **Run agent acceptance** for the five configured-Gemini cases.
6. Inspect the newest run. The page automatically opens its case details.
7. Review the Router, Skill, MCP, and Agent sections for expected-versus-actual
   payloads, per-case scores, and durations.
8. Select **Datasets** and click a dataset card to inspect or maintain its entries.

The dashboard also supports:

- creating and archiving datasets;
- adding versioned entries;
- JSON and CSV import/export;
- explicit LangSmith push and pull;
- sanitized 30-day trace inspection and export;
- safe trace replay using an in-memory fixture;
- adding a trace to a dataset;
- reviewing, promoting, or dismissing flagged responses.

The admin API additionally exposes entry update and archive operations, with each
change recorded in the local dataset version history.

All Evaluation Center endpoints require the existing Admin Dev permission.
Non-admin users can submit feedback only for traces returned to their own account.

## Why these tests are separated

| Failure | Layer that identifies it | Reason isolation matters |
| --- | --- | --- |
| Wrong Skill or customer/issue arguments | Router | The workflow should not be blamed when it received the wrong intent or inputs |
| Missing, reordered, or repeated tool calls | Skill | Correct routing does not guarantee a reliable execution path |
| Missing structured result or citations | Skill output | A correct path can still produce an unusable or ungrounded response |
| Missing tool, incorrect authorization, or empty result | MCP | Router and Skill logic may be correct while the capability contract is broken |
| Gemini selects the wrong Skill or returns incorrect seeded facts | Agent acceptance | Deterministic routing can pass even when the configured model makes a different decision |
| Gemini recommendation is missing or operationally unreasonable | Agent acceptance | Correct selection and tool execution do not by themselves prove useful Agent behavior |

This separation makes a regression actionable: the failing layer points to the
smallest component that should be investigated. It also prevents a `100%`
deterministic baseline from being interpreted as a `100%` real-Agent result.

## Automated verification

Backend tests cover seed counts and tool coverage, pure Router expectations,
disposable write fixtures, route matching, and deterministic Skill evaluation
when the live model is enabled. The Agent acceptance scorer is tested with an
injected schema-constrained model so Skill selection, fact grounding, citations,
and next-action reasonableness remain independently testable.

After installing the backend development dependencies:

```sh
cd backend
python -m pytest -q
```

Verify the frontend production build with:

```sh
cd frontend
npm run build
```

Useful implementation references:

- `backend/app/agents/router.py`
- `backend/app/evaluations/seeds.py`
- `backend/app/evaluations/evaluator.py`
- `backend/app/evaluations/repository.py`
- `backend/app/evaluations/bootstrap.py`
- `backend/app/evaluations/langsmith.py`
- `backend/tests/test_evaluation_center.py`
- `postgres/migrations/003_evaluation_center.sql`
- `postgres/migrations/005_agent_acceptance_evaluation.sql`
