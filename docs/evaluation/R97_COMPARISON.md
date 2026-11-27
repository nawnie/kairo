# Learning a finite machine from observed behavior

On September 24, 2026, two Kairo learners and LearnLib TTT each attempted to recover nine hand-authored, deterministic finite machines. The CPU-only experiment gave all three learners the same way to request observations and check a candidate model. A membership query asks what outputs a machine produces after reset for a sequence of inputs. Each previously unseen sequence counted as one query, and every input in that sequence counted toward the symbol total.

| Learner | Exact models | Membership queries | Input symbols |
| --- | ---: | ---: | ---: |
| Kairo R11 observation table | 9/9 | 429 | 1,976 |
| Kairo R97 discrimination tree | 8/9 | 259 | 1,156 |
| LearnLib TTT | 9/9 | 212 | 778 |

An exact result means the checker exhaustively compared the reachable behavior of the learned model with the target and found matching outputs for every possible input sequence. Kairo R11 recovered all nine machines. R97 spent fewer queries in total but reached its round limit with a seven-state hypothesis for the eight-state target. Its totals include that incomplete run. LearnLib TTT recovered all nine with the fewest total queries in this experiment.

The machines had one to eight states. These counts measure interactions on this synthetic suite. They provide no wall-time or memory measurement and support no general ranking on real software.

The aggregate was recomputed from the archived v2 machine-readable receipt. Its SHA-256, protocol fingerprint, and historical source revision are recorded in [the aggregate JSON](r97_aggregate.json). With the matching original receipt, run `python summarize_r97.py R97_TTT_EXPANDED_SUITE_V2_RECEIPT_2026-09-24.json` to reproduce the table totals. This calculation summarizes the recorded experiment. The original case records and evaluation fixtures are held separately.
