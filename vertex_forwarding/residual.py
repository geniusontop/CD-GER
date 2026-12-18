"""Round a fractional flow at a target peak by solving only for residual units."""
import time

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import vstack


def residual_flow(form, x, cap, deadline):
    """Return a candidate integer flow at cap or None.

    Each arc keeps its integer floor, and fractional arcs have one optional
    extra unit. Failure in this restricted region gives no global lower bound.
    deadline is an absolute monotonic time in nanoseconds. The caller must
    decode and verify every candidate before using its peak.
    """
    balance, supply, loads, upper, _, m, _ = form.matrix
    raw = np.clip(x[:m], 0, upper[:m])
    nearest = np.rint(raw)
    clean = np.where(np.abs(raw - nearest) <= 1e-7, nearest, raw)
    fixed = np.r_[np.floor(clean), cap]
    free = np.flatnonzero(clean != fixed[:m])
    rhs = supply - balance @ fixed
    room = -(loads @ fixed)
    if np.any(room < 0):
        return None
    if not len(free):
        return fixed if not np.any(rhs) else None

    B = balance[:, free].tocsr()
    active = np.diff(B.indptr) > 0
    if np.any(rhs[~active]):
        return None
    L = loads[:, free].tocsr()
    tight = np.asarray(L.sum(axis=1)).ravel() > room
    A = vstack([B[active], L[tight]], format="csc")
    ub = np.r_[rhs[active], room[tight]]
    lb = np.r_[rhs[active], np.full(tight.sum(), -np.inf)]
    seconds = (deadline - time.monotonic_ns()) / 1e9
    if seconds <= 0:
        return None
    result = milp(np.zeros(len(free)), integrality=np.ones(len(free)),
                  bounds=Bounds(0, 1), constraints=LinearConstraint(A, lb, ub),
                  options={"time_limit": seconds, "threads": 1})
    if result.x is None:
        return None
    fixed[free] += np.rint(result.x)
    return fixed
