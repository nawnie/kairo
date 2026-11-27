# Kairo

Kairo learns how a program behaves by resetting it, choosing actions, and observing the outputs. This technique, called active automata learning, produces a model of the states Kairo can distinguish and the transitions between them. A separate tool answers questions about source code, cites files and lines, and can abstain when it lacks evidence. Both run locally on a CPU with Python's standard library, without a large language model, model weights, GPU, or inference service.

## System resources

**Tested configuration.** The resource measurements below used the [research snapshot](https://github.com/nawnie/kairo/tree/f9f5efbf331c58934f5556a3f1941cee449b3347) and ran on Windows 11 with 64-bit CPython 3.12.10, an Intel Core i5-13600KF and 32 GiB of installed RAM. The full tested source snapshot contains 3.17 MiB of tracked files. Allow additional disk space for Python, Git history, and the program being inspected. The minimum RAM and CPU requirements have not been established.

| Workload | Elapsed | Total CPU time | CLI peak resident memory | Process tree peak private commit |
| --- | ---: | ---: | ---: | ---: |
| Start Python and exit | 0.032 s | 0.016 s | 9.7 MiB | 5.5 MiB |
| Find a class in 9 Python files | 0.200 s | 0.172 s | 21.5 MiB | 16.0 MiB |
| Find the same class in 780 Python files | 1.690 s | 1.641 s | 27.2 MiB | 22.7 MiB |
| Learn a two-state switch via its adapter | 0.358 s | 0.297 s | 17.0 MiB | 18.4 MiB |

Each cell is the median of seven fresh process launches after one warmup. Both lookups returned the correct source line. On every switch run Kairo inferred two states using 54 learning queries. CPU time and private commit include child processes. Resident memory measures physical pages in the CLI process alone. The two memory columns use different OS counters and should be read separately. Larger programs, more actions, and deeper probes can change these costs. [Raw samples](docs/benchmarks/resources-windows.json) · [Measurement method](docs/benchmarks/checks.md)

![Windows R24 measurements. The nine-file lookup took 0.20 seconds and the 780-file lookup took 1.69 seconds. Their median peak CLI working sets were 21.5 and 27.2 MiB. The two-state learner took 0.36 seconds.](docs/figures/resources-windows.png)

## Try a source question

With Git and Python 3.12 installed, run these commands in PowerShell. The default branch includes the CLI and its learner dependencies.

~~~powershell
git clone https://github.com/nawnie/kairo.git
cd kairo
py -3.12 -m kairo_r24.ask .\kairo_r24 "where is the class Questioner defined?"
~~~

The answer cites the `class Questioner` declaration in `kairo_r24/question_path.py` with its line number. Add `--interactive` to ask more questions about the same path. A directory is inspected as source. To learn behavior, supply a trusted executable adapter that accepts `describe`, `reset`, and `step` requests. Kairo runs that adapter as a child process and can reuse its learned model across interactive questions. [Adapter protocol](kairo_r24/path_program.py)

## What Kairo learned in controlled evaluations

**Can it learn a system well enough to predict behavior beyond the task it just completed?** In a SQLite experiment, all 12 runs produced the correct database at both probe depths. At depth 1 the learner missed a state in every run. At depth 2 it recovered the exact seven-state model in all 12 runs. The extra coverage cost 16,287 queries, up from 4,718. These were three cases under four policies. “Exact” means a separate checker compared the observable transitions and outputs of the finite adapter and the learned model. [Experiment](R41_REPORT.md) · [Audit data](verification/R41_AUDIT.json)

![Controlled SQLite and JSON evaluations. Deeper probing raised exact models from 0 of 12 to 12 of 12 and from 0 of 9 to 9 of 9. Total queries increased in both experiments.](docs/figures/evaluation-depth.png)

The JSON deployment experiment made the same distinction visible in a second domain. All nine shallow runs wrote the right artifact and replayed successfully. Their models still missed behavior in the eleven-state adapter. Allowing the learner to increase probe depth recovered all nine exact models. The cost rose from 5,418 to 24,216 queries across the same three cases and three policies. [Shallow run](R45_REPORT.md) · [Adaptive run](R48_REPORT.md)

Two further results show where the approach saves work and where a baseline does better.

- **Reuse on fresh SQLite cases.** Across six fresh SQLite cases with new schemas, values, and action bindings, starting from scratch and reusing a model each recovered 6/6 exact models. Reuse took 4,053 queries versus 7,900 from scratch. The learner reacquired the model when action bindings changed. [R41 held-out results](R41_REPORT.md#fresh-held-out-cases)
- **Comparison with LearnLib.** On nine synthetic machines, Kairo R11 recovered 9/9 exact models in 429 membership queries. Kairo R97 recovered 8/9 in 259, including the incomplete run. LearnLib TTT recovered 9/9 in 212. These totals measure requests to the target on this suite. [Comparison and archived receipt provenance](docs/evaluation/R97_COMPARISON.md)

## Tests and reproduction

From the `kairo` directory, run the default branch’s R24 tests for source questions, the CLI, and adapter learning. All 59 passed on Windows with Python 3.12.10.

~~~powershell
py -3.12 -m unittest discover -s . -p "tests_r24_*.py" -q
~~~

Across the full default-branch suite, 86 test methods passed. The R43 audit needs a private case file to start four methods. The R62 replay test needs nine recorded case directories. The research snapshot has separate R23 and embedding evaluations with additional fixture requirements. [Exact tests, missing files, and reproduction commands](docs/benchmarks/checks.md#default-branch-tests)

To reproduce the historical 780-file scan on Windows, follow the [benchmark setup](docs/benchmarks/checks.md#resource-measurements). The harness runs from a separate checkout so its files do not change the scan input. [Measurement script](docs/benchmarks/measure_resources.py)

Additional reports cover SQLite savepoint recovery, JSON workflow transfer, and the first gauntlet's failed historical reproduction check. [Savepoint experiment](R42_REPORT.md) · [Workflow transfer](R43_REPORT.md) · [Gauntlet results](KAIRO_GAUNTLET_RUN.md)

## Architecture

The core learner uses observations to distinguish program states. Source questions instead use text and Python structure. The research snapshot includes additional experiments and optional advisory integrations. The resource measurements above apply to the R24 CLI workloads. [Architecture comparison with LLMs and physical reservoir computing](docs/KAIRO_COMPARISON.md)

![Comparison of Kairo, generative LLMs and physical reservoir computing](docs/kairo-vs-llms-vs-physical-reservoir-computing.svg)

## License

Kairo is source-available under the [Kairo Community Noncommercial License 1.0](LICENSE).
Personal use, education, noncommercial research, and freely shared noncommercial development are permitted. Commercial use, monetization, and commercial integration require prior written authorization from the applicable copyright holders.

Commercial licensing inquiries: https://github.com/nawnie
