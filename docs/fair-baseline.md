# A fairer baseline for "do what the request says"

Simulator only. Code: `server/src/drone_harness/eval/fair.py`, on the branch `fair-rules-test`, based on the tag `eval-v2`.
Model: deepseek-flash, thinking off. Run on 2026-12-26.

In the main test the fixed rules cannot read a request, so they follow it in 8 of 40 flights and the LLM's
replanning in 38 of 40. Here the LLM reads the request once, before the flight, as one word, and fixed rules
then do that when the way is blocked.

| Request wordings | LLM reads once, rules fly | LLM replans in flight |
|---|---|---|
| Those of the main test | 40 of 40 | 39 of 40 |
| New ones | 39 of 40 | 38 of 40 |

The LLM is needed to understand the request. These flights show no gain from asking it again in flight.

- The rules were written knowing the five kinds of wish. A wish outside them was not tested.
- The new wordings, the prompt and the rules were committed before the flights, and not changed after.
- The one misread: "Don't try to get past an obstacle. End the flight right there." was read as `none`.

Re-reading a noisy sensor before correcting was also considered and not done: in the simulator a noisy reading
stays off by the same amount until the next command, so reading again cannot help.
