"""
First-class Cramer-Folded WHIR / STIR Polynomial Commitment Scheme (`PCS`).

Models end-to-end folded Reed-Solomon (FRS) WHIR and STIR commitments in 100%
exact rational (`fractions.Fraction`) arithmetic, including:

1. Direct Function-Field Cramer-Pruning Mutual Correlated Agreement (MCA) on
   CFR[F_q, gamma, n_leaf, d_coset, s, k] with minimal interpolation degree
   `H = H_min >= 0` (reusing `cramer_folded_mca_exact`) for `s >= 2` rounds,
   paired with exact rational `[LXYZ26]` (arXiv:2610.39256, Theorem 4.1) or
   `[BCIKS20]` (Theorem 4.1) Johnson/UD bounds on `s = 1` plain-RS tail rounds.
2. Binary-tree interleaved folding accidental-cancellation bound:
       fold_bad = (2^k - 1) * bad_1 + max(0, 2^k - 2) * L * floor(delta * n_leaf)
   and the list-size non-degeneracy guard `|F| > L * (L + 1) / 2 * (2^k - 1)`.
3. Folded-bundle slot-batching error `L_next * q * (s - 1) / |F|` on non-final
   folded rounds (`s >= 2`), OOD collision error (exact `Fraction`, supporting
   both WHIR/STIR folded OOD and per-row interleaved OOD), sumcheck soundness
   `L * (d_c - 1) * k / |F|`, shift/constraint batching error `L_next * (s_ood + q) / |F|`
   (accounting for the incoming sumcheck claim plus `s_ood` OOD and `q` shift
   evaluations), STIR incoming 2-term degree-correction MCA and degree-correction
   feasibility check, and exact query soundness `(1 - delta)^q / 2^{pow_bits}`.
4. Exact folded Merkle multi-proof sizing (both worst-case and expected) with
   `s`-factor leaf packing (`tuple_size = d_i * s_i * batch_mult`), Merkle
   roots, OOD evaluations, sumcheck polynomials, final polynomial, and optional
   wire-framing overhead.

All soundness inequalities and totals are evaluated in exact `Fraction`
arithmetic with zero floating-point rounding in any bound.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache

from soundcalc.common.fields import (
    GOLDILOCKS_3,
    KOALABEAR_5,
    FieldParams,
)
from soundcalc.common.utils import (
    KIB,
    get_size_of_merkle_multi_proof_bits,
)
from soundcalc.pcs.pcs import PCS
from soundcalc.proxgaps.cramer_folded import (
    BF64_3,
    KOALABEAR_6,
    CramerFoldedRegime,
    cramer_folded_mca_exact,
)
from soundcalc.proxgaps.proxgaps_regime import ProximityGapsRegime


# Opt-in binary-field presets for 128-bit and 192-bit binary tower schedules.
# As documented for `BF64_3` in `cramer_folded.py`, `p` stores the base tower
# subfield order (2^64 or 2^32) so `p ** field_extension_degree == |F_ext|`
# and `base_field_element_size_bits()` gives the wire bit width, while
# `two_adicity` denotes the additive Cantor-LCH subspace dimension.
BF64_2 = FieldParams(
    name="BF64²",
    p=1 << 64,
    field_extension_degree=2,
    F=float(1 << 128),
    two_adicity=32,
)

B32_6 = FieldParams(
    name="B32⁶",
    p=1 << 32,
    field_extension_degree=6,
    F=float(1 << 192),
    two_adicity=32,
)


def _ceil_fraction(value: Fraction) -> int:
    """Exact integer ceiling of a Fraction without floating-point conversion."""
    return -(-value.numerator // value.denominator)


def _floor_fraction(value: Fraction) -> int:
    """Exact integer floor of a Fraction without floating-point conversion."""
    return value.numerator // value.denominator


def _ceil_sqrt_int(n: int) -> int:
    """Exact integer ceiling of sqrt(n) for n >= 0."""
    if n <= 0:
        return 0
    return math.isqrt(n - 1) + 1


def _exact_log2_int(value: int) -> float:
    if value <= 0:
        return 0.0
    bit_len = value.bit_length()
    if bit_len <= 1020:
        return math.log2(value)
    shift = bit_len - 53
    return shift + math.log2(value >> shift)


def _exact_neg_log2_fraction(value: Fraction) -> float:
    if value <= 0:
        return math.inf
    return _exact_log2_int(value.denominator) - _exact_log2_int(value.numerator)


def _exact_bits_floor(value: Fraction) -> int:
    """Exact floor(-log2(value)) for a positive Fraction."""
    if value <= 0:
        return 10**9
    if value >= 1:
        return 0
    # Find largest integer k >= 0 with value <= 2^{-k}, i.e., num * 2^k <= den.
    k = max(0, value.denominator.bit_length() - value.numerator.bit_length() - 1)
    while (value.numerator << (k + 1)) <= value.denominator:
        k += 1
    while k > 0 and (value.numerator << k) > value.denominator:
        k -= 1
    return k


def _merkle_siblings_worst(height: int, queries: int) -> int:
    """Exact worst-case deduplicated Merkle sibling count for `queries` leaves."""
    if queries <= 0 or height <= 0 or queries >= (1 << height):
        return 0
    top = (queries - 1).bit_length()
    if top >= height:
        return (1 << height) - queries
    return queries * (height - top) + ((1 << top) - queries)


@lru_cache(maxsize=None)
def lxyz26_rs_mca_exact(
    n_tot: int,
    k: int,
    delta_num: int,
    delta_den: int,
    ell: int = 1,
) -> tuple[int, int] | None:
    """
    Exact rational `[LXYZ26]` (arXiv:2610.39256, Theorem 4.1) genus-0 plain
    Reed-Solomon Johnson-bound MCA.

    Enforces exact integer Guruswami-Sudan vanishing `s * (N - e) > N_int` and
    exact Siegel variable surplus before returning `(bad_challenges, L_J)`.
    """
    if k < 1 or k >= n_tot or delta_num <= 0 or delta_num >= delta_den:
        return None
    e = (delta_num * n_tot) // delta_den
    if (n_tot - e) ** 2 <= k * n_tot or n_tot - k - e <= 0:
        return None

    denom_j = Fraction((n_tot - e) ** 2, n_tot) - k
    l_j = _ceil_fraction(Fraction(n_tot - k, 1) / denom_j)

    rho_f = k / n_tot
    eta_f = 1.0 - math.sqrt(rho_f) - (e / n_tot)
    if eta_f <= 1e-6:
        return None

    s_int = math.ceil(2.0 * math.sqrt(rho_f) / eta_f) + 2
    n_int = _ceil_sqrt_int((s_int + 1) * (s_int + 1) * k * n_tot) - 1
    d_y = n_int // k
    if d_y < 1:
        return None

    d_z = ell * s_int * d_y
    n_vars = sum(n_int - j * k + 1 for j in range(d_y + 1))
    n_eqs = n_tot * s_int * (s_int + 1) // 2
    if s_int * (n_tot - e) <= n_int or n_vars * (d_z + 1) <= n_eqs * (d_z + ell * d_y + 1):
        return None

    be_frac = (
        (2 * d_y + 1) * d_z
        + Fraction(n_tot - k, n_tot - k - e) * (4 * k * d_y * d_z + ell * d_y)
        + ell * d_y * (e + 1)
    )
    return _ceil_fraction(be_frac), l_j


@lru_cache(maxsize=None)
def bciks20_rs_mca_exact(
    n_tot: int,
    k: int,
    delta_num: int,
    delta_den: int,
) -> tuple[int, int] | None:
    """
    Exact rational `[BCIKS20]` (Theorem 4.1) plain Reed-Solomon MCA:
    - Unique Decoding (`delta < (1 - R) / 2`): `bad = N`, `L = 1`.
    - Johnson Bound (`(1 - delta)^2 > R`): `(m + 1/2)^7 / (3 * R^{3/2}) * N^2`
      with a certified rational upper bound on `sqrt(1 / R)`.
    """
    if k < 1 or k >= n_tot or delta_num <= 0 or delta_num >= delta_den:
        return None
    rate = Fraction(k, n_tot)
    delta_frac = Fraction(delta_num, delta_den)
    if delta_frac < (Fraction(1, 1) - rate) / 2:
        return n_tot, 1

    theta = Fraction(1, 1) - delta_frac
    if theta * theta <= rate:
        return None

    m = 3
    while (2 * m + 1) ** 2 * rate > (2 * m) ** 2 * theta * theta:
        m += 1
        if m > 300:
            return None

    m_half = Fraction(2 * m + 1, 2)
    r_inv = Fraction(1, 1) / rate
    # Certified rational upper bound on sqrt(1 / R) accurate to 10^{-12}.
    scaled = _ceil_fraction(r_inv * (10**24))
    sqrt_r_inv_ub = Fraction(math.isqrt(scaled) + 1, 10**12)
    assert sqrt_r_inv_ub * sqrt_r_inv_ub >= r_inv
    bad_frac = (m_half**7) * r_inv * sqrt_r_inv_ub * n_tot * n_tot / 3
    return _ceil_fraction(bad_frac), 2 * m


@dataclass(frozen=True)
class CramerFoldedRound:
    """
    Single round specification for `CramerFoldedWHIR` (or STIR mode).

    Attributes:
        log_inv_rate: Base-2 log of inverse code rate `log2(1 / R_i)` for this round.
        folding_factor: Logarithmic folding factor `k_i` (folding arity `d_i = 2^{k_i}`).
        folding_param: FRS bundle size `s_i` (`s_i >= 2` for Cramer-Folded RS,
            `s_i = 1` for a plain-RS tail round).
        delta: Exact rational proximity parameter `delta_i in (0, 1)`.
        num_queries: Number of Merkle leaf queries `q_i` opened in this round.
        interleaved: If True, encodes `2^{k_i}` interleaved rows with `d_coset = 1`
            and applies the binary-tree interleaved folding accidental-cancellation bound.
            If False, performs `k_i` sequential coset-packed folds (`d_coset = d_i >> step`).
        pow_bits_commit: Proof-of-Work grinding bits applied to commit/folding checks.
        pow_bits_query: Proof-of-Work grinding bits applied to query checks.
        num_ood_samples: Out-of-Domain samples `s_ood` for this round.
    """

    log_inv_rate: int
    folding_factor: int
    folding_param: int
    delta: Fraction
    num_queries: int
    interleaved: bool = False
    pow_bits_commit: int = 0
    pow_bits_query: int = 0
    num_ood_samples: int = 2

    def __post_init__(self) -> None:
        if self.log_inv_rate <= 0:
            raise ValueError(f"log_inv_rate must be > 0, got {self.log_inv_rate}")
        if self.folding_factor <= 0:
            raise ValueError(f"folding_factor must be > 0, got {self.folding_factor}")
        if self.folding_param < 1:
            raise ValueError(f"folding_param must be >= 1, got {self.folding_param}")
        if not isinstance(self.delta, Fraction):
            raise TypeError(f"delta must be an exact Fraction, got {type(self.delta).__name__}")
        if not (Fraction(0, 1) < self.delta < Fraction(1, 1)):
            raise ValueError(f"delta must be in (0, 1), got {self.delta}")
        if self.num_queries <= 0:
            raise ValueError(f"num_queries must be > 0, got {self.num_queries}")
        if self.pow_bits_commit < 0 or self.pow_bits_query < 0:
            raise ValueError("PoW grinding bits must be >= 0")
        if self.num_ood_samples < 0:
            raise ValueError(f"num_ood_samples must be >= 0, got {self.num_ood_samples}")


@dataclass(frozen=True)
class CramerFoldedWHIRConfig:
    """
    Configuration for `CramerFoldedWHIR` (supporting WHIR and STIR modes).
    """

    name: str
    field: FieldParams
    log_degree: int
    rounds: tuple[CramerFoldedRound, ...]
    hash_size_bits: int = 256
    batch_size: int = 1
    power_batching: bool = True
    grinding_batching_phase: int = 0
    constraint_degree: int = 3
    protocol_mode: str = "whir"
    rs_mca_model: str = "lxyz26"
    ood_mode: str = "folded"
    include_final_ood: bool = False
    include_interleaved_cancellation: bool = True
    byte_aligned_elements: bool = True
    header_bytes: int = 0
    per_round_framing_bytes: int = 0
    pow_nonce_bytes: int = 0
    shift_batch_extra: int = 0
    field_order_exact: int | None = None
    target_bits: int = 128

    def __post_init__(self) -> None:
        if not self.rounds:
            raise ValueError("CramerFoldedWHIRConfig requires at least one round")
        if self.log_degree <= 0:
            raise ValueError(f"log_degree must be > 0, got {self.log_degree}")
        if self.hash_size_bits <= 0 or self.hash_size_bits % 8 != 0:
            raise ValueError(
                f"hash_size_bits must be a positive multiple of 8, got {self.hash_size_bits}"
            )
        if self.batch_size < 1:
            raise ValueError(f"batch_size must be >= 1, got {self.batch_size}")
        if self.grinding_batching_phase < 0:
            raise ValueError("grinding_batching_phase must be >= 0")
        if self.constraint_degree < 3:
            raise ValueError(
                f"constraint_degree must be >= 3 per WHIR Construction 5.1, got {self.constraint_degree}"
            )
        if self.protocol_mode not in ("whir", "stir"):
            raise ValueError(f"protocol_mode must be 'whir' or 'stir', got {self.protocol_mode!r}")
        if self.rs_mca_model not in ("lxyz26", "bciks20"):
            raise ValueError(f"rs_mca_model must be 'lxyz26' or 'bciks20', got {self.rs_mca_model!r}")
        if self.ood_mode not in ("folded", "per_row"):
            raise ValueError(f"ood_mode must be 'folded' or 'per_row', got {self.ood_mode!r}")
        total_fold = sum(r.folding_factor for r in self.rounds)
        if total_fold > self.log_degree:
            raise ValueError(
                f"Total folding reduction {total_fold} exceeds log_degree {self.log_degree}"
            )
        if self.target_bits <= 0:
            raise ValueError(f"target_bits must be > 0, got {self.target_bits}")


@dataclass(frozen=True)
class CramerFoldedRoundAudit:
    """Exact rational per-round soundness and proof-size audit witness."""

    round_index: int
    log_degree: int
    log_inv_rate: int
    folding_factor: int
    folding_param: int
    interleaved: bool
    n_total: int
    n_leaf: int
    tree_height: int
    delta: Fraction
    num_queries: int
    h_min: int
    list_size: int
    fold_bad: int
    cancellation_bad: int
    fold_error: Fraction
    fold_error_no_pow: Fraction
    sumcheck_error: Fraction
    sumcheck_error_no_pow: Fraction
    ood_error: Fraction
    ood_error_no_pow: Fraction
    slot_batch_error: Fraction
    slot_batch_error_no_pow: Fraction
    shift_batch_error: Fraction
    shift_batch_error_no_pow: Fraction
    query_error: Fraction
    query_error_no_pow: Fraction
    commit_error: Fraction
    commit_error_no_pow: Fraction
    pow_bits_commit: int
    pow_bits_query: int
    ood_count: int
    leaf_bits: int
    merkle_wc_bits: int
    merkle_expected_bits: int
    overhead_bits: int


@dataclass(frozen=True)
class CramerFoldedWHIRAudit:
    """Exact rational full-protocol soundness and proof-size audit witness."""

    name: str
    protocol_mode: str
    field_name: str
    log_degree: int
    log_degree_final: int
    target_bits: int
    passed: bool
    eps_commit: Fraction
    eps_query: Fraction
    eps_total: Fraction
    eps_total_no_pow: Fraction
    commit_bits: float
    query_bits: float
    overall_bits: float
    min_round_rbr_bits: float
    worst_case_bits: int
    expected_bits: int
    worst_case_kib: float
    expected_kib: float
    total_queries: int
    max_pow_bits: int
    rounds: tuple[CramerFoldedRoundAudit, ...]


def _field_element_bits(field: FieldParams, byte_aligned: bool) -> tuple[int, int]:
    """Return `(base_elem_bits, ext_elem_bits)` for wire/transcript sizing."""
    raw_base = field.base_field_element_size_bits()
    if byte_aligned:
        base_bits = ((raw_base + 7) // 8) * 8
    else:
        base_bits = raw_base
    return base_bits, base_bits * field.field_extension_degree


class CramerFoldedWHIR(PCS):
    """
    First-class end-to-end Cramer-Folded WHIR / STIR Polynomial Commitment Scheme.

    Subclasses `soundcalc.pcs.pcs.PCS` and computes both exact rational
    (`fractions.Fraction`) round-by-round soundness and exact folded Merkle
    multi-proof sizes (worst-case and expected) with `s`-factor leaf packing.
    """

    label = "Cramer-Folded WHIR"

    def __init__(self, config: CramerFoldedWHIRConfig):
        self.config = config
        self.name = config.name
        self.field = config.field
        self.hash_size_bits = config.hash_size_bits
        self.log_degree = config.log_degree
        self.rounds = config.rounds
        self.num_iterations = len(config.rounds)
        self.folding_factors = [r.folding_factor for r in config.rounds]
        self.folding_params = [r.folding_param for r in config.rounds]
        self.num_queries = [r.num_queries for r in config.rounds]
        self.batch_size = config.batch_size
        self.power_batching = config.power_batching
        self.multilinear_batching = False
        self.grinding_batching_phase = config.grinding_batching_phase
        self.constraint_degree = config.constraint_degree
        self.protocol_mode = config.protocol_mode
        self.rs_mca_model = config.rs_mca_model
        self.ood_mode = config.ood_mode
        self.include_final_ood = config.include_final_ood
        self.include_interleaved_cancellation = config.include_interleaved_cancellation
        self.byte_aligned_elements = config.byte_aligned_elements
        self.header_bytes = config.header_bytes
        self.per_round_framing_bytes = config.per_round_framing_bytes
        self.pow_nonce_bytes = config.pow_nonce_bytes
        self.shift_batch_extra = config.shift_batch_extra
        self.target_bits = config.target_bits
        self.field_order = (
            config.field_order_exact
            if config.field_order_exact is not None
            else (config.field.p ** config.field.field_extension_degree)
        )

        if config.protocol_mode == "stir":
            self.label = "Cramer-Folded STIR"
        elif all(r.folding_param == 1 for r in config.rounds):
            self.label = "Plain-RS WHIR"

        self.log_degrees = [config.log_degree]
        for rnd in config.rounds:
            self.log_degrees.append(self.log_degrees[-1] - rnd.folding_factor)
        self.log_degree_final = self.log_degrees[-1]
        self.log_inv_rates = [rnd.log_inv_rate for rnd in config.rounds]

        # Validate exact power-of-two leaf geometry for every round up front.
        for idx, rnd in enumerate(config.rounds):
            k_val = 1 << self.log_degrees[idx]
            n_tot = k_val << rnd.log_inv_rate
            d_val = 1 << rnd.folding_factor
            leaf_elems = d_val * rnd.folding_param
            if n_tot % leaf_elems != 0:
                raise ValueError(
                    f"Round {idx}: codeword length N={n_tot} not divisible by "
                    f"d * s = {d_val} * {rnd.folding_param} = {leaf_elems}"
                )
            n_leaf = n_tot // leaf_elems
            if n_leaf < 2 or (n_leaf & (n_leaf - 1)) != 0:
                raise ValueError(
                    f"Round {idx}: n_leaf={n_leaf} must be a power of 2 >= 2"
                )

        # Pre-compute the exact rational audit so invalid schedules fail fast.
        self._audit = self._compute_audit(
            include_interleaved_cancellation=self.include_interleaved_cancellation
        )

    def _eval_plain_rs_mca(
        self,
        n_tot: int,
        k: int,
        delta: Fraction,
    ) -> tuple[int, int]:
        if self.rs_mca_model == "lxyz26":
            res = lxyz26_rs_mca_exact(n_tot, k, delta.numerator, delta.denominator, 1)
        else:
            res = bciks20_rs_mca_exact(n_tot, k, delta.numerator, delta.denominator)
        if res is None:
            raise ValueError(
                f"Infeasible plain-RS ({self.rs_mca_model}) parameters: "
                f"N={n_tot}, K={k}, delta={delta}"
            )
        return res

    def _compute_audit(
        self,
        *,
        include_interleaved_cancellation: bool,
        field_order_override: int | None = None,
    ) -> CramerFoldedWHIRAudit:
        q_field = (
            field_order_override
            if field_order_override is not None
            else self.field_order
        )
        is_stir = self.protocol_mode == "stir"
        base_bits, ext_bits = _field_element_bits(self.field, self.byte_aligned_elements)

        # First pass: compute per-round folding MCA, binary-tree interleaved
        # folding accidental-cancellation bound, list sizes, and tree geometries.
        stage_meta: list[dict] = []
        for idx, rnd in enumerate(self.rounds):
            log_k = self.log_degrees[idx]
            k_val = 1 << log_k
            n_tot = k_val << rnd.log_inv_rate
            d_val = 1 << rnd.folding_factor
            s_val = rnd.folding_param
            n_leaf = n_tot // (d_val * s_val)
            height = n_leaf.bit_length() - 1
            has_incoming_dc = is_stir and idx >= 1

            # STIR incoming degree correction folds sequentially across the full
            # domain rather than interleaved rows.
            use_interleaved = rnd.interleaved and not has_incoming_dc

            if use_interleaved:
                k_row = k_val >> rnd.folding_factor
                n_row = k_row << rnd.log_inv_rate
                if s_val >= 2:
                    bound = cramer_folded_mca_exact(
                        n_leaf=n_leaf,
                        d_coset=1,
                        s=s_val,
                        k=k_row,
                        delta=rnd.delta,
                        ell=1,
                    )
                    if bound is None:
                        raise ValueError(
                            f"Infeasible Cramer-Folded interleaved round {idx}: "
                            f"n_leaf={n_leaf}, s={s_val}, k_row={k_row}, delta={rnd.delta}"
                        )
                    bad_1 = bound.bad_challenges
                    list_size = bound.list_size
                    h_min = bound.H
                else:
                    bad_1, list_size = self._eval_plain_rs_mca(n_row, k_row, rnd.delta)
                    h_min = -1

                # Interleaved folding list-size non-degeneracy check.
                if q_field <= (list_size * (list_size + 1) // 2) * (d_val - 1):
                    raise ValueError(
                        f"Round {idx}: field order |F| fails interleaved list-size non-degeneracy check "
                        f"for L={list_size}, d={d_val}"
                    )

                fold_base = (d_val - 1) * bad_1
                if include_interleaved_cancellation and d_val > 2:
                    e_leaf = _floor_fraction(rnd.delta * n_leaf)
                    cancel_bad = (d_val - 2) * list_size * e_leaf
                else:
                    cancel_bad = 0
                fold_bad = fold_base + cancel_bad
            else:
                fold_bad = 0
                cancel_bad = 0
                list_size = 1
                h_min = -1
                for step in range(1, rnd.folding_factor + 1):
                    d_t = d_val >> step
                    k_t = k_val >> step
                    if s_val >= 2:
                        bound = cramer_folded_mca_exact(
                            n_leaf=n_leaf,
                            d_coset=d_t,
                            s=s_val,
                            k=k_t,
                            delta=rnd.delta,
                            ell=1,
                        )
                        if bound is None:
                            raise ValueError(
                                f"Infeasible Cramer-Folded round {idx} step {step}: "
                                f"n_leaf={n_leaf}, d_coset={d_t}, s={s_val}, k={k_t}, delta={rnd.delta}"
                            )
                        fold_bad += bound.bad_challenges
                        if step == 1:
                            list_size = bound.list_size
                            h_min = bound.H
                    else:
                        bad_step, l_step = self._eval_plain_rs_mca(
                            n_tot >> step, k_t, rnd.delta
                        )
                        fold_bad += bad_step
                        if step == 1:
                            list_size = l_step
                if has_incoming_dc:
                    if s_val >= 2:
                        bound_dc = cramer_folded_mca_exact(
                            n_leaf=n_leaf,
                            d_coset=d_val,
                            s=s_val,
                            k=k_val,
                            delta=rnd.delta,
                            ell=1,
                        )
                        if bound_dc is None:
                            raise ValueError(
                                f"Infeasible STIR incoming degree-correction round {idx}"
                            )
                        fold_bad += bound_dc.bad_challenges
                        list_size = max(list_size, bound_dc.list_size)
                    else:
                        bad_dc, l_dc = self._eval_plain_rs_mca(n_tot, k_val, rnd.delta)
                        fold_bad += bad_dc
                        list_size = max(list_size, l_dc)

            stage_meta.append(
                {
                    "rnd": rnd,
                    "log_k": log_k,
                    "k_val": k_val,
                    "n_tot": n_tot,
                    "d_val": d_val,
                    "n_leaf": n_leaf,
                    "height": height,
                    "use_interleaved": use_interleaved,
                    "fold_bad": fold_bad,
                    "cancel_bad": cancel_bad,
                    "list_size": list_size,
                    "h_min": h_min,
                }
            )

        # STIR degree-correction feasibility check between consecutive rounds.
        if is_stir:
            for idx in range(self.num_iterations - 1):
                m_cur = stage_meta[idx]
                m_nxt = stage_meta[idx + 1]
                s_cur = m_cur["rnd"].folding_param
                q_cur = m_cur["rnd"].num_queries
                s_ood = m_cur["rnd"].num_ood_samples
                s_nxt = m_nxt["rnd"].folding_param
                n_nxt_blocks = m_nxt["n_tot"] // s_nxt
                t_min_nxt = _ceil_fraction(
                    (Fraction(1, 1) - m_nxt["rnd"].delta) * n_nxt_blocks
                )
                if s_nxt * t_min_nxt < m_nxt["k_val"] + q_cur * s_cur + s_ood:
                    raise ValueError(
                        f"STIR degree-correction feasibility violated at transition {idx}->{idx + 1}: "
                        f"{s_nxt * t_min_nxt} < {m_nxt['k_val'] + q_cur * s_cur + s_ood}"
                    )

        # Second pass: exact per-round OOD, sumcheck, slot-batching, shift-batching,
        # query soundness, and exact Merkle multi-proof sizes.
        eps_commit = Fraction(0, 1)
        eps_query = Fraction(0, 1)
        eps_total_no_pow = Fraction(0, 1)

        wc_bits = self.header_bytes * 8 + (1 << self.log_degree_final) * ext_bits
        exp_bits = wc_bits
        round_audits: list[CramerFoldedRoundAudit] = []

        for idx, meta in enumerate(stage_meta):
            rnd: CramerFoldedRound = meta["rnd"]
            is_last = idx == self.num_iterations - 1
            k_val = meta["k_val"]
            n_tot = meta["n_tot"]
            d_val = meta["d_val"]
            n_leaf = meta["n_leaf"]
            height = meta["height"]
            s_val = rnd.folding_param
            l_cur = meta["list_size"]
            l_next = 1 if is_last else stage_meta[idx + 1]["list_size"]
            pow_c_div = 1 << rnd.pow_bits_commit
            pow_q_div = 1 << rnd.pow_bits_query

            # Fold error (includes binary-tree interleaved folding accidental-cancellation bound).
            fold_err_np = Fraction(meta["fold_bad"], q_field)
            fold_err = fold_err_np / pow_c_div

            # Sumcheck soundness error (0 for STIR).
            if is_stir:
                sc_err_np = Fraction(0, 1)
            else:
                sc_err_np = Fraction(
                    l_cur * (self.constraint_degree - 1) * rnd.folding_factor,
                    q_field,
                )
            sc_err = sc_err_np / pow_c_div

            # OOD collision error.
            if self.ood_mode == "per_row":
                if not is_last or self.include_final_ood:
                    if meta["use_interleaved"]:
                        k_row = k_val >> rnd.folding_factor
                        ood_cnt = rnd.num_ood_samples * d_val
                        ood_err_np = (
                            Fraction(d_val * l_cur * (l_cur - 1) // 2, 1)
                            * (Fraction(k_row - 1, q_field) ** rnd.num_ood_samples)
                        )
                    else:
                        ood_cnt = rnd.num_ood_samples
                        ood_err_np = (
                            Fraction(l_cur * (l_cur - 1) // 2, 1)
                            * (Fraction(k_val - 1, q_field) ** rnd.num_ood_samples)
                        )
                else:
                    ood_cnt = 0
                    ood_err_np = Fraction(0, 1)
                ood_err = ood_err_np
            else:
                if is_last and not self.include_final_ood:
                    ood_cnt = 0
                    ood_err_np = Fraction(0, 1)
                else:
                    ood_cnt = rnd.num_ood_samples
                    k_next = k_val >> rnd.folding_factor
                    if is_stir and not is_last:
                        n_next = stage_meta[idx + 1]["n_tot"]
                        ood_den = q_field - n_next - (n_tot >> rnd.folding_factor)
                    else:
                        ood_den = q_field
                    pairs = l_next * (l_next - 1) // 2
                    ood_err_np = (
                        Fraction(pairs, 1)
                        * (Fraction(k_next - 1, ood_den) ** ood_cnt)
                    )
                ood_err = ood_err_np

            # Folded-bundle slot-batching error q * (s - 1) / |F| (scaled by L_next)
            # on non-final folded rounds (final round checks all s slots directly).
            if is_last or s_val == 1 or is_stir:
                slot_err_np = Fraction(0, 1)
            else:
                slot_err_np = Fraction(l_next * rnd.num_queries * (s_val - 1), q_field)
            slot_err = slot_err_np / pow_c_div

            # WHIR shift / constraint batching error (0 for STIR).
            if is_stir or (is_last and not self.include_final_ood):
                shift_err_np = Fraction(0, 1)
            else:
                if self.ood_mode == "per_row":
                    batch_terms = max(0, rnd.num_queries + ood_cnt + self.shift_batch_extra)
                else:
                    batch_terms = max(0, ood_cnt + rnd.num_queries + self.shift_batch_extra)
                shift_err_np = Fraction(l_next * batch_terms, q_field)
            shift_err = shift_err_np / pow_c_div

            # Query soundness error (1 - delta)^q / 2^{pow_bits_query}.
            query_err_np = (Fraction(1, 1) - rnd.delta) ** rnd.num_queries
            query_err = query_err_np / pow_q_div

            commit_err = fold_err + sc_err + ood_err + slot_err + shift_err
            commit_err_np = fold_err_np + sc_err_np + ood_err_np + slot_err_np + shift_err_np

            eps_commit += commit_err
            eps_query += query_err
            eps_total_no_pow += commit_err_np + query_err_np

            # Exact folded Merkle multi-proof sizing (worst-case and expected).
            elem_bits = base_bits if idx == 0 else ext_bits
            batch_mult = self.batch_size if idx == 0 else 1
            tuple_size = d_val * s_val * batch_mult
            leaf_bits = rnd.num_queries * tuple_size * elem_bits

            mp_wc_bits = get_size_of_merkle_multi_proof_bits(
                num_leafs=n_leaf,
                num_openings=rnd.num_queries,
                tuple_size=tuple_size,
                element_size_bits=elem_bits,
                hash_size_bits=self.hash_size_bits,
                expected=False,
            )
            mp_exp_bits = get_size_of_merkle_multi_proof_bits(
                num_leafs=n_leaf,
                num_openings=rnd.num_queries,
                tuple_size=tuple_size,
                element_size_bits=elem_bits,
                hash_size_bits=self.hash_size_bits,
                expected=True,
            )

            sc_poly_bits = (
                0
                if is_stir
                else rnd.folding_factor * (self.constraint_degree - 1) * ext_bits
            )
            pow_b = (
                self.pow_nonce_bytes * 8
                if (rnd.pow_bits_commit > 0 or rnd.pow_bits_query > 0)
                else 0
            )
            overhead_bits = (
                self.hash_size_bits
                + ood_cnt * ext_bits
                + sc_poly_bits
                + pow_b
                + self.per_round_framing_bytes * 8
            )

            wc_bits += mp_wc_bits + overhead_bits
            exp_bits += mp_exp_bits + overhead_bits

            round_audits.append(
                CramerFoldedRoundAudit(
                    round_index=idx,
                    log_degree=meta["log_k"],
                    log_inv_rate=rnd.log_inv_rate,
                    folding_factor=rnd.folding_factor,
                    folding_param=s_val,
                    interleaved=meta["use_interleaved"],
                    n_total=n_tot,
                    n_leaf=n_leaf,
                    tree_height=height,
                    delta=rnd.delta,
                    num_queries=rnd.num_queries,
                    h_min=meta["h_min"],
                    list_size=l_cur,
                    fold_bad=meta["fold_bad"],
                    cancellation_bad=meta["cancel_bad"],
                    fold_error=fold_err,
                    fold_error_no_pow=fold_err_np,
                    sumcheck_error=sc_err,
                    sumcheck_error_no_pow=sc_err_np,
                    ood_error=ood_err,
                    ood_error_no_pow=ood_err_np,
                    slot_batch_error=slot_err,
                    slot_batch_error_no_pow=slot_err_np,
                    shift_batch_error=shift_err,
                    shift_batch_error_no_pow=shift_err_np,
                    query_error=query_err,
                    query_error_no_pow=query_err_np,
                    commit_error=commit_err,
                    commit_error_no_pow=commit_err_np,
                    pow_bits_commit=rnd.pow_bits_commit,
                    pow_bits_query=rnd.pow_bits_query,
                    ood_count=ood_cnt,
                    leaf_bits=leaf_bits,
                    merkle_wc_bits=mp_wc_bits - leaf_bits,
                    merkle_expected_bits=mp_exp_bits - leaf_bits,
                    overhead_bits=overhead_bits,
                )
            )

        eps_total = eps_commit + eps_query
        target_eps = Fraction(1, 1 << self.target_bits)

        # Compute worst single-round RBR error across all protocol phases.
        phase_errors: list[Fraction] = []
        for ra in round_audits:
            phase_errors.append(ra.fold_error + ra.sumcheck_error)
            if ra.ood_error > 0:
                phase_errors.append(ra.ood_error)
            phase_errors.append(ra.query_error + ra.slot_batch_error + ra.shift_batch_error)
        max_phase_err = max(phase_errors)

        max_pow = max(
            max(r.pow_bits_commit, r.pow_bits_query) for r in self.rounds
        )
        max_pow = max(max_pow, self.grinding_batching_phase)

        return CramerFoldedWHIRAudit(
            name=self.name,
            protocol_mode=self.protocol_mode,
            field_name=self.field.to_string(),
            log_degree=self.log_degree,
            log_degree_final=self.log_degree_final,
            target_bits=self.target_bits,
            passed=(eps_total <= target_eps),
            eps_commit=eps_commit,
            eps_query=eps_query,
            eps_total=eps_total,
            eps_total_no_pow=min(eps_total_no_pow, Fraction(1, 1)),
            commit_bits=_exact_neg_log2_fraction(eps_commit),
            query_bits=_exact_neg_log2_fraction(eps_query),
            overall_bits=_exact_neg_log2_fraction(eps_total),
            min_round_rbr_bits=_exact_neg_log2_fraction(max_phase_err),
            worst_case_bits=wc_bits,
            expected_bits=exp_bits,
            worst_case_kib=wc_bits / float(KIB),
            expected_kib=exp_bits / float(KIB),
            total_queries=sum(r.num_queries for r in self.rounds),
            max_pow_bits=max_pow,
            rounds=tuple(round_audits),
        )

    def audit_exact(
        self,
        regime: ProximityGapsRegime | None = None,
    ) -> CramerFoldedWHIRAudit:
        """Return the exact rational `CramerFoldedWHIRAudit` witness."""
        if isinstance(regime, CramerFoldedRegime):
            return self._compute_audit(
                include_interleaved_cancellation=regime.include_interleaved_cancellation_term,
                field_order_override=regime.field_order,
            )
        return self._audit

    def get_pcs_security_levels(
        self,
        regime: ProximityGapsRegime | None = None,
    ) -> dict[str, int]:
        """
        Return per-round PCS security levels (exact floored integer bits).

        Compatible with `PCS.get_pcs_security_levels(regime)` and also callable
        with `regime=None` using the schedule's exact rational parameters.
        """
        audit = self.audit_exact(regime)
        levels: dict[str, int] = {}

        if self.batch_size > 1:
            if regime is not None:
                batch_err = self._get_batching_error(regime)
                levels["batching"] = int(math.floor(-math.log2(batch_err)))
            else:
                r0 = self.rounds[0]
                if r0.folding_param >= 2:
                    cfr = CramerFoldedRegime(
                        field=self.field,
                        folding_param=r0.folding_param,
                        delta=r0.delta,
                        field_order_exact=self.field_order,
                        include_interleaved_cancellation_term=self.include_interleaved_cancellation,
                    )
                    if self.power_batching:
                        err_f = cfr.get_error_powers_exact(
                            self.get_rate(), self.get_dimension(), self.batch_size
                        )
                    else:
                        err_f = cfr.get_error_linear_exact(
                            self.get_rate(), self.get_dimension()
                        )
                    err_f = err_f / (1 << self.grinding_batching_phase)
                    levels["batching"] = _exact_bits_floor(err_f)
                else:
                    bad_b, _ = self._eval_plain_rs_mca(
                        audit.rounds[0].n_total, self.get_dimension(), r0.delta
                    )
                    mult = (self.batch_size - 1) if self.power_batching else 1
                    err_f = Fraction(bad_b * mult, self.field_order << self.grinding_batching_phase)
                    levels["batching"] = _exact_bits_floor(err_f)

        for ra in audit.rounds:
            i = ra.round_index
            is_last = i == self.num_iterations - 1
            levels[f"fold(i={i})"] = _exact_bits_floor(ra.fold_error + ra.sumcheck_error)
            if ra.ood_error > 0:
                levels[f"OOD(i={i})"] = _exact_bits_floor(ra.ood_error)
            shift_total = ra.query_error + ra.slot_batch_error + ra.shift_batch_error
            if is_last:
                levels["fin"] = _exact_bits_floor(shift_total)
            else:
                levels[f"Shift(i={i + 1})"] = _exact_bits_floor(shift_total)

        return levels

    def _get_proof_size_bits(self, expected: bool) -> int:
        return self._audit.expected_bits if expected else self._audit.worst_case_bits

    def get_rate(self) -> float:
        return 2.0 ** (-self.log_inv_rates[0])

    def get_dimension(self) -> int:
        return 1 << self.log_degree

    def get_trace_length(self) -> int:
        return 1 << self.log_degree

    def get_parameter_summary(self) -> str:
        audit = self._audit
        lines = [
            "",
            "```",
            f"  name                 : {self.name}",
            f"  protocol_mode        : {self.protocol_mode}",
            f"  field                : {self.field.to_string()}",
            f"  hash_size_bits       : {self.hash_size_bits}",
            f"  log_degree           : {self.log_degree} -> {self.log_degree_final}",
            f"  log_inv_rates        : {self.log_inv_rates}",
            f"  folding_factors (k)  : {self.folding_factors}",
            f"  folding_params (s)   : {self.folding_params}",
            f"  num_queries          : {self.num_queries}",
            f"  interleaved_cancel   : {self.include_interleaved_cancellation}",
            f"  overall_bits         : {audit.overall_bits:.2f}b (commit={audit.commit_bits:.2f}b, query={audit.query_bits:.2f}b)",
            f"  proof_size_kib       : {audit.expected_kib:.2f} KiB (expected) / {audit.worst_case_kib:.2f} KiB (worst case)",
            "```",
        ]
        return "\n".join(lines)

    def get_report_parameter_lines(self) -> list[str]:
        audit = self._audit
        return [
            f"- PCS: {self.label} ({self.name})",
            f"- Field: {self.field.to_string()}",
            f"- Hash size (bits): {self.hash_size_bits}",
            f"- Log degree: {self.log_degree} -> {self.log_degree_final}",
            f"- Log inverse rates: {self.log_inv_rates}",
            f"- Folding factors (k_i): {self.folding_factors}",
            f"- Folding parameters (s_i): {self.folding_params}",
            f"- Queries per round: {self.num_queries} (total {audit.total_queries})",
            f"- Binary-tree interleaved folding accidental-cancellation bound: {self.include_interleaved_cancellation}",
            f"- Combined exact Fraction soundness: {audit.overall_bits:.2f} bits",
            "- Assumptions: Direct Function-Field Cramer-Pruning MCA (s >= 2) + exact [LXYZ26]/[BCIKS20] Johnson/UD MCA (s = 1); zero unproven proximity conjectures.",
        ]

    @classmethod
    def optimize_frontier(
        cls,
        *,
        name: str,
        field: FieldParams,
        mode: str,
        log_degree: int,
        log_inv_rate: int,
        round_specs: list[tuple[int, int, int]],
        pow_bits: int = 16,
        target_bits: int = 128,
        s_ood: int = 2,
        hash_size_bits: int = 256,
        max_2adic_base: int | None = None,
        max_2adic_ext: int | None = None,
        is_binary_field: bool | None = None,
    ) -> "CramerFoldedWHIR | None":
        """
        Synthesize an exact-Fraction optimal `CramerFoldedWHIR` (or STIR)
        instance for a given `(s_i, k_i, rate_div_i)` schedule via exact binary
        search over proximity radii and greedy query rebalancing.

        Supported modes:
        - `"icf_whir"`: Interleaved Cramer-Folded WHIR
        - `"icf_stir"`: Interleaved Cramer-Folded STIR (with incoming 2-term DC + degree-correction feasibility check)
        - `"irs_whir"`: Interleaved Plain-RS WHIR (`[LXYZ26]` Theorem 4.1)
        - `"rs_whir"`: Sequential Plain-RS WHIR (`[LXYZ26]` Theorem 4.1)
        - `"cp_whir"`: Coset-Packed Cramer-Folded WHIR
        """
        if mode not in ("icf_whir", "icf_stir", "irs_whir", "rs_whir", "cp_whir"):
            raise ValueError(f"Unsupported mode: {mode!r}")

        is_stir = mode == "icf_stir"
        q_ext = field.p ** field.field_extension_degree
        base_bits, ext_bits = _field_element_bits(field, byte_aligned=True)
        base_bytes = base_bits // 8
        ext_bytes = ext_bits // 8
        hash_bytes = hash_size_bits // 8

        if is_binary_field is None:
            is_binary_field = (field.p & (field.p - 1)) == 0
        q_base = field.p
        max2_b = (
            max_2adic_base
            if max_2adic_base is not None
            else (0 if is_binary_field else (1 << field.two_adicity))
        )
        max2_e = max_2adic_ext if max_2adic_ext is not None else max2_b

        k_cur = 1 << log_degree
        n_cur = k_cur << log_inv_rate
        dims: list[tuple[int, int, int, int, int]] = []
        cur_log_inv = log_inv_rate
        for idx, (s_i, k_i, rdiv) in enumerate(round_specs):
            if k_cur <= 64:
                break
            if rdiv <= 0 or (rdiv & (rdiv - 1)) != 0:
                return None
            if mode == "cp_whir" and s_i >= 2:
                if is_binary_field or n_cur > (max2_b if idx == 0 else max2_e):
                    return None
            if mode in ("icf_whir", "irs_whir"):
                if not is_binary_field:
                    if (n_cur >> k_i) > (max2_b if idx == 0 else max2_e):
                        return None
                elif idx == 0 and (n_cur >> k_i) > ((q_base - 1) if s_i >= 2 else q_base):
                    return None
            if mode == "icf_stir":
                if idx == 0:
                    if not is_binary_field:
                        if (s_i >= 2 and (n_cur >> k_i) > max2_b) or (s_i == 1 and n_cur > max2_b):
                            return None
                    elif (s_i >= 2 and (n_cur >> k_i) > q_base - 1) or (s_i == 1 and n_cur > q_base):
                        return None
                else:
                    if (is_binary_field and s_i >= 2) or (not is_binary_field and n_cur > max2_e):
                        return None
            if mode == "rs_whir":
                if not is_binary_field:
                    if n_cur > (max2_b if idx == 0 else max2_e):
                        return None
                elif idx == 0 and n_cur > q_base:
                    return None

            if n_cur % (s_i << k_i) != 0 or k_cur % (1 << k_i) != 0:
                return None
            if n_cur // (s_i << k_i) < 2:
                break

            dims.append((n_cur, k_cur, s_i, k_i, cur_log_inv))
            k_cur >>= k_i
            rdiv_log = rdiv.bit_length() - 1
            cur_log_inv += rdiv_log
            n_cur = k_cur << cur_log_inv

        if not dims or k_cur > 256:
            return None

        m_rounds = len(dims)
        k_final = k_cur
        eps_target = Fraction(1, 1 << target_bits)
        best_cfg: tuple[int, CramerFoldedWHIRConfig] | None = None

        def round_fold_mca(
            n_i: int,
            k_i_dim: int,
            s_i: int,
            k_fold: int,
            d_num: int,
            d_den: int,
            has_dc: bool,
        ) -> tuple[int, int] | None:
            arity = 1 << k_fold
            k_next = k_i_dim >> k_fold
            d_frac = Fraction(d_num, d_den)
            if mode == "irs_whir" or (s_i == 1 and mode == "icf_whir" and not has_dc):
                n_row = n_i >> k_fold
                rr = lxyz26_rs_mca_exact(n_row, k_next, d_num, d_den, 1)
                if rr is None or q_ext <= (rr[1] * (rr[1] + 1) // 2) * (arity - 1):
                    return None
                e_row = (d_num * n_row) // d_den
                return (arity - 1) * rr[0] + max(0, arity - 2) * rr[1] * e_row, rr[1]
            if s_i == 1:
                tot_b = 0
                l_first = 1
                for step in range(1, k_fold + 1):
                    rr = lxyz26_rs_mca_exact(n_i >> step, k_i_dim >> step, d_num, d_den, 1)
                    if rr is None:
                        return None
                    tot_b += rr[0]
                    if step == 1:
                        l_first = rr[1]
                if has_dc:
                    rr_dc = lxyz26_rs_mca_exact(n_i, k_i_dim, d_num, d_den, 1)
                    if rr_dc is None:
                        return None
                    tot_b += rr_dc[0]
                    l_first = max(l_first, rr_dc[1])
                return tot_b, l_first
            if mode == "cp_whir" or (mode == "icf_stir" and has_dc):
                n_leaf = n_i // (arity * s_i)
                tot_b = 0
                l_first = 1
                for step in range(1, k_fold + 1):
                    bd = cramer_folded_mca_exact(
                        n_leaf, arity >> step, s_i, k_i_dim >> step, d_frac, ell=1
                    )
                    if bd is None:
                        return None
                    tot_b += bd.bad_challenges
                    if step == 1:
                        l_first = bd.list_size
                if has_dc:
                    bd_dc = cramer_folded_mca_exact(
                        n_leaf, arity, s_i, k_i_dim, d_frac, ell=1
                    )
                    if bd_dc is None:
                        return None
                    tot_b += bd_dc.bad_challenges
                    l_first = max(l_first, bd_dc.list_size)
                return tot_b, l_first
            # Interleaved Cramer-Folded WHIR / STIR round 0
            n_row = n_i >> k_fold
            n_leaf = n_row // s_i
            bd = cramer_folded_mca_exact(n_leaf, 1, s_i, k_next, d_frac, ell=1)
            if bd is None or q_ext <= (bd.list_size * (bd.list_size + 1) // 2) * (arity - 1):
                return None
            e_row = (d_num * n_leaf) // d_den
            return (
                (arity - 1) * bd.bad_challenges + max(0, arity - 2) * bd.list_size * e_row,
                bd.list_size,
            )

        for alg_share_den in (64, 8, 2):
            alg_budget = eps_target / alg_share_den
            per_round_alg = alg_budget / (2 * m_rounds)
            rinfo: list[tuple[int, int, int, int, int, int, int, int, int]] = []
            ok = True
            for idx_r, (n_i, k_i_dim, s_i, k_fold, l_inv) in enumerate(dims):
                hi = (
                    int(
                        math.floor(
                            (1.0 - (math.sqrt(k_i_dim / n_i) if s_i == 1 else k_i_dim / n_i))
                            * 1000
                        )
                    )
                    - 1
                )
                if hi <= 10:
                    ok = False
                    break
                lo, best_r = 10, None
                while lo <= hi:
                    mid = (lo + hi) // 2
                    res = round_fold_mca(
                        n_i, k_i_dim, s_i, k_fold, mid, 1000, is_stir and idx_r >= 1
                    )
                    if res is not None:
                        f_bad, l_i = res
                        sc_bad = 0 if is_stir else (l_i * 2 * k_fold)
                        if Fraction(f_bad + sc_bad, q_ext) <= per_round_alg:
                            best_r = (mid, 1000, f_bad, l_i)
                            lo = mid + 1
                            continue
                    hi = mid - 1
                if best_r is None:
                    ok = False
                    break
                rinfo.append((n_i, k_i_dim, s_i, k_fold, l_inv, *best_r))
            if not ok:
                continue

            qry_budget = (eps_target - alg_budget) * (1 << pow_bits)
            per_round_qry = qry_budget / m_rounds
            ts: list[int] = []
            omds: list[Fraction] = []
            hs: list[int] = []
            ebs: list[int] = []
            for idx, (n_i, _, s_i, k_fold, _, d_num, d_den, _, _) in enumerate(rinfo):
                omd = Fraction(1, 1) - Fraction(d_num, d_den)
                omds.append(omd)
                hs.append((n_i // (s_i << k_fold)).bit_length() - 1)
                ebs.append(base_bytes if idx == 0 else ext_bytes)
                t_est = max(
                    1,
                    int(
                        math.floor(
                            (-_exact_neg_log2_fraction(per_round_qry))
                            / math.log2(float(omd))
                        )
                    ),
                )
                while omd**t_est > per_round_qry:
                    t_est += 1
                ts.append(t_est)

            def calc_alg_strict(t_list: list[int]) -> Fraction:
                # Strict slot-batching term q_i * (s_i - 1) (matching CramerFoldedWHIR).
                tot_a = Fraction(0, 1)
                for idx, (n_i, k_i_dim, s_i, k_fold, _, _, _, fold_bad, l_i) in enumerate(rinfo):
                    is_fin = idx == m_rounds - 1
                    k_next = k_i_dim >> k_fold
                    l_next = 1 if is_fin else rinfo[idx + 1][8]
                    tot_a += Fraction(fold_bad, q_ext)
                    if not is_stir:
                        tot_a += Fraction(l_i * 2 * k_fold, q_ext)
                    if not is_fin:
                        pairs = l_next * (l_next - 1) // 2
                        ood_den = (
                            (q_ext - rinfo[idx + 1][0] - (n_i >> k_fold))
                            if is_stir
                            else q_ext
                        )
                        tot_a += Fraction(pairs, 1) * (
                            Fraction(k_next - 1, ood_den) ** s_ood
                        )
                        if not is_stir:
                            tot_a += Fraction(
                                l_next * (t_list[idx] * (s_i - 1) + (s_ood + t_list[idx])),
                                q_ext,
                            )
                return tot_a

            def round_bytes(i: int, t_val: int) -> int:
                s_i, k_fold = rinfo[i][2], rinfo[i][3]
                return t_val * (s_i << k_fold) * ebs[i] + _merkle_siblings_worst(hs[i], t_val) * hash_bytes

            tot_alg = calc_alg_strict(ts)
            if tot_alg >= eps_target:
                continue
            exact_qry_cap = (eps_target - tot_alg) * (1 << pow_bits)
            q_errs = [omds[i] ** ts[i] for i in range(m_rounds)]
            q_sum = sum(q_errs, Fraction(0, 1))
            improved = True
            while improved:
                improved = False
                order = sorted(
                    range(m_rounds),
                    key=lambda i: round_bytes(i, ts[i]) - round_bytes(i, max(1, ts[i] - 1)),
                    reverse=True,
                )
                for i in order:
                    if ts[i] <= 1:
                        continue
                    ne = omds[i] ** (ts[i] - 1)
                    if q_sum - q_errs[i] + ne <= exact_qry_cap:
                        q_sum = q_sum - q_errs[i] + ne
                        q_errs[i] = ne
                        ts[i] -= 1
                        improved = True
                        break
                if improved:
                    continue
                best_swap = None
                for i in range(m_rounds):
                    if ts[i] <= 1:
                        continue
                    save_i = round_bytes(i, ts[i]) - round_bytes(i, ts[i] - 1)
                    add_err_i = omds[i] ** (ts[i] - 1) - q_errs[i]
                    for j in range(m_rounds):
                        if j == i:
                            continue
                        cost_j = round_bytes(j, ts[j] + 1) - round_bytes(j, ts[j])
                        if cost_j >= save_i:
                            continue
                        sub_err_j = q_errs[j] - (omds[j] ** (ts[j] + 1))
                        if q_sum + add_err_i - sub_err_j <= exact_qry_cap:
                            gain = save_i - cost_j
                            if best_swap is None or gain > best_swap[0]:
                                best_swap = (gain, i, j)
                if best_swap is not None:
                    _, i, j = best_swap
                    q_sum = (
                        q_sum
                        - q_errs[i]
                        + (omds[i] ** (ts[i] - 1))
                        - q_errs[j]
                        + (omds[j] ** (ts[j] + 1))
                    )
                    ts[i] -= 1
                    ts[j] += 1
                    q_errs[i] = omds[i] ** ts[i]
                    q_errs[j] = omds[j] ** ts[j]
                    improved = True

            if is_stir:
                for idx in range(m_rounds - 1):
                    s_cur = rinfo[idx][2]
                    n_nx, k_nx, s_nx, _, _, dn_nx, dd_nx, _, _ = rinfo[idx + 1]
                    n_nx_blk = n_nx // s_nx
                    t_min_nx = _ceil_fraction((Fraction(1, 1) - Fraction(dn_nx, dd_nx)) * n_nx_blk)
                    if s_nx * t_min_nx < k_nx + ts[idx] * s_cur + s_ood:
                        ok = False
                        break
                if not ok:
                    continue

            tot_alg = calc_alg_strict(ts)
            tot_qry = sum((omds[i] ** ts[i] for i in range(m_rounds)), Fraction(0, 1))
            if tot_alg + tot_qry / (1 << pow_bits) > eps_target:
                continue

            tot_b = k_final * ext_bytes
            for idx, (_, _, s_i, k_fold, _, _, _, _, _) in enumerate(rinfo):
                is_fin = idx == m_rounds - 1
                tot_b += round_bytes(idx, ts[idx])
                tot_b += (
                    hash_bytes
                    + (0 if is_fin else s_ood * ext_bytes)
                    + (0 if is_stir else 2 * k_fold * ext_bytes)
                )

            rounds_cfg = tuple(
                CramerFoldedRound(
                    log_inv_rate=rinfo[idx][4],
                    folding_factor=rinfo[idx][3],
                    folding_param=rinfo[idx][2],
                    delta=Fraction(rinfo[idx][5], rinfo[idx][6]),
                    num_queries=ts[idx],
                    interleaved=(
                        mode in ("icf_whir", "irs_whir")
                        or (mode == "icf_stir" and idx == 0)
                    ),
                    pow_bits_commit=0,
                    pow_bits_query=pow_bits,
                    num_ood_samples=s_ood,
                )
                for idx in range(m_rounds)
            )
            cfg = CramerFoldedWHIRConfig(
                name=name,
                field=field,
                log_degree=log_degree,
                rounds=rounds_cfg,
                hash_size_bits=hash_size_bits,
                protocol_mode="stir" if is_stir else "whir",
                rs_mca_model="lxyz26",
                ood_mode="folded",
                include_final_ood=False,
                include_interleaved_cancellation=True,
                byte_aligned_elements=True,
                header_bytes=0,
                per_round_framing_bytes=0,
                pow_nonce_bytes=0,
                shift_batch_extra=0,
                target_bits=target_bits,
            )
            if best_cfg is None or tot_b < best_cfg[0]:
                best_cfg = (tot_b, cfg)

        if best_cfg is None:
            return None
        return cls(best_cfg[1])


def _build_engine_profile(
    name: str,
    field: FieldParams,
    log_degree: int,
    round_tuples: list[tuple[int, int, int, int, int, int]],
    *,
    interleaved: bool,
    interleaved_r0: bool = False,
    pow_bits: int = 0,
    target_bits: int = 128,
) -> CramerFoldedWHIR:
    """Helper constructing an exact wire-framed Cramer-WHIR benchmark profile."""
    rounds = tuple(
        CramerFoldedRound(
            log_inv_rate=log_r_inv,
            folding_factor=log_d,
            folding_param=s,
            delta=Fraction(d_num, d_den),
            num_queries=q_cnt,
            interleaved=interleaved or (idx == 0 and interleaved_r0),
            pow_bits_commit=pow_bits,
            pow_bits_query=pow_bits,
            num_ood_samples=2,
        )
        for idx, (log_r_inv, log_d, s, d_num, d_den, q_cnt) in enumerate(round_tuples)
    )
    return CramerFoldedWHIR(
        CramerFoldedWHIRConfig(
            name=name,
            field=field,
            log_degree=log_degree,
            rounds=rounds,
            hash_size_bits=256,
            protocol_mode="whir",
            rs_mca_model="bciks20",
            ood_mode="per_row",
            include_final_ood=True,
            include_interleaved_cancellation=True,
            byte_aligned_elements=True,
            header_bytes=48,
            per_round_framing_bytes=4,
            pow_nonce_bytes=8,
            shift_batch_extra=2,
            target_bits=target_bits,
        )
    )


def preset_cramer_whir_profiles() -> dict[str, CramerFoldedWHIR]:
    """
    Return the verified suite of standalone `CramerFoldedWHIR` benchmark and
    frontier profiles, spanning:
    - Zero-PoW wire-framed schedules (`KB-E6` 4 MiB, `BF64^3` 8 MiB, `KB-E5` 4 MiB,
      `KB-E6` 64 MiB, plus high-security 140b+ and 151b+ zero-PoW schedules);
    - Exact rate-quartering frontier profiles (`KB-E6` `ICF-STIR` `109.86 KiB`,
      `B32^6` `RS-WHIR` `105.33 KiB`, `B32^6` `ICF-STIR` `128.16 KiB`).
    """
    profiles: dict[str, CramerFoldedWHIR] = {
        "kb_e6_cramer_k16": _build_engine_profile(
            "kb_e6_cramer_k16",
            KOALABEAR_6,
            16,
            [(3, 2, 16, 700, 1000, 76), (5, 3, 1, 780, 1000, 61), (5, 3, 1, 800, 1000, 58)],
            interleaved=False,
        ),
        "kb_e6_cramer_k20": _build_engine_profile(
            "kb_e6_cramer_k20",
            KOALABEAR_6,
            20,
            [
                (3, 3, 16, 700, 1000, 76),
                (4, 3, 1, 660, 1000, 86),
                (5, 3, 1, 775, 1000, 62),
                (5, 3, 1, 800, 1000, 58),
            ],
            interleaved=False,
        ),
        "kb_e6_cramer_k24": _build_engine_profile(
            "kb_e6_cramer_k24",
            KOALABEAR_6,
            24,
            [
                (3, 3, 16, 700, 1000, 76),
                (3, 4, 1, 436, 1000, 160),
                (4, 3, 1, 468, 1000, 146),
                (5, 3, 1, 775, 1000, 62),
                (5, 3, 1, 800, 1000, 58),
            ],
            interleaved=False,
            interleaved_r0=True,
        ),
        "bf64_e3_cramer_k16": _build_engine_profile(
            "bf64_e3_cramer_k16",
            BF64_3,
            16,
            [(3, 2, 16, 700, 1000, 76), (5, 3, 1, 800, 1000, 58), (5, 3, 1, 800, 1000, 58)],
            interleaved=True,
        ),
        "bf64_e3_cramer_k20": _build_engine_profile(
            "bf64_e3_cramer_k20",
            BF64_3,
            20,
            [
                (3, 3, 16, 700, 1000, 76),
                (4, 3, 1, 720, 1000, 72),
                (5, 3, 1, 800, 1000, 58),
                (5, 3, 1, 800, 1000, 58),
            ],
            interleaved=True,
        ),
        "kb_e5_cramer_hyb_k20": _build_engine_profile(
            "kb_e5_cramer_hyb_k20",
            KOALABEAR_5,
            20,
            [
                (3, 3, 32, 690, 1000, 79),
                (4, 4, 1, 468, 1000, 146),
                (4, 5, 1, 468, 1000, 146),
            ],
            interleaved=False,
        ),
        "kb_e5_cramer_k20": _build_engine_profile(
            "kb_e5_cramer_k20",
            KOALABEAR_5,
            20,
            [
                (3, 3, 32, 690, 1000, 79),
                (4, 3, 16, 715, 1000, 74),
                (5, 3, 4, 675, 1000, 82),
                (5, 3, 4, 675, 1000, 82),
            ],
            interleaved=False,
        ),
        "bf64_e3_cfr_k20_qrom64": _build_engine_profile(
            "bf64_e3_cfr_k20_qrom64",
            BF64_3,
            20,
            [
                (3, 3, 16, 700, 1000, 82),
                (4, 3, 1, 468, 1000, 156),
                (5, 3, 1, 484, 1000, 149),
                (5, 3, 1, 484, 1000, 149),
            ],
            interleaved=True,
            target_bits=138,
        ),
        "gl_e3_cfr_k20_qrom70": _build_engine_profile(
            "gl_e3_cfr_k20_qrom70",
            GOLDILOCKS_3,
            20,
            [
                (3, 3, 16, 700, 1000, 89),
                (4, 3, 1, 468, 1000, 169),
                (5, 3, 1, 484, 1000, 161),
                (5, 3, 1, 484, 1000, 161),
            ],
            interleaved=False,
            target_bits=150,
        ),
    }

    # Exact rate-quartering frontier profiles (synthesized from first principles).
    frontier_specs = [
        (
            "kb_e6_icf_stir_k20_0b",
            KOALABEAR_6,
            "icf_stir",
            20,
            5,
            [(16, 2, 4)] + [(1, 4, 4)] * 8,
            0,
            1 << 24,
            1 << 25,
        ),
        (
            "kb_e6_icf_stir_k20_16b",
            KOALABEAR_6,
            "icf_stir",
            20,
            5,
            [(16, 2, 4)] + [(1, 4, 4)] * 8,
            16,
            1 << 24,
            1 << 25,
        ),
        (
            "b32_e6_rs_whir_k24_16b",
            B32_6,
            "rs_whir",
            24,
            5,
            [(1, 6, 4)] + [(1, 4, 4)] * 8,
            16,
            0,
            0,
        ),
        (
            "b32_e6_icf_stir_k24_16b",
            B32_6,
            "icf_stir",
            24,
            5,
            [(16, 2, 4)] + [(1, 4, 4)] * 8,
            16,
            0,
            0,
        ),
    ]
    for pname, field, mode, lk, lir, sched, pow_b, m2b, m2e in frontier_specs:
        inst = CramerFoldedWHIR.optimize_frontier(
            name=pname,
            field=field,
            mode=mode,
            log_degree=lk,
            log_inv_rate=lir,
            round_specs=sched,
            pow_bits=pow_b,
            max_2adic_base=m2b,
            max_2adic_ext=m2e,
        )
        assert inst is not None, f"Frontier preset {pname} unexpectedly infeasible"
        profiles[pname] = inst

    return profiles
