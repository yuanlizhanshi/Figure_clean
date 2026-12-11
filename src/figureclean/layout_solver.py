"""Batch linear layout solving with HiGHS and Kiwi expression compatibility.

Kiwi is used only for expression construction and assigning independent values;
its incremental tableau never receives the coupled layout model.
"""

import kiwisolver as kiwi
import numpy as np
from scipy.optimize import linprog
from scipy.sparse import lil_matrix


class Solver:
    def __init__(self):
        self.constraints = []

    def addConstraint(self, constraint):
        self.constraints.append(constraint)

    def _solve(self, constraints):
        variables = {}
        for constraint in constraints:
            for term in constraint.expression().terms():
                variables[id(term.variable())] = term.variable()
        variables = list(variables.values())
        indices = {id(variable): index for index, variable in enumerate(variables)}
        soft = [c for c in constraints if c.strength() < kiwi.strength.required]
        n = len(variables)
        objective = np.zeros(n + len(soft))
        matrix = lil_matrix((2 * len(constraints), len(objective)))
        rhs = []
        slack = n
        for constraint in constraints:
            expression = constraint.expression()
            signs = [1, -1] if constraint.op() == "==" else [1 if constraint.op() == "<=" else -1]
            is_soft = constraint.strength() < kiwi.strength.required
            for sign in signs:
                row = len(rhs)
                for term in expression.terms():
                    matrix[row, indices[id(term.variable())]] += sign * term.coefficient()
                rhs.append(-sign * expression.constant())
                if is_soft:
                    matrix[row, slack] = -1
            if is_soft:
                objective[slack] = constraint.strength() / kiwi.strength.strong
                slack += 1
        answer = linprog(
            objective,
            A_ub=matrix[: len(rhs)].tocsr(),
            b_ub=rhs,
            bounds=[(None, None)] * n + [(0, None)] * len(soft),
            method="highs",
        )
        return answer, variables

    def updateVariables(self):
        answer, variables = self._solve(self.constraints)
        if answer.status == 2:
            # Identify the first contradictory prefix for actionable tick diagnostics.
            low, high = 1, len(self.constraints)
            while low < high:
                mid = (low + high) // 2
                trial, _ = self._solve(self.constraints[:mid])
                if trial.status == 2:
                    high = mid
                else:
                    low = mid + 1
            raise kiwi.UnsatisfiableConstraint(self.constraints[low - 1])
        if not answer.success:
            raise ValueError(f"Layout solver failed: {answer.message}")
        assignment = kiwi.Solver()
        for variable, value in zip(variables, answer.x):
            assignment.addConstraint(variable == float(value))
        assignment.updateVariables()
