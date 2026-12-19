"""Where the pockets go.

Magnets: fixed by the spec. Two pockets, floor above the bed, spaced along
the width, midpoint at the centre of the base footprint.

Chip: searched. The order of preference is the spec's own:

  1. over the magnets, at the smallest gap, with full-thickness walls
  2. anywhere at that height (horizontal moves come before raising it)
  3. the same two tries one step higher, and so on up to the largest gap
  4. if full walls are impossible everywhere: the thickest spot there is,
     accepted with a warning as long as it clears the minimum wall
  5. otherwise it does not fit, and the best attempt is reported

"Over the magnets" means the chip pocket's whole footprint lies inside the
combined footprint of the two magnet pockets.

Within a try the position chosen is the one with the thickest thinnest wall,
which centres the chip in the figure's thickness whenever the front and back
walls are the tight ones. Ties go to the spot nearest the magnets.
"""
from __future__ import annotations

from dataclasses import dataclass, field as dc_field

import numpy as np

from .field import OUTSIDE, Field
from .measure import Measurer, SideWalls
from .spec import WALL_CAP, Spec

# A measured wall within this of a threshold counts as meeting it. Five
# microns is measurement noise, and the magnet floor sits exactly on the
# default wall target by design.
TOL = 0.005
GAP_STEP = 0.25
# A grid estimate this many voxels short of a threshold is still worth
# measuring exactly; anything further off is not.
GRID_SLACK = 0.75
SNAP = 0.05


@dataclass
class Pocket:
    key: str
    kind: str                       # "magnet" | "chip"
    label: str
    x: float
    y: float
    z0: float
    radius: float
    height: float
    wall: float = 0.0               # exact thinnest wall, capped at WALL_CAP
    sides: SideWalls | None = None

    @property
    def z1(self) -> float:
        return self.z0 + self.height

    @property
    def center(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z0 + self.height / 2)


@dataclass
class MagnetOutcome:
    pockets: list[Pocket]
    wall: float
    solid_fraction: float
    better: dict | None = None      # {"dx", "dy", "wall"} if shifting the pair would help


@dataclass
class ChipOutcome:
    pocket: Pocket | None
    gap: float | None
    tier: str                       # over_magnets | moved | raised | raised_moved | relaxed | none
    wall: float
    best_effort: dict | None = None         # when it doesn't fit: x, y, gap, wall
    thicker_elsewhere: dict | None = None   # x, y, wall (grid estimate)
    tried: dict = dc_field(default_factory=dict)


class Placer:
    def __init__(self, fld: Field, measurer: Measurer, spec: Spec, quick: bool = False):
        """`quick` answers from the simplified surface only. It is for the
        what-size-would-fit search, where a real run follows anyway."""
        self.f = fld
        self.m = measurer
        self.s = spec
        self.quick = quick
        self.X, self.Y = np.meshgrid(fld.xs, fld.ys)
        self.half = spec.magnet_spacing / 2
        self.mid_dist = np.hypot(self.X, self.Y)
        self.seg_dist = np.hypot(np.maximum(np.abs(self.X) - self.half, 0.0), self.Y)
        self.zone_r = max(spec.magnet_radius - spec.chip_radius, 0.0)
        self._maps: dict[float, np.ndarray] = {}

    # ---- membership tests on exact coordinates ---------------------------
    def in_zone(self, x: float, y: float) -> bool:
        return float(np.hypot(max(abs(x) - self.half, 0.0), y)) <= self.zone_r + 1e-9

    def in_reach(self, x: float, y: float) -> bool:
        return float(np.hypot(x, y)) <= self.s.chip_max_offset + 1e-9

    # ---- magnets ---------------------------------------------------------
    def magnets(self) -> MagnetOutcome:
        s = self.s
        pockets = [
            Pocket("magnet_left", "magnet", "Magnet 1 (left)", -self.half, 0.0, s.magnet_floor, s.magnet_radius, s.magnet_height),
            Pocket("magnet_right", "magnet", "Magnet 2 (right)", self.half, 0.0, s.magnet_floor, s.magnet_radius, s.magnet_height),
        ]
        for p in pockets:
            p.wall = self.m.wall(p.x, p.y, p.z0, p.radius, p.height)
        wall = min(p.wall for p in pockets)
        frac = float(np.mean([
            self.f.solid_fraction(p.x, p.y, p.z0, p.height, p.radius) for p in pockets
        ]))
        out = MagnetOutcome(pockets, wall, frac)
        if wall < min(s.wall_target, s.magnet_floor) - TOL:
            out.better = self._better_magnet_spot(wall)
        return out

    def _better_magnet_spot(self, current: float) -> dict | None:
        s, f = self.s, self.f
        single = f.wall_map(s.magnet_radius, s.magnet_floor, s.magnet_height)
        n = int(round(self.half / f.pitch))
        pair = np.full_like(single, OUTSIDE)
        if n == 0:
            pair = single
        elif single.shape[1] > 2 * n:
            pair[:, n:-n] = np.minimum(single[:, : -2 * n], single[:, 2 * n:])
        pair = np.where(self.mid_dist <= 12.0, pair, OUTSIDE)
        best = float(pair.max())
        if best <= 0 or best < current + 0.2:
            return None
        band = pair >= best - max(0.05, 0.5 * f.pitch)
        j, i = np.unravel_index(np.argmin(np.where(band, self.mid_dist, np.inf)), pair.shape)
        dx, dy = float(f.xs[i]), float(f.ys[j])
        w = min(
            self.m.wall(dx - self.half, dy, s.magnet_floor, s.magnet_radius, s.magnet_height),
            self.m.wall(dx + self.half, dy, s.magnet_floor, s.magnet_radius, s.magnet_height),
        )
        if w < current + 0.2 or w < s.wall_min:
            return None
        return {"dx": round(dx, 1), "dy": round(dy, 1), "wall": w}

    # ---- chip ------------------------------------------------------------
    def _map(self, gap: float) -> np.ndarray:
        key = round(gap, 4)
        if key not in self._maps:
            s = self.s
            self._maps[key] = self.f.wall_map(s.chip_radius, s.magnet_top + gap, s.chip_height)
        return self._maps[key]

    def _candidates(self, wmap: np.ndarray, mask: np.ndarray, n: int = 3) -> list[tuple[float, float, float]]:
        """Up to n separate best spots on the grid: (x, y, estimated wall)."""
        f = self.f
        work = np.where(mask, wmap, OUTSIDE)
        tol = max(0.05, 0.5 * f.pitch)
        out = []
        for _ in range(n):
            vmax = float(work.max())
            if vmax <= 0:
                break
            band = work >= vmax - tol
            j, i = np.unravel_index(np.argmin(np.where(band, self.mid_dist, np.inf)), work.shape)
            out.append((float(f.xs[i]), float(f.ys[j]), float(work[j, i])))
            work = np.where(np.hypot(self.X - f.xs[i], self.Y - f.ys[j]) < 2.5, OUTSIDE, work)
        return out

    def _refine(self, x: float, y: float, z0: float, allowed, limit: float = WALL_CAP) -> tuple[float, float, float]:
        """Polish a grid position against real measurement (pattern search),
        then measure the result exactly. `limit` caps how thick a wall is
        worth telling apart; lower is faster."""
        s = self.s
        loc = self.m.local(x, y, z0, s.chip_radius, s.chip_height)
        best = loc.fast(x, y, limit)
        step = self.f.pitch / 2
        dirs = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
        while step >= 0.02 and best < limit - 1e-6:
            for _ in range(10):
                trials = [(x + dx * step, y + dy * step) for dx, dy in dirs]
                trials = [t for t in trials if allowed(*t)]
                if not trials:
                    break
                # Only walls up to a little over the best so far matter here.
                look = min(limit, best + 0.6)
                walls = [loc.fast(*t, look) for t in trials]
                k = int(np.argmax(walls))
                if walls[k] <= best + 0.004:
                    break
                (x, y), best = trials[k], walls[k]
                if best >= limit - 1e-6:
                    break
            step /= 2
        return x, y, (best if self.quick else loc.wall(x, y, limit))

    def _settle(self, x: float, y: float, z0: float, w: float, allowed, floor: float, zone: bool = False) -> tuple[float, float, float]:
        """Tidy a chosen position without making it worse: centre it front to
        back in the material, then snap to round coordinates. `w` and the
        returned wall are exact measurements."""
        s, f = self.s, self.f
        start = (x, y, w)
        loc = self.m.local(x, y, z0, s.chip_radius, s.chip_height, travel=4.0)

        def take(px, py, slack):
            nonlocal x, y, w
            if (abs(px - x) < 1e-9 and abs(py - y) < 1e-9) or not allowed(px, py):
                return
            wn = loc.wall(px, py)
            if wn >= w - slack and wn >= floor:
                x, y, w = px, py, wn

        # Centre in the run of solid material front-to-back at this X.
        col = f.column(z0, s.chip_height)
        if col is not None:
            j, i = f.index(x, y)
            inside = col[:, i] > 0
            if inside[j]:
                lo = j
                while lo > 0 and inside[lo - 1]:
                    lo -= 1
                hi = j
                while hi < len(inside) - 1 and inside[hi + 1]:
                    hi += 1
                yc = float((f.ys[lo] + f.ys[hi]) / 2)
                if zone:
                    # Stay over the magnets: go as far toward centre as that allows.
                    yc = float(np.clip(yc, -self.zone_r, self.zone_r))
                if abs(yc - y) >= 0.1:
                    take(x, yc, 0.005)

        # Snap to zero where that's nearly where it is, then to a 0.05 grid.
        if abs(x) <= 0.3 and abs(y) <= 0.3:
            take(0.0, 0.0, 0.01)
        if abs(x) <= 0.3:
            take(0.0, y, 0.01)
        if abs(y) <= 0.3:
            take(x, 0.0, 0.01)
        take(round(x / SNAP) * SNAP, round(y / SNAP) * SNAP, 0.01)
        if w < floor:
            x, y, w = start
        return round(x, 4), round(y, 4), w

    def fits(self, wall: float) -> bool:
        """Is there any placement at all where every pocket gets `wall`?
        Measured exactly, but only as far as needed to answer yes or no."""
        s, f = self.s, self.f
        limit = min(WALL_CAP, wall + 0.3)
        for sx in (-self.half, self.half):
            loc = self.m.local(sx, 0.0, s.magnet_floor, s.magnet_radius, s.magnet_height, travel=0.0)
            w = loc.fast(sx, 0.0, limit) if self.quick else loc.wall(sx, 0.0, limit)
            # The floor under a magnet is set by the spec, not judged by it.
            if w < min(wall, s.magnet_floor) - TOL:
                return False
        gaps = [float(g) for g in np.arange(s.gap_min, s.gap_max + 1e-9, GAP_STEP * 2)]
        if not gaps or gaps[-1] < s.gap_max - 1e-9:
            gaps.append(float(s.gap_max))
        reach = self.mid_dist <= s.chip_max_offset + 0.5 * f.pitch
        slack = GRID_SLACK * f.pitch
        for gap in gaps:
            for cx, cy, est in self._candidates(self._map(gap), reach, n=2):
                if est < wall - slack:
                    break
                if self._refine(cx, cy, s.magnet_top + gap, self.in_reach, limit)[2] >= wall - TOL:
                    return True
        return False

    def chip(self) -> ChipOutcome:
        s, f = self.s, self.f
        gaps = [float(g) for g in np.arange(s.gap_min, s.gap_max + 1e-9, GAP_STEP)]
        if not gaps or gaps[-1] < s.gap_max - 1e-9:
            gaps.append(float(s.gap_max))
        reach = self.mid_dist <= s.chip_max_offset + 0.5 * f.pitch
        zone = (self.seg_dist <= self.zone_r + 0.5 * f.pitch) & reach
        tries = (("zone", zone, self.in_zone), ("any", reach, self.in_reach))
        slack = GRID_SLACK * f.pitch
        tried: dict = {"gaps": len(gaps), "measured": 0}

        def pocket_at(x, y, gap, w):
            return Pocket("chip", "chip", "Chip", x, y, s.magnet_top + gap, s.chip_radius, s.chip_height, wall=w)

        # 1-3: full walls, lowest gap first; over the magnets before elsewhere.
        for gi, gap in enumerate(gaps):
            z0 = s.magnet_top + gap
            wmap = self._map(gap)
            for kind, mask, allowed in tries:
                for cx, cy, est in self._candidates(wmap, mask):
                    if est < s.wall_target - slack:
                        break
                    tried["measured"] += 1
                    x, y, w = self._refine(cx, cy, z0, allowed)
                    if w < s.wall_target - TOL:
                        continue
                    x, y, w = self._settle(x, y, z0, w, allowed, s.wall_target - TOL, zone=kind == "zone")
                    tier = {
                        (False, "zone"): "over_magnets", (False, "any"): "moved",
                        (True, "zone"): "raised", (True, "any"): "raised_moved",
                    }[(gi > 0, kind)]
                    out = ChipOutcome(pocket_at(x, y, gap, w), gap, tier, w, tried=tried)
                    if kind == "zone" and w < WALL_CAP - 0.5:
                        other = self._candidates(wmap, reach, n=1)
                        if other and other[0][2] >= w + 0.5:
                            out.thicker_elsewhere = {"x": other[0][0], "y": other[0][1], "wall": other[0][2]}
                    return out

        # 4: thickest spot anywhere in range.
        pool = []
        for gap in gaps:
            wmap = self._map(gap)
            for kind, mask, allowed in tries:
                for cx, cy, est in self._candidates(wmap, mask, n=1):
                    pool.append((est, -gap, kind == "zone", cx, cy, allowed))
        pool.sort(key=lambda t: (-round(t[0], 2), -t[1], not t[2]))
        results = []
        seen: list[tuple[float, float, float]] = []
        for est, neg_gap, is_zone, cx, cy, allowed in pool:
            gap = -neg_gap
            if any(abs(gap - g) < 1e-9 and np.hypot(cx - px, cy - py) < 1.0 for g, px, py in seen):
                continue
            seen.append((gap, cx, cy))
            tried["measured"] += 1
            x, y, w = self._refine(cx, cy, s.magnet_top + gap, allowed)
            results.append((w, gap, is_zone, x, y, allowed))
            if len(results) >= 4:
                break
        if not results:
            return ChipOutcome(None, None, "none", 0.0, tried=tried)
        top = max(r[0] for r in results)
        near = [r for r in results if r[0] >= top - 0.03]
        near.sort(key=lambda r: (r[1], not r[2], np.hypot(r[3], r[4])))
        w, gap, is_zone, x, y, allowed = near[0]
        if w >= s.wall_min - TOL:
            x, y, w = self._settle(x, y, s.magnet_top + gap, w, allowed, s.wall_min - TOL, zone=is_zone)
            return ChipOutcome(pocket_at(x, y, gap, w), gap, "relaxed", w, tried=tried)
        return ChipOutcome(None, None, "none", w, best_effort={"x": x, "y": y, "gap": gap, "wall": w}, tried=tried)


# ---------------------------------------------------------------------------
# Would it fit if the model were bigger?
# ---------------------------------------------------------------------------
def fits_on_grid(fld: Field, spec: Spec, scale: float, wall: float, margin_voxels: float = 0.0) -> bool:
    """Grid-only check that everything fits with `wall` if the model were
    `scale` times its size. Scaling the model up by s is the same as scaling
    every pocket dimension down by s and leaving the model alone."""
    sp = spec.scaled(1.0 / scale)
    need = wall / scale + margin_voxels * fld.pitch
    half = sp.magnet_spacing / 2
    # The floor under the magnets is fixed by the spec (it usually equals the
    # wall target exactly), so judge the magnets by their side and top walls:
    # start the column far enough above the bed that the bed isn't what's near.
    m_lo = max(sp.magnet_floor, need + 1.5 * fld.pitch)
    if m_lo >= sp.magnet_top:
        return False
    wm = fld.wall_map(sp.magnet_radius, m_lo, sp.magnet_top - m_lo)
    for sx in (-half, half):
        j, i = fld.index(sx, 0.0)
        if wm[j, i] < need:
            return False
    xs, ys = fld.xs, fld.ys
    reach = np.hypot(xs[None, :], ys[:, None]) <= sp.chip_max_offset
    if not reach.any():
        return False
    for gap in np.linspace(sp.gap_min, sp.gap_max, 7):
        wc = fld.wall_map(sp.chip_radius, sp.magnet_top + gap, sp.chip_height)
        if float(wc[reach].max()) >= need:
            return True
    return False


def fits_exactly(fld: Field, measurer: Measurer, spec: Spec, scale: float, wall: float) -> bool:
    """The real placement test, measured (not estimated from the grid), as if
    the model were `scale` times its size. Nothing is rebuilt: a model scaled up by s with
    pockets of size d has the same walls, times s, as this model with
    pockets of size d / s."""
    return Placer(fld, measurer, spec.scaled(1.0 / scale), quick=True).fits(wall / scale)


def smallest_fitting_scale(fld: Field, measurer: Measurer, spec: Spec, wall: float, s_max: float = 2.5) -> float | None:
    """Smallest enlargement, to the percent, at which every pocket gets at
    least `wall`. The grid gives a first guess; exact measurement decides."""
    guess = first_fitting_scale(fld, spec, wall, s_max)
    if guess is None:
        return None

    def ok(x: float) -> bool:
        return fits_exactly(fld, measurer, spec, x, wall)

    hi = guess
    if not ok(hi):
        for _ in range(10):
            hi += 0.02
            if hi > s_max or ok(hi):
                break
        if hi > s_max or not ok(hi):
            return None
    lo = max(1.0, hi - 0.16)
    for _ in range(4):
        if lo <= 1.0 or not ok(lo):
            break
        hi, lo = lo, max(1.0, lo - 0.16)
    while hi - lo > 0.0101:
        mid = round((hi + lo) / 2, 4)
        if ok(mid):
            hi = mid
        else:
            lo = mid
    # One percent of headroom, so a fresh run at that size isn't on a knife edge.
    return float(np.ceil((hi + 0.01) * 100 - 1e-9) / 100)


def first_fitting_scale(fld: Field, spec: Spec, wall: float, s_max: float = 2.5) -> float | None:
    """Smallest enlargement (as a factor > 1) at which the grid says the
    pockets fit with `wall`, or None if nothing up to s_max does."""
    coarse = fld.coarse()
    s = 1.02
    hit = None
    while s <= s_max + 1e-9:
        if fits_on_grid(coarse, spec, s, wall):
            hit = s
            break
        s += 0.02
    if hit is None:
        return None
    # Walk back down on the full-resolution field to the edge of this window,
    # then up until the finer check agrees.
    s = hit
    while s - 0.01 > 1.0 and fits_on_grid(fld, spec, s - 0.01, wall):
        s -= 0.01
    while s <= s_max and not fits_on_grid(fld, spec, s, wall):
        s += 0.01
    if s > s_max:
        return None
    return float(np.ceil(s * 100 - 1e-9) / 100)
