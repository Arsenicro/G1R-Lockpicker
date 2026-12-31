"""
Shortest-keypress solver for the Gothic 1 Remake lockpicking puzzle.

Puzzle model
------------
* A lock has N gates (plates). Each gate holds a pin in one of P holes
  (P = 7 in the game). Positions are 1-based in the public API: 1..P.
* The selection cursor sits on one gate at a time. Each key press either moves
  the cursor to the previous/next gate, or slides the selected gate.
* Sliding gate i moves its own pin by `delta` (+1/-1) and every other gate j by
  `matrix[i][j] * delta`, where matrix values are 0 (None), 1 (Same) and
  -1 (Opposite). The diagonal is always 1.
* boundary="block": a slide is impossible if it would push ANY affected pin
  outside 1..P (this is how the game behaves).
  boundary="wrap": pins wrap around circularly instead.

Because each key press costs the same, a breadth-first search over the
combined (pin state, selected gate) graph yields the sequence with the fewest
total key presses -- slides *and* gate switches are both minimised.
The search is vectorised with numpy, so even 7 gates x 7 holes
(~5.7 M nodes) finishes in a few seconds in the worst case.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

import numpy as np

# Action codes produced by the solver.
SELECT_PREV = 0   # move selection towards Gate 1
SELECT_NEXT = 1   # move selection towards Gate N
PIN_MINUS = 2     # slide selected gate so its pin moves to a lower hole number
PIN_PLUS = 3      # slide selected gate so its pin moves to a higher hole number

MAX_NODES = 60_000_000


class SolverError(Exception):
    pass


class SolverCancelled(SolverError):
    pass


@dataclass
class Solution:
    start: list[int]
    target: list[int]
    start_selection: int                          # 0-based gate index
    actions: list[int] = field(default_factory=list)
    states: list[list[int]] = field(default_factory=list)  # state after each action (incl. start)
    elapsed_ms: float = 0.0

    @property
    def slide_count(self) -> int:
        return sum(1 for a in self.actions if a in (PIN_MINUS, PIN_PLUS))

    @property
    def switch_count(self) -> int:
        return sum(1 for a in self.actions if a in (SELECT_PREV, SELECT_NEXT))

    @property
    def key_count(self) -> int:
        return len(self.actions)


def normalize_matrix(matrix, n: int) -> list[list[int]]:
    if len(matrix) != n or any(len(row) != n for row in matrix):
        raise SolverError(f"Interaction matrix must be {n}x{n}.")
    out = []
    for i, row in enumerate(matrix):
        new_row = []
        for j, v in enumerate(row):
            v = int(v)
            if v not in (-1, 0, 1):
                raise SolverError(f"Matrix value {v} at [{i + 1}][{j + 1}] must be -1, 0 or 1.")
            new_row.append(1 if i == j else v)
        out.append(new_row)
    return out


def apply_slide(positions: list[int], matrix, gate: int, delta: int,
                holes: int, boundary: str = "block") -> list[int] | None:
    """Pure-Python single slide on 1-based positions. Returns None if blocked."""
    out = list(positions)
    for j, coef in enumerate(matrix[gate]):
        c = 1 if j == gate else coef
        if c == 0:
            continue
        p = out[j] + c * delta
        if boundary == "wrap":
            p = (p - 1) % holes + 1
        elif p < 1 or p > holes:
            return None
        out[j] = p
    return out


def solve(start, target, matrix, holes: int = 7, start_selection: int | None = None,
          boundary: str = "block", cancel: threading.Event | None = None) -> Solution | None:
    """
    Find the minimum-keypress solution.

    start / target   : 1-based pin positions, one per gate.
    matrix           : NxN interaction matrix (row = gate you slide).
    start_selection  : 0-based gate the in-game cursor starts on (default: last).
    Returns a Solution, or None when the target is unreachable.
    """
    t0 = time.perf_counter()
    n = len(start)
    if n < 1:
        raise SolverError("Lock needs at least one gate.")
    if len(target) != n:
        raise SolverError("Start and target must have the same number of gates.")
    if holes < 2:
        raise SolverError("Each gate needs at least 2 holes.")
    for name, arr in (("Start", start), ("Target", target)):
        for k, p in enumerate(arr):
            if not 1 <= int(p) <= holes:
                raise SolverError(f"{name} position of gate {k + 1} must be between 1 and {holes}.")
    if boundary not in ("block", "wrap"):
        raise SolverError("boundary must be 'block' or 'wrap'.")
    coef = np.array(normalize_matrix(matrix, n), dtype=np.int64)
    sel0 = n - 1 if start_selection is None else int(start_selection)
    if not 0 <= sel0 < n:
        raise SolverError("Start selection is outside the lock.")

    total = holes ** n * n
    if total > MAX_NODES:
        raise SolverError(f"Lock too large to search ({holes} holes x {n} gates).")

    pw = holes ** np.arange(n, dtype=np.int64)
    s0 = [int(p) - 1 for p in start]
    t0_ = [int(p) - 1 for p in target]
    start_state = int(np.dot(s0, pw))
    target_state = int(np.dot(t0_, pw))

    sol = Solution(start=[int(p) for p in start], target=[int(p) for p in target],
                   start_selection=sel0)
    if start_state == target_state:
        sol.states = [sol.start]
        sol.elapsed_ms = (time.perf_counter() - t0) * 1000
        return sol

    visited = np.zeros(total, dtype=bool)
    parent = np.full(total, -1, dtype=np.int64 if total >= 2**31 else np.int32)
    action = np.zeros(total, dtype=np.int8)

    start_node = start_state * n + sel0
    visited[start_node] = True
    frontier = np.array([start_node], dtype=np.int64)
    end_node = -1

    while frontier.size:
        if cancel is not None and cancel.is_set():
            raise SolverCancelled("Solving cancelled.")
        st = frontier // n
        sel = frontier % n
        digits = (st[:, None] // pw[None, :]) % holes

        cand_nodes, cand_par, cand_act = [], [], []

        m = sel > 0
        if m.any():
            cand_nodes.append(frontier[m] - 1)
            cand_par.append(frontier[m])
            cand_act.append(np.full(int(m.sum()), SELECT_PREV, dtype=np.int8))
        m = sel < n - 1
        if m.any():
            cand_nodes.append(frontier[m] + 1)
            cand_par.append(frontier[m])
            cand_act.append(np.full(int(m.sum()), SELECT_NEXT, dtype=np.int8))

        for i in range(n):
            mi = sel == i
            if not mi.any():
                continue
            fi = frontier[mi]
            di = digits[mi]
            for delta, act in ((-1, PIN_MINUS), (1, PIN_PLUS)):
                nd = di + coef[i][None, :] * delta
                if boundary == "wrap":
                    nd = nd % holes
                    valid = np.ones(fi.shape[0], dtype=bool)
                else:
                    valid = ((nd >= 0) & (nd < holes)).all(axis=1)
                if not valid.any():
                    continue
                shift = ((nd[valid] - di[valid]) * pw[None, :]).sum(axis=1)
                cand_nodes.append(fi[valid] + shift * n)
                cand_par.append(fi[valid])
                cand_act.append(np.full(int(valid.sum()), act, dtype=np.int8))

        if not cand_nodes:
            break
        nodes = np.concatenate(cand_nodes)
        par = np.concatenate(cand_par)
        act = np.concatenate(cand_act)
        keep = ~visited[nodes]
        if not keep.any():
            break
        nodes, par, act = nodes[keep], par[keep], act[keep]
        nodes, idx = np.unique(nodes, return_index=True)
        par, act = par[idx], act[idx]
        visited[nodes] = True
        parent[nodes] = par
        action[nodes] = act

        hit = np.nonzero((nodes // n) == target_state)[0]
        if hit.size:
            end_node = int(nodes[hit[0]])
            break
        frontier = nodes

    if end_node < 0:
        return None

    acts = []
    node = end_node
    while node != start_node:
        acts.append(int(action[node]))
        node = int(parent[node])
    acts.reverse()

    sol.actions = acts
    sol.states = replay(sol.start, acts, matrix, holes, sel0, boundary)
    sol.elapsed_ms = (time.perf_counter() - t0) * 1000
    if sol.states[-1] != sol.target:
        raise SolverError("Internal error: replay did not reach the target.")
    return sol


def replay(start, actions, matrix, holes, start_selection, boundary="block") -> list[list[int]]:
    """Return the pin state before the first action and after every action."""
    n = len(start)
    m = normalize_matrix(matrix, n)
    sel = start_selection
    state = list(start)
    states = [list(state)]
    for a in actions:
        if a == SELECT_PREV:
            sel -= 1
        elif a == SELECT_NEXT:
            sel += 1
        else:
            nxt = apply_slide(state, m, sel, -1 if a == PIN_MINUS else 1, holes, boundary)
            if nxt is None:
                raise SolverError("Replay hit a blocked move.")
            state = nxt
        states.append(list(state))
    return states


@dataclass
class Step:
    gate: int          # 1-based
    pin_delta: int     # -1 or +1 (pin movement direction)
    count: int
    state_after: list[int]


def group_steps(sol: Solution) -> list[Step]:
    """Collapse consecutive identical slides into 'Gate g -> dir xN' steps."""
    steps: list[Step] = []
    sel = sol.start_selection
    for k, a in enumerate(sol.actions):
        if a == SELECT_PREV:
            sel -= 1
            continue
        if a == SELECT_NEXT:
            sel += 1
            continue
        d = -1 if a == PIN_MINUS else 1
        after = sol.states[k + 1]
        if steps and steps[-1].gate == sel + 1 and steps[-1].pin_delta == d:
            steps[-1].count += 1
            steps[-1].state_after = after
        else:
            steps.append(Step(gate=sel + 1, pin_delta=d, count=1, state_after=after))
    return steps


def slide_label(pin_delta: int, invert: bool) -> str:
    """Name of the slide key direction for a pin movement."""
    right = (pin_delta < 0) if invert else (pin_delta > 0)
    return "Right" if right else "Left"
