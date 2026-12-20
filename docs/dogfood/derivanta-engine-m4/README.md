# Derivanta Engine (M4) → Assertiva 1.2.0 dogfood

Record of 2026-12-20. Assertiva `d5acaed` (1.2.0), run from source in an isolated virtual environment, audited the
Derivanta Engine (a private repository; revision `54eba7d`) statically. Every Engine finding was resolved by reading
the test it pointed at. No Engine source is quoted here: each behaviour below is reproduced by a synthetic test in this
repository.

Authority: the same agent ran the audit, resolved the findings and wrote the fixes; self-review plus tool evidence,
not an independent qualification.

## Engine findings and how they were resolved

| Engine finding | Resolution |
|---|---|
| `WEAK_ORACLE_SIGNAL` (`EXISTENCE_ONLY`) on a test asserting a helper result `is not None` | rejected: the helper returns None for every failing case (not exactly once, no change, does not compile), so the check is the full contract |
| `BROAD_ERROR_EXPECTATION_SIGNAL` on `pytest.raises(pytest.fail.Exception, match=...)` | rejected, Assertiva precision gap DG-ENG-M4-01 |
| `TEST_SMELL_SIGNALS` (`SLEEP`) on a watchdog test whose stuck coroutine sleeps | rejected, Assertiva precision gap DG-ENG-M4-02 |
| `ERROR_CONTRACT_FIELD_NOT_OBSERVED` on two tests that assert the code and details of the caught error through a local alias | rejected, Assertiva precision gap DG-ENG-M4-03 |
| `STATE_AFTER_REJECTION_NOT_EVIDENCED` (70 tests), `CI_TESTS_RUN_THROUGH_SCRIPT`, `UNCLASSIFIED_VERIFICATION` | informational; the Engine writes no file on a rejected run and already pins its output; the CI script is the project's own gate |

## Fixed in Assertiva

- **DG-ENG-M4-01** (`pytest_audit._is_broad_exception`): any attribute whose leaf is `Exception` was broad, so
  `pytest.fail.Exception` (pytest's `Failed`) was a broad expectation. Only `Exception`, `BaseException` and their
  `builtins.` spelling are broad now. Test: `test_negative_paths.py::test_a_qualified_class_named_exception_is_not_the_builtin`.
- **DG-ENG-M4-02** (`adapters/test_facts`): a sleep inside a function the test defines and hands to the code under
  test, without calling it (a stuck or slow collaborator), was a `SLEEP` smell. It is the stimulus; a helper the test
  calls itself still counts. Test: `test_effectiveness.py::test_a_sleep_inside_a_stub_handed_to_the_code_is_not_a_fixed_wait`.
- **DG-ENG-M4-03** (`pytest_audit.negative_path_evidence`): an assertion on a local alias of the caught error
  (`error = excinfo.value`, `details = excinfo.value.details`) was not read as an assertion on the error and was
  counted as state checked after the rejection. Aliases are followed now. Tests:
  `test_negative_paths.py::test_assertions_through_an_alias_of_the_caught_error_are_observed`,
  `test_a_bound_part_of_the_caught_error_carries_its_name`.

Each test fails without its fix. Fast suite (`pytest -m "not integration and not artifact" -n 4`) on Windows,
CPython 3.12.6: 1280 passed, 8 skipped, exit 0.

## Observed, not changed

`UNCLASSIFIED_VERIFICATION` lists a CI step that `CI_TESTS_RUN_THROUGH_SCRIPT` infers runs the tests: the two
statements are compatible (a classification stays UNKNOWN while an inference names a likely runner); naming the
inference beside the unclassified check would help a reader.
