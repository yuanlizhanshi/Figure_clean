def multiply(a, b):
    """Compose affine transforms: apply b, then a."""
    x, y, z, w, e, f = a
    i, j, k, ell, m, n = b
    return (
        x * i + z * j,
        y * i + w * j,
        x * k + z * ell,
        y * k + w * ell,
        x * m + z * n + e,
        y * m + w * n + f,
    )


def point(matrix, x, y):
    a, b, c, d, e, f = matrix
    return (a * x + c * y + e, b * x + d * y + f)


def bounds(points):
    return (
        (
            min(p[0] for p in points),
            min(p[1] for p in points),
            max(p[0] for p in points),
            max(p[1] for p in points),
        )
        if points
        else None
    )


def contains(outer, inner, tolerance=1e-7):
    return (
        outer is not None
        and inner is not None
        and all(
            (
                inner[0] >= outer[0] - tolerance,
                inner[1] >= outer[1] - tolerance,
                inner[2] <= outer[2] + tolerance,
                inner[3] <= outer[3] + tolerance,
            )
        )
    )
