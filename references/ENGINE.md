# The Assertiva engine

## Contents
- Availability
- Calls: what each costs and what it buys
- Reading the output
- What engine findings are
- Attaching your assessment to the report
- Driving `assertiva improve`

## Availability

`assertiva --version` answers when the engine is installed. When it is not, keep auditing: read, reason, and, where it is safe, run the project's runner in a copy outside the project. Say that engine evidence and the HTML report were not produced. Installing the engine is the user's call.

## Calls: what each costs and what it buys

| Call | Buys | Costs |
| --- | --- | --- |
| `assertiva audit <p> --output json` | static inventory and oracle / negative-path signals (Python), the verification surface (GitHub Actions, Azure Pipelines, GitLab CI, Jenkins, pre-commit, `package.json` scripts, Maven), declared matrix and artifact lineage, project boundary facts | seconds; executes nothing |
| `… --execute` | native runs of the project's declared runner — pytest, unittest, Django `manage.py test`, Jest, Vitest, `node --test`, Playwright, Busted (Lua), Go (`go test` in every module), .NET (`dotnet test` in every test project), Rust (`cargo test`, each target of each package, default features), C and C++ (CTest, built outside the project), PHP (PHPUnit, Pest), Ruby (RSpec, Minitest), Elixir (`mix test`), Dart and Flutter, Swift packages (`swift test`), Scala (`sbt test`), Maven or Gradle (Java, Kotlin/JVM, Android local tests, the JVM targets of Kotlin Multiplatform) — in a disposable copy: per-invocation outcomes, collection errors, coverage when the tooling is present, built-wheel qualification (Python), local history | one suite run plus artifact build; never installs dependencies or browsers |
| `… --execute --provision` (or `provision = true` for the project in the consent file) | what the tests need, prepared in a run workspace outside the project and removed at the end: a virtual environment from the declared requirements (an installed compatible interpreter is found, never downloaded), `npm ci --ignore-scripts`, a Temurin JDK and a Gradle distribution (sha256-verified; the project's wrapper jar never runs), the official Go (sha256-verified) with `go mod download` into a cache of the tools folder, NuGet packages (`dotnet restore`) and crates (`cargo fetch`) on a copy of the project into the same kind of cache (the .NET SDK, Rust, PHP, Ruby and compilers are not installed), a disposable PostgreSQL (generated password; verified by a mutually authenticated login before tests connect). The report lists each step (DONE, REUSED, BLOCKED, FAILED, NOT_NEEDED), its downloads and divergences | downloads on first use (cached in `ASSERTIVA_TOOLS` or `<ASSERTIVA_HOME>/tools`); what cannot be prepared (an Android SDK, a missing interpreter, a device) is BLOCKED, never failed |
| `… --changed-since REV [--execute]` | the tests with a proven path to the change, widened whenever impact is not proven (Python imports and fixtures; Go packages and modules; .NET test projects; Rust packages; PHP names; in Ruby, and in PHP with a framework, only changed test files; elsewhere the full suite) | like the above, on the selected set |
| `… --run-check CHECK_ID` (repeatable) | reproduces a discovered check — what CI, a hook or a script declares, by its id in `verification_surface` — in a disposable copy. A test runner with an engine adapter runs through it (per-test outcomes); anything else runs as a whole command (exit status, no per-test outcomes). Each record keeps the executed argv, exit code / signal / timeout, duration, output digest, environment, and `parity` per dimension (command, selection, revision, environment, services, result) | that command's run. Tests and side-effect-free checks run when named; migrations, containers, custom and unknown commands need the user's consent (the exact command in `<ASSERTIVA_HOME>/consent.toml`, never a file of the project); deploy/publish and compound shell steps (`a \| b`, `a && b`) never run |
| `… --ci-run FILE` | a CI run the provider reported (`gh run view <id> --json headSha,conclusion,jobs,url,workflowName`, or a GitLab pipeline from its API), compared with the audited revision: `SAME_REVISION` proves it (`EXTERNAL_VERIFIED`), a different SHA or local changes do not | reading a file you exported with the user's provider access; nothing is fetched by the engine |
| `… --execute --mutate FILE` (repeatable) | the project's native mutation tool run by the engine on a disposable copy, the one that applies to the project: Cosmic Ray under the declared Python runner (pytest, unittest, Django), StrykerJS for Jest/Vitest, PIT for a Maven build that declares it, Gremlins for Go modules with tests, Stryker.NET for C# test projects, cargo-mutants for Cargo packages, Infection for PHPUnit. Per mutant of FILE, detected (KILLED/TIMEOUT) or SURVIVED on this state, tied to it by the sources and tests the run saw; StrykerJS, PIT, Stryker.NET and cargo-mutants name every detecting test, Gremlins and Infection the first ones, Cosmic Ray none. `--mutation-tool NAME` chooses when several apply | the tool must already be installed in the project (never installed by the engine), otherwise BLOCKED with the reason, which is never a pass; Cosmic Ray needs a passing suite first and has no fixed mutant ceiling (1.2): the plan is counted and estimated from the baseline, and a run over 30 minutes stops for authorization (`--mutation-authorize full`) unless `--mutation-budget time=…,mutants=…,workers=…`, `--mutation-scope lines=FILE:A-B|function=FILE:NAME|changed-since=REV` or `--mutation-sample N|P% --mutation-seed S` shapes it; `--mutation-plan-only` stops after the estimate; `--mutation-session NAME` resumes an unchanged plan and refuses a stale one. Every run reports its populations (universe, excluded, unsampled, executed, reused, not run), a mode (COMPLETE/TARGETED/SAMPLED/PARTIAL) and a detection rate with its denominator, or bounds when work is missing; the baseline and each mutant use the execution run's runner context (declared suites, start and top-level directories); StrykerJS and PIT run every mutant of the targets (no limit is enforced: name small targets), and so do Stryker.NET, cargo-mutants and Infection; PIT runs Maven offline, cargo-mutants runs Cargo offline and Stryker.NET uses the packages of this machine; a run that did not finish (an error exit, a partial report) never passes the fault-sensitivity check |
| `… --execute --race` / `--fuzz [TIME]` | Go only. The tests once more with the race detector: each race by its two places and the tests that showed it; BLOCKED without cgo and a C compiler. Each fuzz target by itself for TIME (10s; `1m30s`; `1000x`): the input that broke it is kept in the report with the command that repeats it; a target whose time ended before a new input is UNKNOWN. With `--changed-since`, only what the change selects. Finding nothing is no proof, and the report says so | a second build and run; TIME for each target. Go keeps the inputs it found interesting in its own cache |
| `… --coverage-report F` / `--test-results F` (alias `--junit-xml`) / `--mutation-report F` | ingests existing tool output (coverage.py, istanbul, LCOV, Cobertura, JaCoCo, Go profiles; JUnit XML, TRX, CTRF JSON or an Allure results directory, recognized by shape; Stryker-family JSON, PIT, Gremlins JSON, Infection JSON, cargo-mutants `outcomes.json`, mutmut, Cosmic Ray dump) — including output you produced in your own copy. Imported results are EXTERNAL_UNVERIFIED: their revision is not checked | reading a file |
| `… --contract F` | a Pact contract file (NOT_VERIFIED alone; EMPTY without interactions) or a provider verification result: VERIFIED only when every checked interaction matched and none was pending; FAILED names the mismatches; EMPTY and PENDING_FAILURES are reported although the tool says success. An oasdiff `breaking`/`changelog` JSON is read as contract changes. A previous OpenAPI or Swagger document (JSON or YAML) is compared with the project's own: operations that are gone, also those a diff tool leaves out because their removal was announced, and the tests that still call them; NOT_COMPARED when the project has no document with that title | reading a file |
| `… --accessibility-report F` | axe-core JSON: per page, violations (findings, severity from impact) and items the engine could not decide (needs review, never passes). No violation is never proof of accessibility | reading a file |
| `… --execute --ctrf` | also writes the executed runs as CTRF JSON beside the report (`audit.ctrf.json`, listed under `exported`), for tools that read CTRF | — |

Optional `.assertiva.toml` (the project's file; never write it during an audit) only describes the project: `[tests] runners` and `timeout_s` when detection cannot know; `[[checks]]` a local gate the project enforces (`id`, `command`, `runs` — the runner commands it runs, each a check of its own reproduced like CI's — and `enforced`), reported as `TESTS_ENFORCED_BY_LOCAL_GATE_ONLY` when no CI runs the tests; the gate's own command is never executed, with or without consent. `[scan] exclude`: root-relative paths the Python test inventory and the shared test facts do not read (in-tree snapshots), stated as a limitation; API collections and documents are not excluded, and the disposable copy still holds them. Consent is never read from a project: commands with effects and withheld variables are allowed only in `<ASSERTIVA_HOME>/consent.toml` (`[[project]]` with `root`, `authorize`, `env`), which only the user writes.

Executions run project code with the user's permissions and network: a disposable copy protects the project tree, not the machine. Credential-looking variables and connection targets (`DATABASE_URL`, `PG*`, `REDIS_URL`, `DJANGO_SETTINGS_MODULE`, …) are withheld, with or without a password in the value (names in the report's limitations). A consented connection reaches only this machine (localhost); one pointing at another host stays withheld. When tests need a database, use a disposable local one (a container or SQLite); never propose consent for a command or variable that reaches a shared, staging or production system. Consent is the user's decision.

Options combine in one call; every call writes one canonical `audit.html` + `audit.json` under `ASSERTIVA_HOME` (outside the project) and replaces the previous one for the project. Exit code 0 means the audit ran and reported (a failing suite still exits 0: the verdict is in the report), 2 a refusal or misuse, 3 a read-only violation. Opt-in CI gate: `--fail-on test-failure|not-passing|imported-failure|artifact|high-findings|findings` (repeatable) exits 1 when the report meets the condition and writes the decision to `gate`; `not-passing` is the one that also refuses a run where nothing was executed.

## Reading the output

Parse the whole JSON; do not sample or truncate it. Each run says who produced it (`provenance`: `ENGINE_EXECUTED`, or `EXTERNAL_UNVERIFIED` for a report the engine only read); coverage says `origin` (`MEASURED` / `INGESTED`) and, when the format has per-file numbers, `product_counts` without test files; JUnit reports carry cases, not declarations, and accumulated case time, not the run's duration. `execution_manifest` identifies the code (tree digest; no SHA without version control), what ran and what was only read. Useful fields: `run_id`, `status`, `findings[]` (`id`, `code`, `severity`, `summary`, `evidence`), `states.current.runs[]` (per-outcome `outcomes`), `claim_boundary` (`observed`, `not_evidenced`, `limitations`), `execution_budget.decisions` (what ran, was reused or not run, and why), `report_path`. Read `report_path` with `python -c "import json,sys; print(json.load(sys.stdin)['report_path'])"` or `jq -r .report_path`, and confirm the file exists; a missing path after a successful call is an engine defect.

## What engine findings are

- **Deterministic** (runner outcomes, collection errors, report parsing, links, artifact checks): true facts about what was observed. Their *importance* is still yours to judge in context.
- **Declared** (CI and build configuration): what configuration says, not what ran.
- **Heuristic** (`WEAK_ORACLE_SIGNAL`, `ERROR_STATUS_ONLY_SIGNAL`, `BROAD_ERROR_EXPECTATION_SIGNAL`, `SUITE_SMOKE_DOMINANT`, review candidates): static AST signals. They follow helpers, page objects, fixtures and the objects functions return, in the test modules and test-support folders, when they assert, `assert*`-named calls, test-double interaction checks and call guards (`side_effect=AssertionError`), including the project's own plugins, but not installed ones, and they cannot read a "must not raise" contract; so they still produce false positives and miss weak tests that look strong. `WEAK_ORACLE_SIGNAL` lists each candidate's signal (`evidence.signals`).

Severities are the engine's defaults for the code, not a judgment of this project.

### Test effectiveness

Every audit reads each test in every language it supports (Python by syntax tree; JavaScript/TypeScript, Kotlin/Java, Lua and Go lexically, limits stated per language) into the same facts — oracles, doubles, boundaries crossed or simulated, observed surfaces, smells, declared level — and nominates candidates with one set of rules: `FALSE_GREEN_CANDIDATE` (swallowed exceptions, assertions only behind a condition, tautologies, unawaited async work, actions nothing checks, snapshot-only), `WEAK_ORACLE_SIGNAL`, `TEST_FIDELITY_MISMATCH` (declared integration/E2E with every boundary simulated), `REDUNDANCY_CANDIDATE` (same body within one component, repeated parameter rows), `TEST_SMELL_SIGNALS`. Each says what the evidence shows, why it may be weak, what would settle it, and its basis — INFERRED unless an execution confirmed it, or the fact is structural in the source (identical literal parameter rows: the repetition is CONFIRMED, `detail.redundancy` that it adds nothing stays INFERRED). They are leads, and a lexical pattern is often wrong about the code: decide each material one by tracing it (see TEST_QUALITY.md, Effectiveness across languages) and record CONFIRMED, CONTEXTUAL or FALSE_POSITIVE in your assessment (per-test `subjects` when you reviewed some of them). Never rewrite a test the code shows to be correct. With a mutation report that names the killing tests, `mutation_sensitivity` shows which tests are the only *named* detector of a mutant; that is exclusive detection only when `killers_complete` is true (tools record just the first failing test unless told otherwise).

### Kinds of test the product may be missing

`test_kinds` in the audit JSON ("Tests worth considering" on the page) lists what the product has, in any language and also without tests: `kind`, the `question` a test of that kind answers, `where` the product has it, `status` and `options` for the stack. `NOT_SEEN`: nothing the engine knows was seen in tests, API collections or CI steps. `DECLARED_ONLY`: a manifest names a tool and no test was seen using it. `SEEN`: a test names it (`evidence`), which does not say that it is enough. All of it is INFERRED from names and markers, so confirm before you suggest anything; it is not a finding and changes no status or gate. Put what you decide in your assessment as your own findings or recommendations. How to weigh and propose: TEST_KINDS.md.

## Attaching your assessment to the report

`assertiva audit <project> --assessment <file.json>` attaches your assessment to the latest audit of that project and re-renders the same `audit.html` / `audit.json`. It executes nothing. It refuses (exit 2, with the reason) when the assessment names another run, when the project changed since that run, or when the assessment is malformed. Attaching again replaces the previous assessment. Engine findings and their raw evidence are never removed: your disposition sits next to them.

```json
{
  "run_id": "<run_id from the audit JSON>",
  "summary": "Your conclusion in one paragraph, in the user's language.",
  "lang": "pt-BR",
  "dispositions": [
    {
      "finding": "PROJECT_LINK_ESCAPES_ROOT",
      "disposition": "CONTEXTUAL",
      "priority": "info",
      "rationale": "The link is an untracked local install of an audit tool, not part of the product, its build, tests or CI.",
      "evidence": ["git status: ?? .claude/", ".claude/skills/assertiva -> ../Assertiva"]
    },
    {
      "finding": "WEAK_ORACLE_SIGNAL",
      "disposition": "PARTIAL",
      "rationale": "3 of 4 assert through assert_problem(), which checks status, code and field.",
      "evidence": ["tests/helpers.py:12-30", "tests/test_cart.py:41"],
      "scope": {"reviewed": 4, "of": 4},
      "subjects": [
        {"subject": "tests/test_cart.py::test_cart_total_smoke", "disposition": "CONFIRMED", "note": "asserts only response.ok"}
      ]
    }
  ],
  "findings": [
    {
      "id": "reservation-rollback-untested",
      "title": "Stock reservation rollback is never exercised",
      "claim": "No checkout test makes payment fail after stock is reserved.",
      "why": "A broken rollback would leave stock reserved forever while every test stays green.",
      "priority": "high",
      "basis": "INFERRED",
      "evidence": ["shop/checkout.py:88-120", "tests/test_checkout.py (all 9 tests)"],
      "recommendation": "Add a test where payment fails after reservation and assert the stock level afterwards."
    }
  ],
  "unknowns": ["Whether CI ran on this revision: no provider access."]
}
```

- `disposition` is about the engine's claim, not about the code: `CONFIRMED` (the claim holds as stated), `PARTIAL` (holds for some items: give `subjects`), `CONTEXTUAL` (the fact is true but its impact here differs: `priority` required), `FALSE_POSITIVE` (the claim does not hold here), `UNRESOLVED` (reviewed, evidence insufficient).
- `subjects` name individual items of the finding, one entry per item, with the same meaning: for a weak-oracle finding, a test that really is weak is `CONFIRMED`, a test the heuristic misread is `FALSE_POSITIVE`.
- `priority`: `high`, `medium`, `low` or `info`; optional except for `CONTEXTUAL` and agent findings; not allowed on `FALSE_POSITIVE` (it leaves the action plan).
- A whole-finding `CONFIRMED` or `FALSE_POSITIVE` on a finding with several items needs `"scope": {"reviewed": n, "of": n}` covering every item; with fewer reviewed, use `PARTIAL` or `UNRESOLVED` and say what was reviewed. The item count is the finding's `evidence.count` when it has one — the complete count, not the length of a listed sample: a list cut for readability says so (`listed`, `truncated`), and `MUTATION_SURVIVORS` lists 20 of its undetected mutants while `count` covers all of them (every one, with its id, is in the report's mutation evidence, `survivor_sites`). Review from the complete list, not the sample.
- `basis` for your own findings: `OBSERVED` (you saw it run or read it directly), `DECLARED` or `INFERRED`. Every disposition and finding needs at least one evidence reference.

## Driving `assertiva improve`

1. `assertiva improve <p>` measures the baseline in an isolated copy and prints a candidate workspace. Write candidate changes only there.
2. `assertiva improve <p>` again qualifies the candidate. Optional:
   - `--negative-controls <file.json>`: a list of `{"control_id", "path", "find", "replace", "claim", "tests"?}` deliberate behavior-breaking edits the tests claiming `claim` must detect (run only in disposable copies);
   - `--mutate <file>` (repeatable): the engine runs the project's mutation tool on a copy of the baseline and of the candidate and reports `candidate_qualification.protection`: breaks the baseline missed and the candidate detects (gained), the reverse (lost — fails the fault-sensitivity check) and those still undetected, together with the negative controls compared the same way. This is the evidence that a strengthened test protects more, not that it passes or raises coverage;
   - `--mutation-report baseline=<path>` / `candidate=<path>`: mutation-tool reports for each state. A report is tied to a state only when it carries the source it mutated and the tests it ran and both match (Stryker-family JSON does); otherwise it is a lead that neither passes nor fails the check, and it never decides a retirement or a protection difference;
   - `--coverage-report baseline=<path>` / `candidate=<path>`;
   - `--run-check <CHECK_ID>`: only when the human authorizes a specific discovered delivery check (migration, container, custom command). Deploy and publish checks never run.
3. Show the report. Approval (`--approve <change ids>`) names specific changes and belongs to the human.
4. `--discard` drops the candidate without touching the project.

Qualification has five pillars — execution, behavioral assurance, fault sensitivity, delivery fidelity, stability and cost. A check that did not run never passes a pillar; read the remaining unknowns before calling a candidate ready.

## 0.10.0 additions

- `--timeout-s SECONDS` (audit, improve): the per-run limit for this audit only; it wins over the project's `[tests] timeout_s` and is recorded per run (`execution_manifest.runs[].limits`, `execution_manifest.comparison`). Use it instead of editing the project's `.assertiva.toml`.
- `--mutate FILE --mutate-tests PATH` (Cosmic Ray): the baseline and every mutant run only the named tests; the run records `config.test_selection` with `whole_suite: NOT_RUN`, which is about the mutants only. Use it when an unrelated test is red or the whole suite is too long to run per mutant; say the result covers those tests. `--execute` still runs the whole suite once before the mutants. When even that one run is too long, audit a disposable clone whose runner configuration (`testpaths`) is narrowed to the same tests, and say so.
- `--dependencies`: declared range, locked and installed versions, and static usage: the tests that import the code using a dependency, directly or through project modules. Importing is not exercising (`exercised` is always UNKNOWN), and a missing static path is not proof that no test reaches the code (`DEPENDENCY_USAGE_NOT_REACHED_STATICALLY` says what is not followed). Readiness is at most READY_WITH_GAPS; vulnerabilities are UNKNOWN (not looked up).
- `assertiva explain ROOT --test ID`: one test's chain of evidence from the last audit (oracle, what ran it and on which copy of the code, mutants it detected, unknowns); nothing re-runs.
- `assertiva portfolio …`: a local registry of the projects you audit (`add`, `list`, `audit`, `report`), and `feedback`/`move` for issues of Assertiva itself, kept apart from project findings. Use `feedback` for a false positive or a miss of the engine with a synthetic reproducer; never copy the project's code into it.
- What is installed (`node_modules`, `vendor`) is linked into the disposable copy, except the project's own code reached through it: a workspace package and Composer's loader lead to the copy. A package of the project imported as it was built (`dist`) keeps that build, and is named in the limitations: rebuild it before trusting a change in its sources, and expect `INVALID` from a negative control there.
- Each pytest, unittest and Django run records `source_identity` (where the project's modules were imported from: SOURCE_TREE, INSTALLED_ARTIFACT, MISMATCH or UNKNOWN), `temp_root` and `interpreter.borrowed_site_dirs`; read them before trusting a green run. A run against the installed wheel passes only with INSTALLED_ARTIFACT. Counters (`test_invocations`, `passed`, ...) count executed runs; ingested results are `imported_*`.

## 1.1 additions

- The assessment may carry `sources` and `behaviors` (DOCUMENTS.md), `external_executions` (ADAPTIVE_TOOLS.md), `reviews` and `dogfood` (DOGFOOD.md). All optional; each is validated against the run and the files, and refused with the reason when it claims more than its evidence. Attaching again archives the replaced assessment under `assessments/` beside the report.
- Every audit and improve also writes `<name>.dogfood.json` and `<name>.dogfood.md` beside its page, plus `dogfood/DF-<id>.json` per run (local only; `ASSERTIVA_DOGFOOD=off` disables it). `report.dogfood` says what was written.
- A new audit of a project whose previous run carried traceability reports `previous_traceability`: each earlier behavior VALID_PENDING_REATTACH or STALE (a cited source or a linked test file changed).
- `--mutation-report` ties a report written in another root (a container, a CI checkout) when its trailing paths match project files with identical content; the re-rooting is listed in the run's limitations.
- `assertiva portfolio import-feedback FILE [--origin ALIAS] [--dry-run]`; `portfolio move … --repo PATH` resolves the commit (required for VERIFIED_AT_SHA); `portfolio report` includes `feedback_overview`.
- An attached assessment written for 1.1 loses its new sections without warning on a 1.0.x engine; attach with the engine that will render it.
