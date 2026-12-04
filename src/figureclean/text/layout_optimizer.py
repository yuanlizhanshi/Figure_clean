"""Fit PDF character spacing to declared glyph advances in physical text units."""

import numpy as np


def fit_tracking(positions, natural, tolerance):
    """Anchor is fixed. Returns uniform spacing and sparse residual corrections."""
    x = np.asarray(positions, dtype=float)
    a = np.asarray(natural, dtype=float)
    if len(x) < 2:
        return dict(
            tracking=0.0,
            predicted=a.tolist(),
            maximum_error=float(np.max(abs(x - a))) if len(x) else 0.0,
            accepted=False,
        )
    indices = np.arange(len(x), dtype=float)
    tracking = float(np.dot(indices, x - a) / np.dot(indices, indices))
    predicted = a + indices * tracking
    error = float(np.max(np.abs(predicted - x)))
    return dict(
        tracking=tracking, predicted=predicted.tolist(), maximum_error=error, accepted=error <= tolerance
    )
