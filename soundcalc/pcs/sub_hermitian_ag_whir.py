"""
First-class Sub-Hermitian Algebraic-Geometry WHIR (`SubHermitianAGWHIR(PCS)`).

Implements the exact rational (`fractions.Fraction`) Sub-Hermitian AG-WHIR
commitment scheme over the 2-byte base field F_{2^{16}} lifted to the 192-bit
extension field F_{2^{192}} on the maximal curves:

- `H256` (`y^{256} + y = x^{257}` over F_{2^{16}}, `2^{24}` affine rational
  points, genus `g_0 = 32,640`, `8` Artin-Schreier fiber folds):
  After `cum_fib` fiber folds, the quotient curve is the general separable
  additive Artin-Schreier curve `M_W(z) = x^{257}` of degree `q_1 = 2^{8 - cum_fib}`
  (note: `z^{q_1} + z = x^{257}` exists over F_2 only when `(8 - cum_fib) | 8`,
  whereas `M_W(z) = x^{257}` with `M_W o L_W(y) = y^{256} + y` exists for every
  `0 <= cum_fib <= 8` with identical Stichtenoth Prop. 3.7.10 genus
  `g(cum_fib) = 128 * (2^{8 - cum_fib} - 1)` for `cum_fib < 8`, and `0` on `P^1`).
- `T28` (`y_1^{256} + y_1 = x^{257}`, `y_2^{16} + y_2 = y_1^{257}` over F_{2^{16}},
  `2^{28}` affine rational points, genus `g_0 = 1,017,600`, `12` fiber folds):
  Exact intermediate genera:
  * `cum_fib == 0`: `1,017,600`
  * `0 < cum_fib < 4`: exact Riemann-Hurwitz degree `q_2 = 2^{4 - cum_fib}` cover
    of `H256`, `g = (q_2 * (2 * 32640 - 2) + (q_2 - 1) * (257^2 + 1) + 2) / 2`
  * `4 <= cum_fib < 12`: quotient of `H256`, `g = 128 * (2^{12 - cum_fib} - 1)`
  * `cum_fib >= 12`: `0` (lands on `P^1` with zero degree bloat).

Mandatory exact soundness invariants enforced in every evaluation:
1. Rectangular Artin-Schreier tensor-subcode pole order `m = K_mca + 2 * g - 1`
   (`+2g`, NOT `+g`) for `g > 0`, ensuring rank-1 multilinear WHIR sumcheck/OOD
   and zero-bloat landing on `P^1`.
2. Verbatim `[LXYZ26]` (arXiv:2610.39256, Theorem 4.1) genus-g AG MCA:
   - explicit `m >= 2 * g - 1` hypothesis check (Lemma 4.4);
   - `N_int = ceil((s_int + 1) * sqrt(m * N)) + g - 1`;
   - `D_Y = floor((N_int - g) / m)`;
   - exact integer Guruswami-Sudan vanishing `s_int * (N - e) > N_int`;
   - exact uniform-in-Z Siegel interpolation surplus
     `rr_vars * (D_Z + 1) > N * s_int * (s_int + 1) / 2 * (D_Z + ell * D_Y + 1)`
     where `rr_vars = sum_{j=0}^{D_Y} max(0, N_int - j * m + 1 - g)`;
   - Subcode-MCA transfer `+ ell * L_J` for the tensor subcode `V <= C_L(D, m P_inf)`.
3. Binary-tree interleaved folding accidental-cancellation bound:
   `(2^{k_i} - 1) * bad_1 + max(0, 2^{k_i} - 2) * L_i * floor(delta_i * N_mca)`
   and list-size non-degeneracy guard `|F_ext| > L_i * (L_i + 1) / 2 * (2^{k_i} - 1)`.
4. Exact Hasse-Weil OOD denominator `|C(F_{2^{192}})| >= 2^{192} + 1 - 2 * g * 2^{96}`
   with pole order `deg_next = K_next + 2 * g_next - 1` for `g_next > 0`, and
   incoming sumcheck shift batching `L_next * (s_ood + t_i) / |F_ext|`.

Explicit Assumption Disclosure:
Zero unproven proximity conjectures beyond `[LXYZ26]` (arXiv:2610.39256,
Theorem 4.1) Johnson-bound AG/RS MCA and standard Riemann-Hurwitz / Hasse-Weil
curve geometry.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache

from soundcalc.common.fields import FieldParams
from soundcalc.common.utils import KIB, get_size_of_merkle_multi_proof_bits
from soundcalc.pcs.cramer_folded_whir import (
    _ceil_fraction,
    _ceil_sqrt_int,
    _exact_bits_floor,
    _exact_neg_log2_fraction,
    _merkle_siblings_worst,
    lxyz26_rs_mca_exact,
)
from soundcalc.pcs.pcs import PCS
from soundcalc.proxgaps.proxgaps_regime import ProximityGapsRegime


# 2-byte binary base field F_{2^{16}} lifted to 24-byte extension F_{2^{192}}.
# `p = 2^16` stores the base field order so `p ** 12 == 2^{192}` and
# `base_field_element_size_bits() == 16`; characteristic is 2.
GF2_16_EXT12 = FieldParams(
    name="GF(2¹⁶)¹²",
    p=1 << 16,
    field_extension_degree=12,
    F=float(1 << 192),
    two_adicity=16,
)

H256_GENUS = 32640
T28_GENUS = 1017600
AG_WHIR_ASSUMPTIONS = (
    "Zero unproven proximity conjectures beyond [LXYZ26] (arXiv:2610.39256, "
    "Theorem 4.1) Johnson-bound AG/RS MCA, Subcode-MCA (+ell*L_J), +2g "
    "rectangular Artin-Schreier tensor-subcode pole order, Hasse-Weil OOD "
    "cardinality, and the binary-tree interleaved folding accidental-cancellation bound."
)


def sub_hermitian_curve_genus(
    curve: str,
    cum_fib: int,
    *,
    genus_mode: str = "exact",
) -> int:
    """
    Return the exact intermediate genus (or conservative Riemann-Hurwitz upper
    bound when `genus_mode == "rh_upper_bound"`) after `cum_fib` Artin-Schreier
    fiber-folding steps on `H256` or `T28`.
    """
    if cum_fib < 0:
        raise ValueError(f"cum_fib must be >= 0, got {cum_fib}")
    if genus_mode not in ("exact", "rh_upper_bound"):
        raise ValueError(
            f"genus_mode must be 'exact' or 'rh_upper_bound', got {genus_mode!r}"
        )

    if curve == "H256":
        if cum_fib >= 8:
            return 0
        # Exact Stichtenoth Prop. 3.7.10 genus for separable additive quotient
        # M_W(z) = x^{257} of degree q_1 = 2^{8 - cum_fib}.
        return 128 * ((1 << (8 - cum_fib)) - 1)

    if curve == "T28":
        if cum_fib >= 12:
            return 0
        if genus_mode == "rh_upper_bound":
            return 1 + (T28_GENUS - 1) // (1 << cum_fib)
        if cum_fib == 0:
            return T28_GENUS
        if cum_fib < 4:
            # Folding y_2^{16} + y_2 = y_1^{257} by 2^{cum_fib} leaves a degree
            # q_2 = 2^{4 - cum_fib} Artin-Schreier cover of H256.
            q_2 = 1 << (4 - cum_fib)
            return (q_2 * (2 * H256_GENUS - 2) + (q_2 - 1) * (257 * 257 + 1) + 2) // 2
        # For cum_fib in [4, 11], the tower has collapsed onto a quotient of H256.
        return 128 * ((1 << (12 - cum_fib)) - 1)

    raise ValueError(f"Unsupported curve {curve!r}; expected 'H256' or 'T28'")


@lru_cache(maxsize=None)
def lxyz26_ag_mca_exact(
    n_pts: int,
    m_deg: int,
    genus: int,
    delta_num: int,
    delta_den: int,
    ell: int = 1,
    is_subcode: bool = True,
) -> tuple[int, int] | None:
    """
    Verbatim `[LXYZ26]` (arXiv:2610.39256, Theorem 4.1) genus-g one-point AG
    code MCA bound on `C_L(D, m_deg * P_inf)`, plus the Subcode-MCA transfer
    term `+ ell * L_J` for rectangular tensor subcodes `V <= C_L`.

    Enforces exact integer checks:
    - `m_deg >= 2 * genus - 1` when `genus > 0` (`Lemma 4.4`);
    - `(N - e)^2 > m_deg * N` and `N - m_deg - e > 0`;
    - `N_int = ceil((s_int + 1) * sqrt(m_deg * N)) + genus - 1`;
    - `D_Y = floor((N_int - genus) / m_deg) >= 1`;
    - `s_int * (N - e) > N_int` (exact Guruswami-Sudan vanishing);
    - `rr_vars * (D_Z + 1) > gs_eqs * (D_Z + ell * D_Y + 1)` (exact uniform-in-Z
      Siegel linear-system interpolation surplus with Riemann-Roch variable
      count `rr_vars = sum_{j=0}^{D_Y} max(0, N_int - j * m_deg + 1 - genus)`).
    """
    if m_deg < 1 or m_deg >= n_pts or delta_num <= 0 or delta_num >= delta_den:
        return None
    if genus < 0:
        return None
    if genus > 0 and m_deg < 2 * genus - 1:
        return None

    e = (delta_num * n_pts) // delta_den
    if (n_pts - e) ** 2 <= m_deg * n_pts or n_pts - m_deg - e <= 0:
        return None

    l_j = _ceil_fraction(
        Fraction(n_pts - m_deg, 1) / (Fraction((n_pts - e) ** 2, n_pts) - m_deg)
    )
    rho = m_deg / n_pts
    eta = 1.0 - math.sqrt(rho) - (e / n_pts)
    if eta <= 1e-6:
        return None

    s_int = math.ceil(2.0 * math.sqrt(rho) / eta) + 2
    n_int = _ceil_sqrt_int((s_int + 1) * (s_int + 1) * m_deg * n_pts) + genus - 1

    while s_int * (n_pts - e) <= n_int:
        s_int += 1
        if s_int > 50000:
            return None
        n_int = _ceil_sqrt_int((s_int + 1) * (s_int + 1) * m_deg * n_pts) + genus - 1

    d_y = (n_int - genus) // m_deg
    if d_y < 1:
        return None

    rr_vars = sum(max(0, n_int - j * m_deg + 1 - genus) for j in range(d_y + 1))
    gs_eqs = n_pts * (s_int * (s_int + 1) // 2)
    d_z = ell * s_int * d_y
    # Enforce exact uniform-in-Z Siegel interpolation surplus:
    # rr_vars * (d_z + 1) > gs_eqs * (d_z + ell * d_y + 1).
    while rr_vars * (d_z + 1) <= gs_eqs * (d_z + ell * d_y + 1):
        n_int += 1
        if s_int * (n_pts - e) <= n_int:
            s_int += 1
            if s_int > 50000:
                return None
            n_int = _ceil_sqrt_int((s_int + 1) * (s_int + 1) * m_deg * n_pts) + genus - 1
            while s_int * (n_pts - e) <= n_int:
                s_int += 1
                if s_int > 50000:
                    return None
                n_int = _ceil_sqrt_int((s_int + 1) * (s_int + 1) * m_deg * n_pts) + genus - 1
        d_y = (n_int - genus) // m_deg
        if d_y < 1:
            return None
        rr_vars = sum(max(0, n_int - j * m_deg + 1 - genus) for j in range(d_y + 1))
        gs_eqs = n_pts * (s_int * (s_int + 1) // 2)
        d_z = ell * s_int * d_y

    be_frac = (
        (2 * d_y + 1) * d_z
        + Fraction(n_pts - m_deg, n_pts - m_deg - e) * (4 * m_deg * d_y * d_z + ell * d_y)
        + ell * d_y * (e + 1)
    )
    bad = _ceil_fraction(be_frac) + (ell * l_j if is_subcode else 0)
    return bad, l_j


@dataclass(frozen=True)
class SubHermitianAGRound:
    """Single round specification for `SubHermitianAGWHIR`."""

    log_inv_rate: int
    folding_factor: int
    delta: Fraction
    num_queries: int
    pow_bits_query: int = 16
    pow_bits_commit: int = 0
    num_ood_samples: int = 1

    def __post_init__(self) -> None:
        if self.log_inv_rate <= 0:
            raise ValueError(f"log_inv_rate must be > 0, got {self.log_inv_rate}")
        if self.folding_factor <= 0:
            raise ValueError(f"folding_factor must be > 0, got {self.folding_factor}")
        if not isinstance(self.delta, Fraction):
            raise TypeError(f"delta must be an exact Fraction, got {type(self.delta).__name__}")
        if not (Fraction(0, 1) < self.delta < Fraction(1, 1)):
            raise ValueError(f"delta must be in (0, 1), got {self.delta}")
        if self.num_queries <= 0:
            raise ValueError(f"num_queries must be > 0, got {self.num_queries}")
        if self.pow_bits_query < 0 or self.pow_bits_commit < 0:
            raise ValueError("PoW grinding bits must be >= 0")
        if self.num_ood_samples < 1:
            raise ValueError(f"num_ood_samples must be >= 1, got {self.num_ood_samples}")


@dataclass(frozen=True)
class SubHermitianAGWHIRConfig:
    """Configuration for `SubHermitianAGWHIR`."""

    name: str
    curve: str
    log_degree: int
    rounds: tuple[SubHermitianAGRound, ...]
    field: FieldParams = GF2_16_EXT12
    hash_size_bits: int = 256
    batch_size: int = 1
    power_batching: bool = True
    grinding_batching_phase: int = 0
    constraint_degree: int = 3
    genus_mode: str = "exact"
    use_2g_rectangular_subcode: bool = True
    use_hasse_weil_ood: bool = True
    target_bits: int = 128

    def __post_init__(self) -> None:
        if self.curve not in ("H256", "T28"):
            raise ValueError(f"curve must be 'H256' or 'T28', got {self.curve!r}")
        if not self.rounds:
            raise ValueError("SubHermitianAGWHIRConfig requires at least one round")
        if self.log_degree <= 0:
            raise ValueError(f"log_degree must be > 0, got {self.log_degree}")
        if self.hash_size_bits <= 0 or self.hash_size_bits % 8 != 0:
            raise ValueError("hash_size_bits must be a positive multiple of 8")
        if self.batch_size < 1:
            raise ValueError("batch_size must be >= 1")
        if self.constraint_degree < 3:
            raise ValueError("constraint_degree must be >= 3")
        if self.genus_mode not in ("exact", "rh_upper_bound"):
            raise ValueError("genus_mode must be 'exact' or 'rh_upper_bound'")
        if not self.use_2g_rectangular_subcode:
            raise ValueError(
                "SubHermitianAGWHIR mandates the +2g rectangular Artin-Schreier "
                "tensor subcode (pole order m = K + 2g - 1) for zero-bloat folding"
            )
        if sum(r.folding_factor for r in self.rounds) > self.log_degree:
            raise ValueError("Total folding reduction exceeds log_degree")


@dataclass(frozen=True)
class SubHermitianAGRoundAudit:
    """Exact rational per-round audit witness for `SubHermitianAGWHIR`."""

    round_index: int
    log_degree: int
    log_inv_rate: int
    folding_factor: int
    genus: int
    n_total: int
    n_mca: int
    k_mca: int
    m_pole_order: int
    n_leaf: int
    tree_height: int
    delta: Fraction
    num_queries: int
    list_size: int
    fold_bad: int
    cancellation_bad: int
    fold_error: Fraction
    sumcheck_error: Fraction
    ood_error: Fraction
    comb_error: Fraction
    query_error: Fraction
    query_error_no_pow: Fraction
    pow_bits_query: int
    leaf_bits: int
    merkle_wc_bits: int
    merkle_expected_bits: int
    overhead_bits: int


@dataclass(frozen=True)
class SubHermitianAGWHIRAudit:
    """Exact rational full-protocol audit witness for `SubHermitianAGWHIR`."""

    name: str
    curve: str
    genus_mode: str
    field_name: str
    log_degree: int
    log_degree_final: int
    genus_sequence: tuple[int, ...]
    target_bits: int
    passed: bool
    eps_algebraic: Fraction
    eps_query: Fraction
    eps_total: Fraction
    eps_total_no_pow: Fraction
    algebraic_bits: float
    query_bits: float
    overall_bits: float
    min_ood_bits: float
    min_round_rbr_bits: float
    worst_case_bits: int
    expected_bits: int
    worst_case_kib: float
    expected_kib: float
    total_queries: int
    max_pow_bits: int
    rounds: tuple[SubHermitianAGRoundAudit, ...]


class SubHermitianAGWHIR(PCS):
    """
    First-class Sub-Hermitian Algebraic-Geometry WHIR PCS over F_{2^{16}} -> F_{2^{192}}.

    Enforces the audited `+2g` rectangular Artin-Schreier tensor-subcode pole
    order, verbatim `[LXYZ26]` Theorem 4.1 genus-g AG MCA with Subcode-MCA
    transfer `+ell * L_J`, exact intermediate genera on `H256` and `T28`,
    the binary-tree interleaved folding accidental-cancellation bound, and
    Hasse-Weil OOD cardinality bounds.
    """

    label = "Sub-Hermitian AG-WHIR"

    def __init__(self, config: SubHermitianAGWHIRConfig):
        self.config = config
        self.name = config.name
        self.curve = config.curve
        self.genus_mode = config.genus_mode
        self.field = config.field
        self.hash_size_bits = config.hash_size_bits
        self.log_degree = config.log_degree
        self.rounds = config.rounds
        self.num_iterations = len(config.rounds)
        self.folding_factors = [r.folding_factor for r in config.rounds]
        self.num_queries = [r.num_queries for r in config.rounds]
        self.batch_size = config.batch_size
        self.power_batching = config.power_batching
        self.multilinear_batching = False
        self.grinding_batching_phase = config.grinding_batching_phase
        self.constraint_degree = config.constraint_degree
        self.use_hasse_weil_ood = config.use_hasse_weil_ood
        self.target_bits = config.target_bits
        self.field_order = config.field.p ** config.field.field_extension_degree
        self.assumptions_disclosure = AG_WHIR_ASSUMPTIONS

        self.log_degrees = [config.log_degree]
        for rnd in config.rounds:
            self.log_degrees.append(self.log_degrees[-1] - rnd.folding_factor)
        self.log_degree_final = self.log_degrees[-1]
        self.log_inv_rates = [rnd.log_inv_rate for rnd in config.rounds]

        self._audit = self._compute_audit()

    def _compute_audit(self) -> SubHermitianAGWHIRAudit:
        q_ext = self.field_order
        # For F_{2^{192}}, sqrt(q_ext) = 2^{96}.
        sqrt_q_ext = math.isqrt(q_ext)
        assert sqrt_q_ext * sqrt_q_ext == q_ext, (
            f"Expected square extension field order for Hasse-Weil bound, got {q_ext}"
        )

        base_bits = self.field.base_field_element_size_bits()
        ext_bits = self.field.extension_field_element_size_bits()

        # Round-0 curve domain and interleaving geometry.
        k0 = 1 << self.log_degrees[0]
        n0 = k0 << self.rounds[0].log_inv_rate
        arity0 = 1 << self.rounds[0].folding_factor

        if self.curve == "H256":
            max_curve_pts = 1 << 24
            fib_tot = 8
        else:
            max_curve_pts = 1 << 28
            fib_tot = 12

        if n0 <= max_curve_pts:
            n_inter = 1
            n_curve0 = n0
        else:
            if n0 % max_curve_pts != 0:
                raise ValueError(
                    f"Initial domain N_0={n0} must be a multiple of curve size {max_curve_pts}"
                )
            n_inter = n0 // max_curve_pts
            n_curve0 = max_curve_pts

        if n_inter > arity0 or (n_inter & (n_inter - 1)) != 0:
            raise ValueError(
                f"Interleaving factor n_inter={n_inter} exceeds Round-0 arity 2^{self.rounds[0].folding_factor}"
            )
        k_fib0 = self.rounds[0].folding_factor - (n_inter.bit_length() - 1)
        if k_fib0 < 0 or k_fib0 > fib_tot:
            raise ValueError(
                f"Invalid Round-0 fiber fold count k_fib0={k_fib0} for {self.curve} (max {fib_tot})"
            )

        # Build exact per-round curve/genus geometry and enforce landing on P^1.
        stage_meta: list[dict] = []
        cum_fib = 0
        for idx, rnd in enumerate(self.rounds):
            k_i = 1 << self.log_degrees[idx]
            n_i = k_i << rnd.log_inv_rate
            arity = 1 << rnd.folding_factor
            if n_i % arity != 0 or k_i % arity != 0:
                raise ValueError(f"Round {idx}: N={n_i} or K={k_i} not divisible by 2^{rnd.folding_factor}")
            n_leaf = n_i // arity
            if n_leaf < 2 or (n_leaf & (n_leaf - 1)) != 0:
                raise ValueError(f"Round {idx}: n_leaf={n_leaf} must be a power of 2 >= 2")

            if idx == 0:
                g_cur = sub_hermitian_curve_genus(self.curve, 0, genus_mode=self.genus_mode)
                n_mca = n_curve0
                k_mca = k_i // n_inter
                cum_fib = k_fib0
            else:
                g_cur = sub_hermitian_curve_genus(
                    self.curve, cum_fib, genus_mode=self.genus_mode
                )
                if g_cur > 0:
                    n_mca = n_i
                    k_mca = k_i
                    cum_fib += rnd.folding_factor
                else:
                    n_mca = n_i >> rnd.folding_factor
                    k_mca = k_i >> rnd.folding_factor

            # Mandatory +2g rectangular Artin-Schreier tensor-subcode pole order.
            m_pole = (k_mca + 2 * g_cur - 1) if g_cur > 0 else k_mca
            if g_cur > 0:
                res = lxyz26_ag_mca_exact(
                    n_pts=n_mca,
                    m_deg=m_pole,
                    genus=g_cur,
                    delta_num=rnd.delta.numerator,
                    delta_den=rnd.delta.denominator,
                    ell=1,
                    is_subcode=True,
                )
            else:
                res = lxyz26_rs_mca_exact(
                    n_tot=n_mca,
                    k=k_mca,
                    delta_num=rnd.delta.numerator,
                    delta_den=rnd.delta.denominator,
                    ell=1,
                )
            if res is None:
                raise ValueError(
                    f"Infeasible Sub-Hermitian AG-WHIR round {idx} "
                    f"(g={g_cur}, N_mca={n_mca}, m={m_pole}, delta={rnd.delta})"
                )
            bad_1, l_i = res
            if q_ext <= (l_i * (l_i + 1) // 2) * (arity - 1):
                raise ValueError(f"Round {idx}: interleaved list-size non-degeneracy check failed")
            e_c = (rnd.delta.numerator * n_mca) // rnd.delta.denominator
            cancel_bad = max(0, arity - 2) * l_i * e_c
            fold_bad = (arity - 1) * bad_1 + cancel_bad

            stage_meta.append(
                {
                    "rnd": rnd,
                    "k_i": k_i,
                    "n_i": n_i,
                    "arity": arity,
                    "n_leaf": n_leaf,
                    "height": n_leaf.bit_length() - 1,
                    "g_cur": g_cur,
                    "n_mca": n_mca,
                    "k_mca": k_mca,
                    "m_pole": m_pole,
                    "list_size": l_i,
                    "fold_bad": fold_bad,
                    "cancel_bad": cancel_bad,
                }
            )

        final_genus = sub_hermitian_curve_genus(
            self.curve, cum_fib, genus_mode=self.genus_mode
        )
        if final_genus > 0:
            raise ValueError(
                f"Schedule did not fold {self.curve} all the way to P^1 "
                f"(remaining genus={final_genus} after cum_fib={cum_fib})"
            )

        eps_alg = Fraction(0, 1)
        eps_qry = Fraction(0, 1)
        eps_tot_np = Fraction(0, 1)
        ood_errors: list[Fraction] = []

        wc_bits = (1 << self.log_degree_final) * ext_bits
        exp_bits = wc_bits
        round_audits: list[SubHermitianAGRoundAudit] = []

        for idx, meta in enumerate(stage_meta):
            rnd: SubHermitianAGRound = meta["rnd"]
            is_last = idx == self.num_iterations - 1
            k_i = meta["k_i"]
            arity = meta["arity"]
            l_i = meta["list_size"]
            l_next = 1 if is_last else stage_meta[idx + 1]["list_size"]
            g_next = 0 if is_last else stage_meta[idx + 1]["g_cur"]
            k_next = k_i >> rnd.folding_factor

            pow_c_div = 1 << rnd.pow_bits_commit
            pow_q_div = 1 << rnd.pow_bits_query

            e_fold_np = Fraction(meta["fold_bad"], q_ext)
            e_sc_np = Fraction(l_i * (self.constraint_degree - 1) * rnd.folding_factor, q_ext)
            e_fold = e_fold_np / pow_c_div
            e_sc = e_sc_np / pow_c_div

            if is_last:
                ood_cnt = 0
                e_ood = Fraction(0, 1)
                e_comb_np = Fraction(0, 1)
                e_comb = Fraction(0, 1)
            else:
                ood_cnt = rnd.num_ood_samples
                deg_next = (k_next + 2 * g_next - 1) if g_next > 0 else (k_next - 1)
                curve_pts = (
                    (q_ext + 1 - 2 * g_next * sqrt_q_ext)
                    if (self.use_hasse_weil_ood and g_next > 0)
                    else q_ext
                )
                e_ood = Fraction(l_next * (l_next - 1) // 2, 1) * (
                    Fraction(deg_next, curve_pts) ** ood_cnt
                )
                # Incoming sumcheck claim + s_ood OOD claims + t_i shift claims
                # = 1 + s_ood + t_i batched terms => power-batching degree s_ood + t_i.
                e_comb_np = Fraction(l_next * (ood_cnt + rnd.num_queries), q_ext)
                e_comb = e_comb_np / pow_c_div

            e_qry_np = (Fraction(1, 1) - rnd.delta) ** rnd.num_queries
            e_qry = e_qry_np / pow_q_div

            eps_alg += e_fold + e_sc + e_ood + e_comb
            eps_qry += e_qry
            eps_tot_np += e_fold_np + e_sc_np + e_ood + e_comb_np + e_qry_np
            if e_ood > 0:
                ood_errors.append(e_ood)

            elem_bits = base_bits if idx == 0 else ext_bits
            batch_mult = self.batch_size if idx == 0 else 1
            tuple_size = arity * batch_mult
            leaf_bits = rnd.num_queries * tuple_size * elem_bits

            mp_wc_bits = get_size_of_merkle_multi_proof_bits(
                num_leafs=meta["n_leaf"],
                num_openings=rnd.num_queries,
                tuple_size=tuple_size,
                element_size_bits=elem_bits,
                hash_size_bits=self.hash_size_bits,
                expected=False,
            )
            mp_exp_bits = get_size_of_merkle_multi_proof_bits(
                num_leafs=meta["n_leaf"],
                num_openings=rnd.num_queries,
                tuple_size=tuple_size,
                element_size_bits=elem_bits,
                hash_size_bits=self.hash_size_bits,
                expected=True,
            )
            overhead_bits = (
                self.hash_size_bits
                + ood_cnt * ext_bits
                + rnd.folding_factor * (self.constraint_degree - 1) * ext_bits
            )
            wc_bits += mp_wc_bits + overhead_bits
            exp_bits += mp_exp_bits + overhead_bits

            round_audits.append(
                SubHermitianAGRoundAudit(
                    round_index=idx,
                    log_degree=self.log_degrees[idx],
                    log_inv_rate=rnd.log_inv_rate,
                    folding_factor=rnd.folding_factor,
                    genus=meta["g_cur"],
                    n_total=meta["n_i"],
                    n_mca=meta["n_mca"],
                    k_mca=meta["k_mca"],
                    m_pole_order=meta["m_pole"],
                    n_leaf=meta["n_leaf"],
                    tree_height=meta["height"],
                    delta=rnd.delta,
                    num_queries=rnd.num_queries,
                    list_size=l_i,
                    fold_bad=meta["fold_bad"],
                    cancellation_bad=meta["cancel_bad"],
                    fold_error=e_fold,
                    sumcheck_error=e_sc,
                    ood_error=e_ood,
                    comb_error=e_comb,
                    query_error=e_qry,
                    query_error_no_pow=e_qry_np,
                    pow_bits_query=rnd.pow_bits_query,
                    leaf_bits=leaf_bits,
                    merkle_wc_bits=mp_wc_bits - leaf_bits,
                    merkle_expected_bits=mp_exp_bits - leaf_bits,
                    overhead_bits=overhead_bits,
                )
            )

        eps_total = eps_alg + eps_qry
        phase_errors: list[Fraction] = []
        for ra in round_audits:
            phase_errors.append(ra.fold_error + ra.sumcheck_error)
            if ra.ood_error > 0:
                phase_errors.append(ra.ood_error)
            phase_errors.append(ra.query_error + ra.comb_error)

        max_pow = max(
            max(r.pow_bits_commit, r.pow_bits_query) for r in self.rounds
        )
        max_pow = max(max_pow, self.grinding_batching_phase)

        return SubHermitianAGWHIRAudit(
            name=self.name,
            curve=self.curve,
            genus_mode=self.genus_mode,
            field_name=self.field.to_string(),
            log_degree=self.log_degree,
            log_degree_final=self.log_degree_final,
            genus_sequence=tuple(ra.genus for ra in round_audits),
            target_bits=self.target_bits,
            passed=(eps_total <= Fraction(1, 1 << self.target_bits)),
            eps_algebraic=eps_alg,
            eps_query=eps_qry,
            eps_total=eps_total,
            eps_total_no_pow=min(eps_tot_np, Fraction(1, 1)),
            algebraic_bits=_exact_neg_log2_fraction(eps_alg),
            query_bits=_exact_neg_log2_fraction(eps_qry),
            overall_bits=_exact_neg_log2_fraction(eps_total),
            min_ood_bits=(
                min(_exact_neg_log2_fraction(e) for e in ood_errors)
                if ood_errors
                else math.inf
            ),
            min_round_rbr_bits=_exact_neg_log2_fraction(max(phase_errors)),
            worst_case_bits=wc_bits,
            expected_bits=exp_bits,
            worst_case_kib=wc_bits / float(KIB),
            expected_kib=exp_bits / float(KIB),
            total_queries=sum(r.num_queries for r in self.rounds),
            max_pow_bits=max_pow,
            rounds=tuple(round_audits),
        )

    def audit_exact(self) -> SubHermitianAGWHIRAudit:
        """Return the exact rational `SubHermitianAGWHIRAudit` witness."""
        return self._audit

    def get_pcs_security_levels(
        self,
        regime: ProximityGapsRegime | None = None,
    ) -> dict[str, int]:
        """
        Return per-round PCS security levels (exact floored integer bits).

        Note: `SubHermitianAGWHIR` evaluates its own exact genus-g `[LXYZ26]`
        AG MCA and Hasse-Weil OOD bounds directly; `regime` is accepted for
        `PCS` ABC compatibility.
        """
        audit = self._audit
        levels: dict[str, int] = {}
        for ra in audit.rounds:
            i = ra.round_index
            is_last = i == self.num_iterations - 1
            levels[f"fold(i={i})"] = _exact_bits_floor(ra.fold_error + ra.sumcheck_error)
            if ra.ood_error > 0:
                levels[f"OOD(i={i})"] = _exact_bits_floor(ra.ood_error)
            shift_total = ra.query_error + ra.comb_error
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
            f"  curve                : {self.curve} ({self.genus_mode})",
            f"  field                : {self.field.to_string()}",
            f"  hash_size_bits       : {self.hash_size_bits}",
            f"  log_degree           : {self.log_degree} -> {self.log_degree_final}",
            f"  log_inv_rates        : {self.log_inv_rates}",
            f"  folding_factors (k)  : {self.folding_factors}",
            f"  genus_sequence       : {list(audit.genus_sequence)}",
            f"  num_queries          : {self.num_queries}",
            f"  min_ood_bits         : {audit.min_ood_bits:.2f}b",
            f"  overall_bits         : {audit.overall_bits:.2f}b (alg={audit.algebraic_bits:.2f}b, query={audit.query_bits:.2f}b)",
            f"  proof_size_kib       : {audit.expected_kib:.2f} KiB (expected) / {audit.worst_case_kib:.2f} KiB (worst case)",
            "```",
        ]
        return "\n".join(lines)

    def get_report_parameter_lines(self) -> list[str]:
        audit = self._audit
        return [
            f"- PCS: {self.label} ({self.name})",
            f"- Curve: {self.curve} (genus sequence {list(audit.genus_sequence)}, mode={self.genus_mode})",
            f"- Field: {self.field.to_string()} (2B base -> 24B ext)",
            f"- Hash size (bits): {self.hash_size_bits}",
            f"- Log degree: {self.log_degree} -> {self.log_degree_final}",
            f"- Log inverse rates: {self.log_inv_rates}",
            f"- Folding factors (k_i): {self.folding_factors}",
            f"- Queries per round: {self.num_queries} (total {audit.total_queries})",
            f"- Min Hasse-Weil OOD soundness: {audit.min_ood_bits:.2f} bits",
            f"- Combined exact Fraction soundness: {audit.overall_bits:.2f} bits",
            f"- Assumptions: {self.assumptions_disclosure}",
        ]

    @classmethod
    def optimize(
        cls,
        *,
        name: str,
        log_degree: int,
        log_inv_rate: int,
        k0: int = 6,
        rdiv0: int = 8,
        k1: int = 4,
        rdiv1: int = 8,
        pow_bits: int = 16,
        s_ood: int = 1,
        genus_mode: str = "exact",
        target_bits: int = 128,
        hash_size_bits: int = 256,
    ) -> "SubHermitianAGWHIR | None":
        """
        Synthesize an exact-Fraction optimal `SubHermitianAGWHIR` instance
        for `(log_degree, log_inv_rate, k0, rdiv0, k1, rdiv1, pow_bits)` over
        F_{2^{16}} -> F_{2^{192}}, enforcing the mandatory `+2g` rectangular
        Artin-Schreier tensor subcode, verbatim `[LXYZ26]` Theorem 4.1,
        Subcode-MCA, binary-tree interleaved folding accidental-cancellation
        bound, and Hasse-Weil OOD bounds.
        """
        q_ext = 1 << 192
        sqrt_q_ext = 1 << 96
        base_bytes = 2
        ext_bytes = 24
        hash_bytes = hash_size_bits // 8

        k0_dim = 1 << log_degree
        n0 = k0_dim << log_inv_rate
        if n0 % (1 << k0) != 0 or k0_dim % (1 << k0) != 0:
            return None
        if rdiv0 <= 0 or (rdiv0 & (rdiv0 - 1)) != 0 or rdiv1 <= 0 or (rdiv1 & (rdiv1 - 1)) != 0:
            return None

        if n0 <= (1 << 24):
            curve, n_inter, n_curve0, g0, fib_tot = "H256", 1, n0, H256_GENUS, 8
        elif n0 <= (1 << 26):
            curve, n_inter, n_curve0, g0, fib_tot = "H256", n0 >> 24, 1 << 24, H256_GENUS, 8
        elif n0 <= (1 << 30):
            curve, n_inter, n_curve0, g0, fib_tot = (
                "T28",
                max(1, n0 >> 28),
                min(n0, 1 << 28),
                T28_GENUS,
                12,
            )
        else:
            return None

        if n_inter > (1 << k0):
            return None
        k_fib0 = k0 - (n_inter.bit_length() - 1)
        if k_fib0 < 0 or k_fib0 > fib_tot:
            return None

        dims: list[tuple[int, int, int, int, int, int, int]] = [
            (n0, k0_dim, k0, log_inv_rate, g0, n_curve0, k0_dim // n_inter)
        ]
        cum_fib = k_fib0
        k_cur = k0_dim >> k0
        cur_log_inv = log_inv_rate + (rdiv0.bit_length() - 1)
        n_cur = k_cur << cur_log_inv
        rdiv1_log = rdiv1.bit_length() - 1

        while k_cur > 64:
            if k_cur % (1 << k1) != 0 or n_cur % (1 << k1) != 0:
                return None
            if (n_cur >> k1) < 4:
                break
            g_cur = sub_hermitian_curve_genus(curve, cum_fib, genus_mode=genus_mode)
            if g_cur > 0:
                dims.append((n_cur, k_cur, k1, cur_log_inv, g_cur, n_cur, k_cur))
                cum_fib += k1
            else:
                dims.append(
                    (n_cur, k_cur, k1, cur_log_inv, 0, n_cur >> k1, k_cur >> k1)
                )
            k_cur >>= k1
            cur_log_inv += rdiv1_log
            n_cur = k_cur << cur_log_inv

        if k_cur > 256 or sub_hermitian_curve_genus(curve, cum_fib, genus_mode=genus_mode) > 0:
            return None

        m_rounds = len(dims)
        k_final = k_cur
        eps_target = Fraction(1, 1 << target_bits)
        best_cfg: tuple[int, SubHermitianAGWHIRConfig] | None = None

        for alg_den in (64, 8, 2):
            alg_budget = eps_target / alg_den
            per_r = alg_budget / (2 * m_rounds)
            rinfo: list[tuple[int, int, int, int, int, int, int, int, int]] = []
            ok = True
            for n_i, k_i, k_fold, l_inv, g_i, n_mca, k_mca in dims:
                arity = 1 << k_fold
                m_deg = (k_mca + 2 * g_i - 1) if g_i > 0 else k_mca
                if m_deg >= n_mca:
                    ok = False
                    break
                hi = int(math.floor((1.0 - math.sqrt(m_deg / n_mca)) * 1000)) - 1
                lo, best_r = 10, None
                while lo <= hi:
                    mid = (lo + hi) // 2
                    if g_i > 0:
                        rr = lxyz26_ag_mca_exact(n_mca, m_deg, g_i, mid, 1000, 1, True)
                    else:
                        rr = lxyz26_rs_mca_exact(n_mca, k_mca, mid, 1000, 1)
                    if rr is not None:
                        bad_1, l_i = rr
                        e_c = (mid * n_mca) // 1000
                        f_bad = (arity - 1) * bad_1 + max(0, arity - 2) * l_i * e_c
                        if (
                            q_ext > (l_i * (l_i + 1) // 2) * (arity - 1)
                            and Fraction(f_bad + l_i * 2 * k_fold, q_ext) <= per_r
                        ):
                            best_r = (mid, 1000, f_bad, l_i)
                            lo = mid + 1
                            continue
                    hi = mid - 1
                if best_r is None:
                    ok = False
                    break
                rinfo.append((n_i, k_i, k_fold, l_inv, g_i, *best_r))
            if not ok:
                continue

            qry_budget = (eps_target - alg_budget) * (1 << pow_bits)
            per_q = qry_budget / m_rounds
            ts: list[int] = []
            omds: list[Fraction] = []
            hs: list[int] = []
            ebs: list[int] = []
            for idx, (n_i, _, k_fold, _, _, dn, dd, _, _) in enumerate(rinfo):
                omd = Fraction(1, 1) - Fraction(dn, dd)
                omds.append(omd)
                hs.append((n_i >> k_fold).bit_length() - 1)
                ebs.append(base_bytes if idx == 0 else ext_bytes)
                t_est = max(
                    1,
                    int(
                        math.floor(
                            (-_exact_neg_log2_fraction(per_q)) / math.log2(float(omd))
                        )
                    ),
                )
                while omd**t_est > per_q:
                    t_est += 1
                ts.append(t_est)

            def calc_alg(t_list: list[int]) -> Fraction:
                tot = Fraction(0, 1)
                for idx, (_, k_i, k_fold, _, _, _, _, f_bad, l_i) in enumerate(rinfo):
                    is_fin = idx == m_rounds - 1
                    k_nx = k_i >> k_fold
                    g_nx = 0 if is_fin else rinfo[idx + 1][4]
                    l_nx = 1 if is_fin else rinfo[idx + 1][8]
                    tot += Fraction(f_bad + l_i * 2 * k_fold, q_ext)
                    if not is_fin:
                        deg_nx = (k_nx + 2 * g_nx - 1) if g_nx > 0 else (k_nx - 1)
                        c_pts = (q_ext + 1 - 2 * g_nx * sqrt_q_ext) if g_nx > 0 else q_ext
                        tot += Fraction(l_nx * (l_nx - 1) // 2, 1) * (
                            Fraction(deg_nx, c_pts) ** s_ood
                        )
                        tot += Fraction(l_nx * (s_ood + t_list[idx]), q_ext)
                return tot

            def round_bytes(idx: int, t_val: int) -> int:
                return (
                    t_val * (1 << rinfo[idx][2]) * ebs[idx]
                    + _merkle_siblings_worst(hs[idx], t_val) * hash_bytes
                )

            tot_alg = calc_alg(ts)
            if tot_alg >= eps_target:
                continue
            cap = (eps_target - tot_alg) * (1 << pow_bits)
            q_errs = [omds[i] ** ts[i] for i in range(m_rounds)]
            q_sum = sum(q_errs, Fraction(0, 1))
            improved = True
            while improved:
                improved = False
                for i in sorted(
                    range(m_rounds),
                    key=lambda idx: round_bytes(idx, ts[idx]) - round_bytes(idx, max(1, ts[idx] - 1)),
                    reverse=True,
                ):
                    if ts[i] <= 1:
                        continue
                    ne = omds[i] ** (ts[i] - 1)
                    if q_sum - q_errs[i] + ne <= cap:
                        q_sum = q_sum - q_errs[i] + ne
                        q_errs[i] = ne
                        ts[i] -= 1
                        improved = True
                        break
                if improved:
                    continue
                best_sw = None
                for i in range(m_rounds):
                    if ts[i] <= 1:
                        continue
                    save_i = round_bytes(i, ts[i]) - round_bytes(i, ts[i] - 1)
                    add_i = omds[i] ** (ts[i] - 1) - q_errs[i]
                    for j in range(m_rounds):
                        if j == i:
                            continue
                        cost_j = round_bytes(j, ts[j] + 1) - round_bytes(j, ts[j])
                        if cost_j >= save_i:
                            continue
                        sub_j = q_errs[j] - (omds[j] ** (ts[j] + 1))
                        if q_sum + add_i - sub_j <= cap:
                            if best_sw is None or (save_i - cost_j) > best_sw[0]:
                                best_sw = (save_i - cost_j, i, j)
                if best_sw is not None:
                    _, i, j = best_sw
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

            tot_alg = calc_alg(ts)
            tot_qry = sum((omds[i] ** ts[i] for i in range(m_rounds)), Fraction(0, 1))
            if tot_alg + tot_qry / (1 << pow_bits) > eps_target:
                continue

            tot_b = k_final * ext_bytes
            for idx in range(m_rounds):
                tot_b += round_bytes(idx, ts[idx])
                tot_b += (
                    hash_bytes
                    + (0 if idx == m_rounds - 1 else s_ood * ext_bytes)
                    + 2 * rinfo[idx][2] * ext_bytes
                )

            cfg = SubHermitianAGWHIRConfig(
                name=name,
                curve=curve,
                log_degree=log_degree,
                rounds=tuple(
                    SubHermitianAGRound(
                        log_inv_rate=rinfo[idx][3],
                        folding_factor=rinfo[idx][2],
                        delta=Fraction(rinfo[idx][5], rinfo[idx][6]),
                        num_queries=ts[idx],
                        pow_bits_query=pow_bits,
                        pow_bits_commit=0,
                        num_ood_samples=s_ood,
                    )
                    for idx in range(m_rounds)
                ),
                field=GF2_16_EXT12,
                hash_size_bits=hash_size_bits,
                genus_mode=genus_mode,
                target_bits=target_bits,
            )
            if best_cfg is None or tot_b < best_cfg[0]:
                best_cfg = (tot_b, cfg)

        if best_cfg is None:
            return None
        return cls(best_cfg[1])


def preset_sub_hermitian_ag_whir_profiles() -> dict[str, SubHermitianAGWHIR]:
    """
    Return the verified suite of standalone `SubHermitianAGWHIR` profiles across
    `K = 2^{20}` (`H256`) and `K = 2^{24}` (`T28`) for `R_0 in {1/16, 1/32, 1/64}`
    at `16b` and `0b` PoW.
    """
    specs = [
        ("h256_k20_r16_16b", 20, 4, 16),
        ("h256_k20_r32_16b", 20, 5, 16),
        ("h256_k20_r64_16b", 20, 6, 16),
        ("h256_k20_r64_0b", 20, 6, 0),
        ("t28_k24_r16_16b", 24, 4, 16),
        ("t28_k24_r32_16b", 24, 5, 16),
        ("t28_k24_r64_16b", 24, 6, 16),
        ("t28_k24_r64_0b", 24, 6, 0),
    ]
    out: dict[str, SubHermitianAGWHIR] = {}
    for pname, log_deg, log_inv, pow_b in specs:
        inst = SubHermitianAGWHIR.optimize(
            name=pname,
            log_degree=log_deg,
            log_inv_rate=log_inv,
            k0=6,
            rdiv0=8,
            k1=4,
            rdiv1=8,
            pow_bits=pow_b,
            s_ood=1,
            genus_mode="exact",
        )
        assert inst is not None, f"AG-WHIR preset {pname} unexpectedly infeasible"
        out[pname] = inst
    return out
