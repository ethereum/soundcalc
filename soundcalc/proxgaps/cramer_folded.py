"""
Opt-in Cramer-Folded Capacity-Curve Proximity Gaps Regime.

Implements the exact rational (`fractions.Fraction`) Direct Function-Field
Cramer-Pruning Mutual Correlated Agreement (MCA) bound for s-folded
Reed-Solomon codes (CFR[F_q, gamma, n_leaf, d_coset, s, k]) across arbitrary
characteristic (both prime fields such as KoalaBear and Goldilocks, and binary
fields such as BF64):

1. Zero `theta^r` exponential loss in the subspace-design pruning factor:
   For any target disagreement radius `delta` below the s-folded list-decoding
   capacity `(s - 1) / s * (1 - R)`, Wronskian order `m in {1, ..., s - 1}`,
   and curve degree `ell >= 1`:
       t_min    = ceil((1 - delta) * n_leaf)
       b_det    = ceil(k / (d_coset * s))
       M_eq     = n_leaf * d_coset * (s - m + 1)
       D        = t_min * d_coset * (s - m + 1) - (k - 1)
       M_var    = (m + 1) * D + k - 1
       Delta    = M_var - M_eq

2. Exact minimal interpolation degree `H = H_min >= 0` sharpening:
       H = max(0, floor(ell * m * D / Delta) - ell)
   verified directly against the exact Siegel linear-system surplus inequality:
       (D + k - 1) * (H + ell + 1) + m * D * (H + 1) > M_eq * (H + ell + 1)

3. Bad-challenge numerator over all subspace ranks `r in {0, ..., m - 1}`:
       deg_D = (k - r) * H
       deg_N = (k - r) * H + ell
       Bp    = max(floor((n_leaf - b_det + 1) * deg_N / (t_min - b_det + 1)),
                   (n_leaf - b_det) * ell)
       bad_0 = deg_D + Bp
       bad_r = floor(((delta_0 * r + eta_r) / eta_r) * (deg_D + Bp))  (r >= 1)
   where `theta_eff = t_min / n_leaf`, `delta_0 = 1 - theta_eff`,
   `tau_r = (k - 1) / (n_leaf * d_coset * (s - r + 1))`, and
   `eta_r = theta_eff - tau_r > 0`.

   The single-step MCA error satisfies `eps_1 <= bad / |F|`, with Chen-Zhang /
   Wronskian list-size upper bound `L = m`.

4. Binary-tree interleaved / multilinear folding correction (accidental
   cancellation union bound):
   When folding `B = batch_size >= 2` rows in a binary tree of `B - 1`
   two-to-one folds, each of the `B - 2` non-root internal nodes can exhibit
   accidental error cancellation on up to `L * floor(delta * n_leaf)` challenge
   values. The exact audited multilinear/interleaved folding error is therefore:

       eps_multilinear <= (B - 1) * eps_1 + max(0, B - 2) * L * floor(delta * n_leaf) / |F|

All bound checks run in exact integer and `fractions.Fraction` arithmetic.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction

from soundcalc.common.fields import FieldParams, KOALABEAR_P
from soundcalc.proxgaps.proxgaps_regime import ProximityGapsRegime


# Opt-in 186-bit and 192-bit field presets commonly paired with zero-PoW
# Cramer-Folded WHIR (kept local to avoid mutating soundcalc.common.fields).
KOALABEAR_6 = FieldParams(
    name="KoalaBear⁶",
    p=KOALABEAR_P,
    field_extension_degree=6,
    F=math.pow(KOALABEAR_P, 6),
    two_adicity=24,
)

# Note on binary-field encoding in soundcalc's FieldParams:
# GF(2^64) has characteristic 2 (not prime 2^64) and multiplicative 2-adicity 0.
# Here `p = 1 << 64` stores the base tower subfield order |GF(2^64)| so that
# `p ** field_extension_degree = 2^192` and `base_field_element_size_bits() = 64`,
# while `two_adicity = 32` represents the F_{2^32} additive Cantor-LCH subspace
# dimension available for disjoint multiplicative shift chains in binary-field
# WHIR (not multiplicative 2-adicity).
BF64_3 = FieldParams(
    name="BF64³",
    p=1 << 64,
    field_extension_degree=3,
    F=float(1 << 192),
    two_adicity=32,
)


def _ceil_fraction(value: Fraction) -> int:
    """Exact integer ceiling of a Fraction without floating-point conversion."""
    return -(-value.numerator // value.denominator)


def _floor_fraction(value: Fraction) -> int:
    """Exact integer floor of a Fraction without floating-point conversion."""
    return value.numerator // value.denominator


def _to_exact_fraction(value: Fraction | float | int) -> Fraction:
    """Convert a rational-friendly float/int/Fraction into an exact Fraction."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value, 1)
    # Limit denominator to 2^30 so exact power-of-two rates (e.g. 1/16, 1/32)
    # and clean decimal radii (e.g. 0.69, 0.70) map cleanly without binary noise.
    return Fraction(value).limit_denominator(1 << 30)


@dataclass(frozen=True)
class CramerFoldedBound:
    """
    Exact rational certification witness for one Direct Function-Field
    Cramer-Pruning MCA evaluation.
    """

    m: int
    H: int
    list_size: int
    worst_r: int
    bad_challenges: int
    n_leaf: int
    d_coset: int
    s: int
    k: int
    delta: Fraction
    t_min: int
    ell: int

    def error_fraction(self, field_order: int) -> Fraction:
        """Exact rational MCA error `min(1, bad_challenges / field_order)`."""
        if field_order <= 0:
            raise ValueError(f"field_order must be > 0, got {field_order}")
        return min(Fraction(self.bad_challenges, field_order), Fraction(1, 1))


def cramer_folded_mca_exact(
    n_leaf: int,
    d_coset: int,
    s: int,
    k: int,
    delta: Fraction | float,
    ell: int = 1,
) -> CramerFoldedBound | None:
    """
    Compute the exact rational Direct Function-Field Cramer-Pruning MCA bound
    with minimal `H = H_min >= 0` sharpening on CFR[F_q, gamma, n_leaf, d_coset, s, k].

    Returns the optimal `CramerFoldedBound` minimizing `bad_challenges` over all
    feasible Wronskian orders `m in {1, ..., s - 1}`, or `None` if `delta` is
    infeasible for the given code parameters.
    """
    if n_leaf <= 0 or d_coset <= 0 or s < 2 or k <= 0 or ell <= 0:
        return None

    delta_frac = _to_exact_fraction(delta)
    if not (Fraction(0, 1) < delta_frac < Fraction(1, 1)):
        return None

    t_min = _ceil_fraction((Fraction(1, 1) - delta_frac) * n_leaf)
    pts_per_leaf = d_coset * s
    b_det = (k + pts_per_leaf - 1) // pts_per_leaf
    if t_min <= b_det or t_min > n_leaf:
        return None

    theta_eff = Fraction(t_min, n_leaf)
    delta_0 = Fraction(1, 1) - theta_eff
    best: CramerFoldedBound | None = None

    for m in range(1, s):
        m_eq = n_leaf * d_coset * (s - m + 1)
        deg_d_base = t_min * d_coset * (s - m + 1) - (k - 1)
        if deg_d_base < 1:
            continue

        m_var = (m + 1) * deg_d_base + k - 1
        delta_surplus = m_var - m_eq
        if delta_surplus <= 0:
            continue

        if m >= 2:
            tau_max = Fraction(k - 1, n_leaf * d_coset * (s - m + 2))
            if theta_eff <= tau_max:
                continue

        # Exact minimal H = H_min >= 0 solving the Siegel surplus inequality.
        h_min = max(0, (ell * m * deg_d_base) // delta_surplus - ell)
        assert (
            (deg_d_base + k - 1) * (h_min + ell + 1) + m * deg_d_base * (h_min + 1)
            > m_eq * (h_min + ell + 1)
        ), "Siegel linear-system surplus invariant failed"
        if h_min > 0:
            assert (
                (deg_d_base + k - 1) * (h_min + ell) + m * deg_d_base * h_min
                <= m_eq * (h_min + ell)
            ), "H_min minimality invariant failed"

        worst_bad = h_min + ell
        worst_r = 0
        for r in range(m):
            deg_denom = (k - r) * h_min
            deg_numer = (k - r) * h_min + ell
            step_a = ((n_leaf - b_det + 1) * deg_numer) // (t_min - b_det + 1)
            step_b = (n_leaf - b_det) * ell
            b_prime = max(step_a, step_b)

            if r == 0:
                bad_r = deg_denom + b_prime
            else:
                tau_r = Fraction(k - 1, n_leaf * d_coset * (s - r + 1))
                eta_r = theta_eff - tau_r
                if eta_r <= 0:
                    worst_bad = -1
                    break
                phi_r = (delta_0 * r + eta_r) / eta_r
                bad_r = _floor_fraction(phi_r * (deg_denom + b_prime))

            if bad_r > worst_bad:
                worst_bad = bad_r
                worst_r = r

        if worst_bad < 0:
            continue

        if best is None or worst_bad < best.bad_challenges:
            best = CramerFoldedBound(
                m=m,
                H=h_min,
                list_size=m,
                worst_r=worst_r,
                bad_challenges=worst_bad,
                n_leaf=n_leaf,
                d_coset=d_coset,
                s=s,
                k=k,
                delta=delta_frac,
                t_min=t_min,
                ell=ell,
            )

    return best


class CramerFoldedRegime(ProximityGapsRegime):
    """
    Proximity-gaps / MCA regime for s-folded Reed-Solomon codes using Direct
    Function-Field Cramer-Pruning on the capacity curve.

    Exposes exact `fractions.Fraction` methods (`*_exact`) for zero-float
    auditing alongside the `ProximityGapsRegime` interface.

    Scope note when used with soundcalc's existing plain-RS PCS classes:
    Plugging `CramerFoldedRegime` into `WHIR.get_pcs_security_levels()` or
    `FRI.get_pcs_security_levels()` exercises the s-folded MCA/proximity hooks
    (`delta`, list size `L`, and folding/batching MCA error) only. Soundcalc's
    existing `WHIR` class models plain-RS (`s = 1`) proof sizes (`2^{k_i}` leaf
    elements rather than `s * 2^{k_i}` or coset-packed `s * d_coset` leaves),
    omits the `q * (s - 1) / |F|` folded-bundle slot-batching error term in
    `WHIR._epsilon_shift()`, and shrinks `n_total` per step with `d_coset = 1`.
    End-to-end Folded-RS WHIR proof sizes and shift soundness are modeled by
    `soundcalc.pcs.cramer_folded_whir.CramerFoldedWHIR`.
    """

    def __init__(
        self,
        field: FieldParams,
        folding_param: int = 16,
        delta: Fraction | float | None = None,
        gap_to_capacity: Fraction | float = Fraction(1, 10),
        coset_size: int = 1,
        field_order_exact: int | None = None,
        include_interleaved_cancellation_term: bool = True,
    ):
        super().__init__(field)
        if folding_param < 2:
            raise ValueError(f"folding_param s must be >= 2, got {folding_param}")
        if coset_size < 1:
            raise ValueError(f"coset_size d_coset must be >= 1, got {coset_size}")

        self.folding_param = folding_param
        self.coset_size = coset_size
        self.delta_override = _to_exact_fraction(delta) if delta is not None else None
        self.gap_to_capacity = _to_exact_fraction(gap_to_capacity)
        self.field_order = (
            field_order_exact
            if field_order_exact is not None
            else (field.p ** field.field_extension_degree)
        )
        self.include_interleaved_cancellation_term = (
            include_interleaved_cancellation_term
        )

        if self.delta_override is not None and not (
            Fraction(0, 1) < self.delta_override < Fraction(1, 1)
        ):
            raise ValueError(f"delta must be in (0, 1), got {self.delta_override}")
        if not (Fraction(0, 1) < self.gap_to_capacity < Fraction(1, 1)):
            raise ValueError(
                f"gap_to_capacity must be in (0, 1), got {self.gap_to_capacity}"
            )

    def identifier(self) -> str:
        if self.delta_override is not None:
            return f"CFR(s={self.folding_param},delta={float(self.delta_override):.3f})"
        return f"CFR(s={self.folding_param})"

    def _code_geometry(
        self,
        rate: float | Fraction,
        dimension: int | float,
    ) -> tuple[Fraction, int, int, int]:
        """
        Resolve exact `(rate_frac, n_total, n_leaf, dim_int)` for a code of
        dimension `k` and rate `rho = k / n_total`.

        Accepts integer-valued `float` dimensions because `soundcalc.pcs.fri`
        computes `dimension = trace_length / acc_folding_factor` using float
        division.
        """
        rate_frac = _to_exact_fraction(rate)
        if not (Fraction(0, 1) < rate_frac < Fraction(1, 1)):
            raise ValueError(f"rate must be in (0, 1), got {rate}")
        if isinstance(dimension, bool):
            raise ValueError(f"dimension must be an integer, got {dimension!r}")
        if isinstance(dimension, float):
            if not math.isfinite(dimension) or not dimension.is_integer():
                raise ValueError(f"dimension must be an integer, got {dimension}")
            dim_int = int(dimension)
        elif isinstance(dimension, int):
            dim_int = dimension
        else:
            raise ValueError(f"dimension must be an integer, got {dimension!r}")
        if dim_int <= 0:
            raise ValueError(f"dimension must be > 0, got {dimension}")

        n_total_frac = Fraction(dim_int, 1) / rate_frac
        if n_total_frac.denominator != 1:
            raise ValueError(
                f"dimension / rate must be an integer codeword length, "
                f"got {dim_int} / {rate_frac} = {n_total_frac}"
            )
        n_total = n_total_frac.numerator
        pts_per_leaf = self.folding_param * self.coset_size
        if n_total % pts_per_leaf != 0:
            raise ValueError(
                f"Codeword length n={n_total} must be divisible by "
                f"s * d_coset = {self.folding_param} * {self.coset_size} = {pts_per_leaf}"
            )
        n_leaf = n_total // pts_per_leaf
        return rate_frac, n_total, n_leaf, dim_int

    def get_proximity_parameter_exact(
        self,
        rate: float | Fraction,
        dimension: int | float,
    ) -> Fraction:
        """
        Return the exact rational proximity parameter `delta` for this regime.

        If `delta` was pinned at construction, returns that exact Fraction.
        Otherwise selects a capacity-curve radius
        `((s - 1) / s) * (1 - rate) - gap_to_capacity` (clamped if needed so
        that `cramer_folded_mca_exact` is feasible for the code geometry).
        """
        rate_frac, _, n_leaf, dim_int = self._code_geometry(rate, dimension)
        if self.delta_override is not None:
            return self.delta_override

        s = self.folding_param
        capacity_limit = Fraction(s - 1, s) * (Fraction(1, 1) - rate_frac)
        candidate = capacity_limit - self.gap_to_capacity
        if candidate <= Fraction(0, 1):
            candidate = (Fraction(1, 1) - rate_frac) / 2

        # Step down conservatively only if the finite-length code makes the
        # initial candidate infeasible.
        while candidate > Fraction(0, 1):
            if (
                cramer_folded_mca_exact(
                    n_leaf,
                    self.coset_size,
                    s,
                    dim_int,
                    candidate,
                    ell=1,
                )
                is not None
            ):
                return candidate
            candidate -= Fraction(1, 200)

        raise ValueError(
            f"No feasible Cramer-Folded radius for rate={rate_frac}, "
            f"dimension={dim_int}, s={s}, d_coset={self.coset_size}"
        )

    def get_bound_exact(
        self,
        rate: float | Fraction,
        dimension: int | float,
        ell: int = 1,
    ) -> CramerFoldedBound:
        """
        Compute the exact `CramerFoldedBound` witness for `(rate, dimension, ell)`.
        """
        _, _, n_leaf, dim_int = self._code_geometry(rate, dimension)
        delta_frac = self.get_proximity_parameter_exact(rate, dim_int)
        bound = cramer_folded_mca_exact(
            n_leaf=n_leaf,
            d_coset=self.coset_size,
            s=self.folding_param,
            k=dim_int,
            delta=delta_frac,
            ell=ell,
        )
        if bound is None:
            raise ValueError(
                f"Infeasible Cramer-Folded parameters: n_leaf={n_leaf}, "
                f"d_coset={self.coset_size}, s={self.folding_param}, "
                f"k={dim_int}, delta={delta_frac}, ell={ell}"
            )
        return bound

    def get_error_linear_exact(
        self,
        rate: float | Fraction,
        dimension: int | float,
    ) -> Fraction:
        """Exact rational line / affine MCA error (`ell = 1`)."""
        bound = self.get_bound_exact(rate, dimension, ell=1)
        return bound.error_fraction(self.field_order)

    def get_error_powers_exact(
        self,
        rate: float | Fraction,
        dimension: int | float,
        batch_size: int,
    ) -> Fraction:
        """
        Exact rational parameterized-curve MCA error (`1, r, ..., r^{batch_size-1}`).

        Uses the native curve degree `ell = batch_size - 1` directly inside
        Direct Function-Field Cramer-Pruning (for `batch_size == 2`, `ell = 1`).
        """
        if batch_size < 1:
            raise ValueError(f"batch_size must be >= 1, got {batch_size}")
        if batch_size == 1:
            return Fraction(0, 1)
        bound = self.get_bound_exact(rate, dimension, ell=batch_size - 1)
        return bound.error_fraction(self.field_order)

    def get_error_multilinear_exact(
        self,
        rate: float | Fraction,
        dimension: int | float,
        batch_size: int,
    ) -> Fraction:
        """
        Exact rational binary-tree multilinear / interleaved folding MCA error
        with the binary-tree interleaved folding accidental-cancellation bound:

            eps_ml = (B - 1) * eps_1 + max(0, B - 2) * L * floor(delta * n_leaf) / |F|

        where `B = batch_size` (typically `2^k`), `eps_1` is the single-step
        line MCA error, and `L = m` is the list size.
        """
        if batch_size < 1:
            raise ValueError(f"batch_size must be >= 1, got {batch_size}")
        if batch_size == 1:
            return Fraction(0, 1)

        bound = self.get_bound_exact(rate, dimension, ell=1)
        base_err = (batch_size - 1) * bound.error_fraction(self.field_order)
        if not self.include_interleaved_cancellation_term or batch_size <= 2:
            return min(base_err, Fraction(1, 1))

        # Accidental cancellation union bound over the (B - 2) non-root
        # internal binary-tree nodes.
        max_disagree_leaves = _floor_fraction(bound.delta * bound.n_leaf)
        cancellation_err = Fraction(
            (batch_size - 2) * bound.list_size * max_disagree_leaves,
            self.field_order,
        )
        return min(base_err + cancellation_err, Fraction(1, 1))

    # --- ProximityGapsRegime ABC float/int interface ---

    def get_proximity_parameter(self, rate: float, dimension: int) -> float:
        return float(self.get_proximity_parameter_exact(rate, dimension))

    def get_max_list_size(self, rate: float, dimension: int) -> int:
        return self.get_bound_exact(rate, dimension, ell=1).list_size

    def get_error_linear(self, rate: float, dimension: int) -> float:
        return float(self.get_error_linear_exact(rate, dimension))

    def get_error_powers(self, rate: float, dimension: int, batch_size: int) -> float:
        return float(self.get_error_powers_exact(rate, dimension, batch_size))

    def get_error_multilinear(
        self,
        rate: float,
        dimension: int,
        batch_size: int,
    ) -> float:
        return float(self.get_error_multilinear_exact(rate, dimension, batch_size))
