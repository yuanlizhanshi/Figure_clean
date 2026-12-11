"""Serializable semantic structure, independent of the rendering DOM."""

from dataclasses import dataclass, field, asdict


@dataclass
class LayoutNode:
    id: str
    role: str
    source_ids: list[str] = field(default_factory=list)
    parent: str | None = None
    original_bounds: list[float] = field(default_factory=list)
    bounds: list[float] = field(default_factory=list)
    anchor: list[float] = field(default_factory=list)
    movement: str = "none"
    scaling: str = "none"
    scale_group: str | None = None
    locked: bool = True
    confidence: float = 0.0
    evidence: list = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


@dataclass
class Relation:
    kind: str
    source: str
    target: str
    evidence: str


@dataclass
class SceneGraph:
    nodes: dict[str, LayoutNode] = field(default_factory=dict)
    relations: list[Relation] = field(default_factory=list)
    issues: list = field(default_factory=list)

    def add(self, node):
        if node.id in self.nodes:
            raise ValueError(f"Duplicate semantic ID: {node.id}")
        self.nodes[node.id] = node
        if node.parent:
            self.relations.append(Relation("contains", node.parent, node.id, "explicit hierarchy"))
        return node

    def validate(self):
        for node in self.nodes.values():
            visited = {node.id}
            parent = node.parent
            while parent:
                if parent not in self.nodes or parent in visited:
                    raise ValueError(f"Invalid semantic parent chain for {node.id}")
                visited.add(parent)
                parent = self.nodes[parent].parent
        for relation in self.relations:
            if relation.source not in self.nodes or relation.target not in self.nodes:
                raise ValueError("Dangling semantic relation")

    def to_dict(self):
        self.validate()
        return asdict(self)
