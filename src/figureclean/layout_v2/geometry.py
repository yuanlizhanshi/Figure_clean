"""Coordinate-aware reuse of source occupancy across independently placed plots."""

from shapely.geometry import box
from shapely.affinity import affine_transform


class TransformedDensity:
    def __init__(self, source, scale, offset, region):
        if scale <= 0:
            raise ValueError("Density transform requires a positive uniform scale")
        self.source, self.scale, self.offset, self.region = source, scale, offset, region
        self.protected_ink = []
        for shape, evidence in getattr(source, "protected_ink", []):
            clipped = shape.intersection(box(*region))
            if not clipped.is_empty:
                self.protected_ink.append(
                    (affine_transform(clipped, [scale, 0, 0, scale, *offset]), evidence)
                )

    def cost(self, bounds):
        original = [(v - self.offset[i % 2]) / self.scale for i, v in enumerate(bounds)]
        clipped = box(*original).intersection(box(*self.region))
        return self.source.cost(clipped.bounds) if not clipped.is_empty else 0.0
