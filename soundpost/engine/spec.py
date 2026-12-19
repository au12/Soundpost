"""The pocket specification: every dimension the engine works to.

Defaults are Adam's Tonie spec. All lengths are millimetres.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace

# Largest wall the engine bothers to measure. Anything thicker is reported as
# "at least this much"; it also bounds how far the thickness field looks.
WALL_CAP = 5.0


@dataclass(frozen=True)
class Spec:
    # Magnet pockets (two of them, for 6 x 6 mm magnets).
    magnet_diameter: float = 6.25
    magnet_height: float = 6.25
    magnet_floor: float = 1.2        # pocket bottom above the bottom of the figure
    magnet_spacing: float = 10.0     # centre to centre, along the figure's width

    # Chip pocket.
    chip_diameter: float = 4.5
    chip_height: float = 12.0
    gap_min: float = 12.0            # magnet tops to chip bottom
    gap_max: float = 15.0
    chip_max_offset: float = 15.0    # how far sideways from the magnets the chip may go

    # Walls.
    wall_target: float = 1.2         # what to aim for
    wall_min: float = 0.8            # what to accept, with a warning

    # Printing, for the pause heights in the report.
    layer_height: float = 0.2
    first_layer_height: float = 0.2

    # Output.
    keep_position: bool = False      # keep the file's own coordinates in the export

    # ------------------------------------------------------------------
    @property
    def magnet_radius(self) -> float:
        return self.magnet_diameter / 2

    @property
    def chip_radius(self) -> float:
        return self.chip_diameter / 2

    @property
    def magnet_top(self) -> float:
        return self.magnet_floor + self.magnet_height

    @property
    def chip_top_max(self) -> float:
        return self.magnet_top + self.gap_max + self.chip_height

    def scaled(self, k: float) -> "Spec":
        """Every length multiplied by k. Used to ask 'would this fit if the
        model were 1/k times bigger?' without touching the model."""
        lengths = {
            f.name: getattr(self, f.name) * k
            for f in fields(self)
            if f.type == "float" and f.name not in ("layer_height", "first_layer_height")
        }
        return replace(self, **lengths)

    def to_dict(self) -> dict:
        return asdict(self)


# (min, max) accepted for each setting. Wide enough for other magnets and
# tags, tight enough to catch typos like 62.5 for 6.25.
LIMITS: dict[str, tuple[float, float]] = {
    "magnet_diameter": (1.0, 30.0),
    "magnet_height": (0.5, 30.0),
    "magnet_floor": (0.2, 10.0),
    "magnet_spacing": (0.0, 60.0),
    "chip_diameter": (1.0, 40.0),
    "chip_height": (0.5, 40.0),
    "gap_min": (0.0, 60.0),
    "gap_max": (0.0, 60.0),
    "chip_max_offset": (0.0, 60.0),
    "wall_target": (0.2, WALL_CAP - 0.5),
    "wall_min": (0.1, WALL_CAP - 0.5),
    "layer_height": (0.04, 1.0),
    "first_layer_height": (0.04, 1.0),
}

LABELS: dict[str, str] = {
    "magnet_diameter": "Magnet pocket diameter",
    "magnet_height": "Magnet pocket height",
    "magnet_floor": "Floor under the magnets",
    "magnet_spacing": "Magnet spacing",
    "chip_diameter": "Chip pocket diameter",
    "chip_height": "Chip pocket height",
    "gap_min": "Smallest chip-to-magnet gap",
    "gap_max": "Largest chip-to-magnet gap",
    "chip_max_offset": "Farthest the chip may move sideways",
    "wall_target": "Wall to aim for",
    "wall_min": "Thinnest wall to accept",
    "layer_height": "Layer height",
    "first_layer_height": "First layer height",
}


class SpecError(ValueError):
    """A setting is out of range. `problems` maps field name to a sentence."""

    def __init__(self, problems: dict[str, str]):
        super().__init__("; ".join(problems.values()))
        self.problems = problems


def spec_from_dict(data: dict | None, base: Spec | None = None) -> Spec:
    """Build a Spec from loose input (JSON), ignoring unknown keys and
    refusing values that make no physical sense."""
    base = base or Spec()
    data = data or {}
    values: dict = {}
    problems: dict[str, str] = {}
    for f in fields(Spec):
        if f.name not in data:
            continue
        raw = data[f.name]
        if f.type == "bool":
            values[f.name] = bool(raw)
            continue
        try:
            v = float(raw)
        except (TypeError, ValueError):
            problems[f.name] = f"{LABELS[f.name]} must be a number."
            continue
        if v != v or v in (float("inf"), float("-inf")):
            problems[f.name] = f"{LABELS[f.name]} must be a number."
            continue
        lo, hi = LIMITS[f.name]
        if not lo <= v <= hi:
            problems[f.name] = f"{LABELS[f.name]} must be between {lo:g} and {hi:g} mm."
            continue
        values[f.name] = v
    spec = replace(base, **values)
    if spec.gap_max < spec.gap_min:
        problems["gap_max"] = "The largest gap can't be smaller than the smallest gap."
    if spec.wall_min > spec.wall_target:
        problems["wall_min"] = "The thinnest wall to accept can't be more than the wall to aim for."
    if problems:
        raise SpecError(problems)
    return spec
