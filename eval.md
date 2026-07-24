# OneView evaluation procedure

## Purpose

OneView evaluates the agent in separate layers so a regression can be assigned to
the component that caused it. A failed Router case means the wrong Skill or
arguments were selected. A failed Skill case means the selected workflow took an
unexpected tool path, produced no structured result, repeated calls excessively,
or returned no citations. A failed MCP case means the registered tool inventory,
authorization behavior, or result contract changed.

The deterministic evaluation gate is:

```text
[User input]
     |
     v
+----------+    1. Router evaluation
|  Router  | -> Skill selection and parsed arguments
+----+-----+
     |
     v
+----------+    2. Skill evaluation
|  Skill   | -> Ordered tool trajectory and repeated-call checks
+----+-----+
     |
     v
+----------+    3. Output checks
|  Output  | -> Structured result and grounding citations
+----------+
     |
     v
+----------+    4. MCP evaluation
|   MCP    | -> Discovery, authorization, and result contract
+----------+
```

Router, Skill, and MCP cases are stored and scored independently. The output
checks are part of each Skill case because they are produced by the complete
Skill execution.

## Evaluation inventory

The startup seed creates four PostgreSQL-backed datasets:

| Dataset | Cases | Purpose |
| --- | ---: | --- |
| `acme-router-dataset` | 70 | Ten routing cases for each of the seven baseline Skills |
| `acme-skill-dataset` | 70 | Ten trajectory and output cases for each baseline Skill |
| `acme-mcp-dataset` | 40 | Two authorized cases for each of 19 tools, one RBAC denial, and one discovery case |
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

## Run scoring and status

Every case stores:

- dataset entry ID and evaluation layer;
- `passed`, `failed`, or `error` status;
- `0.0` or `1.0` score;
- expected and actual payloads;
- layer metrics;
- duration in milliseconds;
- an error description when applicable.

A completed run reports total, passed, and failed cases, average duration, and
Router, Skill, and MCP accuracy. The run is `passed` only when every selected
case passes. A deterministic expectation mismatch produces `failed`; an
execution exception produces `error` and records how many cases completed before
the exception.

## Startup baseline procedure

`docker compose up --build` runs evaluation setup after database migrations and
MCP health checks:

1. Bootstrap the runtime control plane.
2. Seed or update the four local datasets.
3. Mark abandoned startup runs as errors.
4. If no baseline exists, create a startup run for Router, Skill, and MCP.
5. Execute all 180 cases.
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
5. Click **Run evaluation**.
6. Inspect the newest run. The page automatically opens its case details.
7. Review the Router, Skill, and MCP sections for expected-versus-actual payloads,
   per-case scores, and durations.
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

This separation makes a regression actionable: the failing layer points to the
smallest component that should be investigated.

## Automated verification

Backend tests cover seed counts and tool coverage, pure Router expectations,
disposable write fixtures, route matching, and deterministic Skill evaluation
when the live model is enabled.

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
