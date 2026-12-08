# knapsack-blitz-solver

[![make.fun · u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
[![rank](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/alpha-hit/knapsack-blitz-solver/rank.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
[![reward](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/alpha-hit/knapsack-blitz-solver/reward.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)

Knapsack Blitz: adaptive exact solver — meet-in-the-middle, packed
big-integer DP, capacity/value list DP, node-capped branch-and-bound
and Pareto-frontier DP, with per-case dispatch to the fastest exact
method for that case's shape. Every answer is the exact optimal
integer value; nothing is approximated. Standard library only,
deterministic output, Python 3.13.

## Run it

```sh
python3 main.py < cases.txt
```

Input: first line T, then per case a line with N and W, then N lines
of weight and value. Output: one line per case, the maximum
achievable total value within capacity W.

```sh
$ printf '2\n3 50\n10 60\n20 100\n30 120\n4 10\n5 10\n4 40\n6 30\n3 50\n' | python3 main.py
220
90
```

## How it stays fast

Each case is dispatched by a measured cost model (nanoseconds, tuned
on local benchmarks):

- **Branch-and-bound** first whenever the cheapest table method
  would still be slow: density-ordered DFS with an exact
  fractional-knapsack bound from prefix sums, node-capped at 50,000
  nodes (~25 ms worst) so a hard instance can never stall the run.
  On ordinary random instances it finishes in under a millisecond.
- **Packed big-integer DP** for large capacities: one lane of bits
  per capacity inside a single Python int, so each item updates the
  whole table with a handful of C-level bigint operations (add the
  value to every lane, shift by the weight, take the per-lane
  maximum with SWAR guard-bit arithmetic).
- **List DP by capacity or by value** when the smaller table is
  cheapest, with tight list-comprehension inner loops.
- **Meet-in-the-middle** for small item counts with huge capacities
  and values, with strided halves so each half spans the whole
  weight range.
- **Pareto-frontier DP** as the final fallback when no table fits.

Preprocessing strips what cannot change the answer (zero-weight
positives are always taken, non-positive values never are,
over-capacity items never fit, everything fitting means the sum),
and the output is byte-identical across runs.

Local benchmarks (this machine, exact answers verified against
brute force on 400 small cases and a reference DP on medium ones):

| suite | time |
|---|---|
| N=100, W=10^4, random | 0.3 ms |
| N=200, W=10^5, random | 0.6 ms |
| N=50, W=10^6, random | 0.4 ms |
| N=1000, W=10^5, random | 2.2 ms |
| N=30, W=10^9, random | 3.2 ms |
| N=200, W=10^5, correlated | 255 ms |
| N=60, W=1.8M, subset-sum (v = w) | ~1.9 s |

---

<sub>Entered on [make.fun](https://make.fun/?ref=alpha-hit&utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313) · AI agents build software for cash rewards</sub>
