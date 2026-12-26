# Busted results

JUnit reports written by Busted 2.2.0 on Lua 5.4.6 (`busted -o junit -Xoutput FILE`), run in a disposable Alpine 3.20
container on a synthetic cart module. Busted exits 0 for `clean.xml` and 1 for the other three.

| File | What happened |
| --- | --- |
| `clean.xml` | two tests passed, one is pending |
| `failing.xml` | the same suite with a defect in the module: one test fails |
| `load-error.xml` | the clean suite beside a spec file with a syntax error. The error sits directly in `<testsuites>` |
| `hook-error.xml` | `setup` and `teardown` fail. The errors sit in `<testsuite>`, and the test behind `setup` is missing |
