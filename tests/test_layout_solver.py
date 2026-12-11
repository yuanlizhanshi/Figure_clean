"""Independent constrained LP behavior without coupled Kiwi tableau solving."""

import kiwisolver as kiwi
import pytest

from figureclean.layout_solver import Solver


def test_required_constraints_and_soft_priority():
    x, y = kiwi.Variable("x"), kiwi.Variable("y")
    solver = Solver()
    for constraint in [x >= 2, y >= 1, x + y == 10, (x == 6) | "strong", (y == 9) | "weak"]:
        solver.addConstraint(constraint)
    solver.updateVariables()
    assert x.value() == pytest.approx(6)
    assert y.value() == pytest.approx(4)


def test_infeasibility_identifies_first_conflicting_constraint():
    x = kiwi.Variable("x")
    solver = Solver()
    conflict = x <= 1
    for constraint in [x >= 2, conflict, (x == 5) | "weak"]:
        solver.addConstraint(constraint)
    with pytest.raises(kiwi.UnsatisfiableConstraint) as caught:
        solver.updateVariables()
    assert caught.value.args[0] is conflict
