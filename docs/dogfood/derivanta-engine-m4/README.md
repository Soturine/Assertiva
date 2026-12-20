# Derivanta Engine (M4) → Assertiva 1.2.0 dogfood

Record of 2026-12-20. Assertiva `d5acaed` (1.2.0), run from source in an isolated virtual environment, audited the
Derivanta Engine (a private repository; revision `54eba7d`) statically and with `--execute --ctrf`. Every Engine finding was resolved by reading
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
| `ARTIFACT_QUALIFICATION_FAILED` (high): collection errors in two test files against the installed wheel, and `mcp` "not provided by a declared dependency" | rejected, Assertiva gaps DG-ENG-M4-04 and DG-ENG-M4-05: rebuilt from a clean archive and installed in a fresh environment whose borrowed site runs its `.pth` files, the project's suite passes against its wheel (1437 passed, 4 skipped, exit 0); `mcp` is declared, in an optional extra |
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

- **DG-ENG-M4-04** (`adapters/python_package._dependency_closure`): a module only an optional extra provides
  (`Requires-Dist: mcp; extra == "mcp"`) was "imported but provided by no declared dependency": the declared-dependency
  view evaluated markers only without an extra. When imports are left unprovided, the closure is now probed again with
  the wheel's `Provides-Extra` installed; what that resolves passes and is named ("only with the optional extra(s)
  ..."), what stays unprovided fails as before. Tests: `test_artifact.py::test_a_dependency_declared_in_an_optional_extra_is_not_missing`
  and its control `test_a_module_neither_a_dependency_nor_an_extra_provides_still_fails`.
- **DG-ENG-M4-05** (`adapters/python_package._install`): the sites of the target environment were added to the
  artifact venv as plain path lines, which skip the `.pth` files inside them. A dependency importable only through one
  (pywin32's `pywintypes` on Windows, imported by `mcp`) was missing there, and the project's tests failed to collect
  against its own wheel. The sites are now added with `site.addsitedir`, still after the venv's own site-packages; the
  import probe still reports a shadowed artifact. Test: `test_artifact.py::test_visible_sites_run_their_own_path_files`.

Each test fails without its fix (the DG-ENG-M4-04 control passes either way, as it should). Fast suite (`pytest -m "not integration and not artifact" -n 4`) on Windows,
CPython 3.12.6: 1280 passed, 8 skipped, exit 0, before and after DG-ENG-M4-04/05; the artifact closure tests
(`test_artifact.py -k "extra or visible_sites or closure or declared"`): 10 passed.

## Observed, not changed

`UNCLASSIFIED_VERIFICATION` lists a CI step that `CI_TESTS_RUN_THROUGH_SCRIPT` infers runs the tests: the two
statements are compatible (a classification stays UNKNOWN while an inference names a likely runner); naming the
inference beside the unclassified check would help a reader.
