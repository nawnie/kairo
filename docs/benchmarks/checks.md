# Reproduction notes

## Default branch tests

Run the README example and the test suites from the root of a fresh default-branch clone. Results below are for Windows and CPython 3.12.10.

```powershell
py -3.12 -m kairo_r24.ask .\kairo_r24 "where is the class Questioner defined?"
py -3.12 -m unittest discover -s . -p "tests_r24_*.py" -q
py -3.12 -m unittest discover -s . -p "tests_*.py" -v
```

The example reported `answered` and cited the class declaration in `kairo_r24/question_path.py`. All 59 focused R24 tests passed, including the single-question CLI, interactive input, and model learning through a program adapter. In full discovery, 86 methods passed, one method failed, and a class setup error prevented four further methods from running. Both outstanding groups require archived inputs.

| Test | Required files and observed result |
| --- | --- |
| `tests_r43_audit.R43AuditTests` | Class setup reads `datasets/r43/private_cases.json`. Its absence blocks `test_independent_product_has_expected_depth`, `test_model_fault_is_rejected`, `test_replay_fault_is_rejected`, and `test_product_audit_rejects_shallow_model`. |
| `tests_r62_offline.R62OfflineTests.test_replay_covers_frozen_cases` | Reads `BOOTSTRAP.json`, `EVENTS.json`, and `RESULT.json` from `results/r56_retry/<policy>/<case>/`. The policies are `targetpool_random`, `targetpool_backprop`, and `targetpool_structured`. Each needs cases D1, D2, and D3. The replay finds zero rows and the test expects nine. |

## Resource measurements

These measurements used CPython 3.12.10 on Windows 11 Pro (build 26300) on November 26, 2026, US Eastern time. Source revision: `f9f5efbf331c58934f5556a3f1941cee449b3347`. The CPU was an Intel Core i5-13600KF with 14 physical cores and 20 logical processors. Installed system RAM was 32 GiB.

Starting in the default-branch `kairo` directory, use a separate checkout for the benchmark so the input matches the recorded 780 Python files.

```powershell
git worktree add --detach ../kairo-r24 f9f5efbf331c58934f5556a3f1941cee449b3347
cd ../kairo-r24
py -3.12 ../kairo/docs/benchmarks/measure_resources.py
```

The harness measures CPython startup and three real invocations of `python -S -m kairo_r24.ask`. Two ask where the class `Questioner` is defined. One searches the nine Python files under `kairo_r24`; the other searches the entire checkout, which contains 780 tracked Python files. Every measured invocation produced a citation to the correct class in `question_path.py`. The third invocation learns a child program that exposes only flip/read, reset, and alphabet description. Every run inferred the correct state count (two) using 54 learning queries. The CLI and adapter use the standard library. No weights, model server, GPU API, or network service are required by these paths.

Seven fresh process launches per case follow one discarded warmup per case, in interleaved order. Filesystem caches and Python bytecode caches were left in their normal state. Timings include program startup and exclude the parent monitor and output validation. OS job accounting includes all child processes. The reported CLI peak working set uses the resident-memory high-water counter sampled while the CLI is alive. Tree peak private commit measures memory committed to the job across its processes. Those two numbers describe different resources. CPU time is total user plus kernel time for the job, reported in Windows clock ticks. The values characterize these examples on this machine and do not establish minimum hardware.

## Research snapshot tests

Run these commands from the research checkout above.

| Command after `py -3.12 -m` | Result |
| --- | --- |
| `unittest -q tests_r24_ask tests_r24_path_program tests_r24_path_learn tests_r24_source_path tests_r24_question_path tests_r24_knowledge tests_r24_knowledge_skill` | 90 passed, zero skips. |
| `unittest discover -s . -p "tests_r24_*.py" -q` | 90 methods ran successfully. The embedding evaluation contract class failed to initialize because its JSON specification is absent. Its four methods did not run; the suite exited nonzero. |
| `unittest discover -s tests_r23 -q` | 12 ran; six passed and six errored on absent R23 protocol or private case files. |

| Missing snapshot input | Affected tests |
| --- | --- |
| `datasets/KAIRO_ACADEMIC_CONCEPT_EMBEDDING_EVAL_V1.json` | All four methods in `AcademicConceptEmbeddingEvalContractTests` require the specification at class setup. [Test definitions](https://github.com/nawnie/kairo/blob/f9f5efbf331c58934f5556a3f1941cee449b3347/tests_r24_embedding_eval.py) |
| `datasets/r23/PROTOCOL.json` | All three `RejectionTests` methods need the protocol. |
| `datasets/r23/private_cases.json` | All three `HostTests` methods stop first on the private case file. Their setup also reads the protocol and the source and expected data named by the case. [R23 test definitions](https://github.com/nawnie/kairo/blob/f9f5efbf331c58934f5556a3f1941cee449b3347/tests_r23/test_challenges.py) |
