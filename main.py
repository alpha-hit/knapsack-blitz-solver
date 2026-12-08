"""Knapsack Blitz: adaptive exact 0/1 knapsack solver.

One program, standard library only, no network. It reads a batch of
0/1 knapsack instances from stdin -- first line T, then per case a line
with N and W, then N lines of weight and value -- and writes one line
per case holding the maximum achievable total value within capacity W.

Every answer is the exact optimal integer value; nothing here is a
heuristic or an approximation.

Per case the solver first strips what cannot change the answer
(zero-weight positives are always taken, non-positive values are never
taken, over-capacity items never fit), then picks the cheapest exact
method for that case's shape:

  * meet-in-the-middle when the item count is small but both the
    capacity and the total value are large;
  * a packed big-integer DP when the capacity is large: one lane of
    bits per capacity inside a single Python int, so each item updates
    the whole table with a handful of C-level bigint operations;
  * a plain list DP by capacity or by value when the smaller table
    fits comfortably;
  * branch-and-bound with a fractional-knapsack bound, node-capped,
    tried first whenever the cheapest table method would still be
    slow -- on ordinary instances it finishes in well under a
    millisecond, and on hard ones the cap bounds the wasted work;
  * a Pareto-frontier (sparse) DP as the final fallback.

The output is deterministic: the same input always yields the same
bytes.
"""

import sys
from bisect import bisect_right

# Dispatch thresholds (tuned by local benchmarking; see README).
# Cost model, in nanoseconds (measured on this machine):
#   list DP cell   ~70 ns, packed bigint lane ~0.7 ns per item,
#   meet-in-the-middle subset ~50 ns, branch-and-bound node ~500 ns.
_LIST_DIM_MAX = 2_000_000    # max W (capacity DP) or V (value DP): memory
_PACKED_MAX_BITS = 200_000_000  # max (W+1) * lane-width for packed DP
_BB_NODE_CAP = 50_000        # branch-and-bound node budget (~25 ms worst)
_BB_TRY_ABOVE_NS = 10_000_000  # try B&B first only above this estimate


def _dp_capacity(items, W):
    """Classic DP over capacity, tight list-comprehension inner loop.

    dp[c] is the best value achievable with total weight at most c.
    """
    dp = [0] * (W + 1)
    for w, v in items:
        dp[w:] = [a if a >= b else b
                  for a, b in zip(dp[w:], [x + v for x in dp[:W + 1 - w]])]
    return dp[W]


def _dp_value(items, V, W):
    """DP over value: dp[x] is the least weight reaching value exactly x.

    The answer is the largest x with dp[x] <= W.
    """
    INF = 1 << 62
    dp = [INF] * (V + 1)
    dp[0] = 0
    for w, v in items:
        dp[v:] = [a if a <= b else b
                  for a, b in zip(dp[v:], [x + w for x in dp[:V + 1 - v]])]
    ok = [x <= W for x in dp]
    return len(ok) - 1 - ok[::-1].index(True)


def _dp_packed(items, W, V):
    """Packed bigint DP over capacity.

    One Python int holds the whole table: lane c (k bits wide, top bit
    a guard that stays clear) is the best value achievable with total
    weight at most c. Per item the table is shifted by w lanes, v is
    added to every lane at once, and the per-lane maximum of the old
    and shifted tables is taken with SWAR arithmetic:

      * (dp | H) - shifted cannot borrow across lanes, because every
        lane of the shifted table is below 2**(k-1);
      * its guard bits are set exactly where the old lane is >= the
        shifted lane;
      * spreading each guard bit across its lane gives a mask that
        selects the larger lane on both sides.

    Lane width k = V.bit_length() + 2 keeps every lane value plus one
    added item value below 2**(k-1), so no carry ever crosses a lane.
    The value is added to the lanes *before* the shift, so lanes
    below the item's weight stay zero (the item cannot fit there).
    The top lane (lane W) is the answer: best value within capacity W.
    """
    k = V.bit_length() + 2
    lanes = W + 1
    ALL = (1 << (lanes * k)) - 1
    ONES = ALL // ((1 << k) - 1)   # a 1 in the lowest bit of every lane
    H = ONES << (k - 1)            # the guard bit of every lane
    LMASK = (1 << k) - 1
    dp = 0
    vones = {}
    for w, v in items:
        add = vones.get(v)
        if add is None:
            add = v * ONES
            vones[v] = add
        shifted = (dp + add) << (w * k)
        guard = ((dp | H) - shifted) & H
        pick = ((guard >> (k - 1)) * LMASK) & ALL
        dp = (dp & pick) | (shifted & (ALL ^ pick))
    return (dp >> (W * k)) & LMASK


def _mitm(items, W):
    """Meet-in-the-middle: enumerate both halves, prune each half to
    its Pareto frontier, then combine with binary search."""
    n = len(items)
    # Strided split: each half spans the whole weight range, so the
    # capacity filter prunes during enumeration even when the input
    # arrives sorted by weight.
    left = items[0::2]
    right = items[1::2]

    def frontier(part):
        sums = [(0, 0)]
        for w, v in part:
            sums += [(sw + w, sv + v) for sw, sv in sums if sw + w <= W]
        sums.sort()
        pruned = []
        best = -1
        for sw, sv in sums:
            if sv <= best:
                continue               # dominated by a lighter state
            if pruned and sw == pruned[-1][0]:
                pruned[-1] = (sw, sv)  # same weight, larger value wins
            else:
                pruned.append((sw, sv))
            best = sv
        return pruned

    left = frontier(left)
    right = frontier(right)
    rw = [w for w, _ in right]
    rv = [v for _, v in right]
    best = 0
    for w, v in left:
        j = bisect_right(rw, W - w) - 1
        if j >= 0:
            total = v + rv[j]
            if total > best:
                best = total
    return best


class _NodeCap(Exception):
    """Branch-and-bound exceeded its node budget."""


def _branch_bound(items, W):
    """Depth-first branch-and-bound, items in value-density order,
    upper bound from the fractional knapsack over prefix sums (exact
    integer arithmetic). Raises _NodeCap when the budget runs out."""
    order = sorted(items, key=lambda iv: iv[1] / iv[0], reverse=True)
    n = len(order)
    ws = [w for w, _ in order]
    vs = [v for _, v in order]
    pw = [0] * (n + 1)
    pv = [0] * (n + 1)
    for i in range(n):
        pw[i + 1] = pw[i] + ws[i]
        pv[i + 1] = pv[i] + vs[i]

    # Greedy incumbent: take in density order while items fit.
    best = 0
    used = 0
    for w, v in order:
        if used + w <= W:
            used += w
            best += v

    nodes = 0
    stack = [(0, 0, 0)]
    while stack:
        i, wu, val = stack.pop()
        nodes += 1
        if nodes > _BB_NODE_CAP:
            raise _NodeCap
        if i >= n:
            if val > best:
                best = val
            continue
        rem = W - wu
        j = bisect_right(pw, pw[i] + rem, i, n + 1) - 1
        if j >= n:
            # Every remaining item fits: taking them all is the best
            # completion of this branch, so update and prune it.
            total = val + pv[n] - pv[i]
            if total > best:
                best = total
            continue
        # bound * ws[j] keeps the fractional part exact:
        #   bound = val + (pv[j] - pv[i]) + (rem - (pw[j]-pw[i])) * vs[j]/ws[j]
        bound_num = (val + pv[j] - pv[i]) * ws[j] + \
            (rem - (pw[j] - pw[i])) * vs[j]
        if bound_num <= best * ws[j]:
            continue
        w, v = ws[i], vs[i]
        if wu + w <= W:
            stack.append((i + 1, wu + w, val + v))
        stack.append((i + 1, wu, val))
    return best


def _sparse(items, W):
    """Pareto-frontier DP: keep only (weight, value) states no other
    state beats on both axes. The frontier stays small on most
    instances and is bounded by min(W, total value) + 1."""
    states = [(0, 0)]
    for w, v in items:
        cand = states + [(sw + w, sv + v)
                         for sw, sv in states if sw + w <= W]
        cand.sort()
        pruned = []
        best = -1
        for sw, sv in cand:
            if sv <= best:
                continue               # dominated by a lighter state
            if pruned and sw == pruned[-1][0]:
                pruned[-1] = (sw, sv)  # same weight, larger value wins
            else:
                pruned.append((sw, sv))
            best = sv
        states = pruned
    return states[-1][1] if states else 0


def _solve_case(items, W):
    base = 0
    kept = []
    total_w = 0
    for w, v in items:
        if v <= 0:
            continue                # never worth taking
        if w <= 0:
            base += v               # zero weight: always take
            continue
        if w > W:
            continue                # never fits
        kept.append((w, v))
        total_w += w
    if not kept:
        return base
    total_v = sum(v for _, v in kept)
    if total_w <= W:
        return base + total_v      # everything fits

    # NOTE: no item-level dominance filter here. Dropping an item just
    # because a lighter, at-least-as-valuable item exists is unsound:
    # the optimal solution may take both (e.g. A=(2,10), B=(3,9),
    # C=(3,9), W=5 has optimum 19, which needs B or C -- both
    # "dominated" by A). Pareto pruning is done on states, not items.
    # Items are also left in input order: sorting by weight would
    # group light items together and slow down meet-in-the-middle.
    n = len(kept)
    V = total_v

    # Cost every exact method that fits in memory, and take the
    # cheapest. Branch-and-bound has no usable a-priori estimate, so
    # it is tried first (node-capped) only when the cheapest table
    # method would still be slow; on ordinary instances it finishes
    # in well under a millisecond, and the cap bounds the loss on
    # hard ones.
    k = V.bit_length() + 2
    cands = []
    if n <= 34:
        cands.append(((1 << (n // 2 + 1)) * 50, "mitm"))
    if W <= _LIST_DIM_MAX:
        cands.append((70 * n * W, "cap"))
    if V <= _LIST_DIM_MAX:
        cands.append((80 * n * V, "val"))
    if (W + 1) * k <= _PACKED_MAX_BITS:
        cands.append((int(0.7 * n * W * k), "packed"))
    if not cands:
        # Nothing tabular fits: branch-and-bound, then the frontier DP.
        try:
            return base + _branch_bound(kept, W)
        except _NodeCap:
            return base + _sparse(kept, W)
    best_ns, best_m = min(cands)
    if best_ns > _BB_TRY_ABOVE_NS:
        try:
            return base + _branch_bound(kept, W)
        except _NodeCap:
            pass
    if best_m == "mitm":
        return base + _mitm(kept, W)
    if best_m == "cap":
        return base + _dp_capacity(kept, W)
    if best_m == "val":
        return base + _dp_value(kept, V, W)
    return base + _dp_packed(kept, W, V)


def solve():
    data = list(map(int, sys.stdin.buffer.read().split()))
    if not data:
        return
    t = data[0]
    idx = 1
    out = []
    for _ in range(t):
        n = data[idx]
        W = data[idx + 1]
        idx += 2
        items = []
        for _ in range(n):
            items.append((data[idx], data[idx + 1]))
            idx += 2
        out.append(str(_solve_case(items, W)))
    sys.stdout.write("\n".join(out))


if __name__ == "__main__":
    solve()
