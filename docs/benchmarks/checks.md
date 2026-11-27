# Reproduction notes

These measurements used CPython 3.12.10 on Windows 11 Pro (build 26300) on November 26, 2026, US Eastern time. Source revision: `f9f5efbf331c58934f5556a3f1941cee449b3347`. The CPU was an Intel Core i5-13600KF with 14 physical cores and 20 logical processors. Installed system RAM was 32 GiB.

From the root of a clean checkout at that revision, run the following with the measurement script stored outside the checkout:

```powershell
py -3.12 C:\path\to\measure_resources.py
```

The harness measures CPython startup and three real invocations of `python -S -m kairo_r24.ask`. Two ask where the class `Questioner` is defined. One searches the nine Python files under `kairo_r24`; the other searches the entire checkout, which contains 780 tracked Python files. Every measured invocation produced a citation to the correct class in `question_path.py`. The third invocation learns a child program that exposes only flip/read, reset, and alphabet description. Every run inferred the correct state count (two) using 54 learning queries. The CLI and adapter use the standard library. No weights, model server, GPU API, or network service are required by these paths.

Seven fresh process launches per case follow one discarded warmup per case, in interleaved order. Filesystem caches and Python bytecode caches were left in their normal state. Timings include program startup and exclude the parent monitor and output validation. OS job accounting includes all child processes. The reported CLI peak working set uses the resident-memory high-water counter sampled while the CLI is alive. Tree peak private commit measures memory committed to the job across its processes. Those two numbers describe different resources. CPU time is total user plus kernel time for the job, reported in Windows clock ticks. The values characterize these examples on this machine and do not establish minimum hardware.

The same clean research checkout gave these test results:

| Command after `py -3.12 -m` | Result |
| --- | --- |
| `unittest -q tests_r24_ask tests_r24_path_program tests_r24_path_learn tests_r24_source_path tests_r24_question_path tests_r24_knowledge tests_r24_knowledge_skill` | 90 passed, zero skips. |
| `unittest discover -s . -p "tests_r24_*.py" -q` | 90 methods ran successfully. The embedding evaluation contract class failed to initialize because its JSON specification is absent. Its four methods did not run; the suite exited nonzero. |
| `unittest discover -s tests_r23 -q` | 12 ran; six passed and six errored on absent R23 protocol or private case files. |

At the default branch revision `3f8f8d9e530c535454f9ecb376fe6d2580bba7c7`, `kairo_r24.ask --help` failed to import `kairo_r11`. R24 discovery reported six entries and four errors; R23 discovery could not find the test directory. Timings here apply to the research revision above.
