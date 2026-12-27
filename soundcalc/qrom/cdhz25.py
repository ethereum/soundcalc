"""
Opt-in non-interactive ROM and QROM BCS soundness diagnostic (CDHZ25 Theorem 11.3).

By default, soundcalc reports the interactive round-by-round (RBR) soundness of
the underlying IOP, where a round with raw soundness error `eps_raw` and `g`
bits of Proof-of-Work (PoW) grinding is credited with classical RBR error
`eps_rbr = eps_raw * 2^{-g}`.

This module implements the opt-in compilation from interactive RBR soundness to
non-interactive argument soundness via the BCS transform:

1. Classical Random Oracle Model (ROM):
   Following BCS16 (ePrint 2016/116), CCHLRR19 (ePrint 2019/1261), and
   GMW25 (Garreta, Mohnblatt, Wagner, ePrint 2025/1993), a T-query classical
   adversary achieves soundness error at most:

       eps_ROM(T) = (T + 1) * eps_rbr + 3 * (T + q_V + 1)^2 / 2^{lambda_H}

2. Quantum Random Oracle Model (QROM), CDHZ25 Theorem 11.3:
   Following Chiesa, Di, Hu, and Zheng (ePrint 2025/2166, EUROCRYPT 2026,
   Theorem 11.3) together with the shared-hash-oracle Merkle extraction bound
   for k_c Merkle trees sharing one hash oracle, a t-query quantum adversary
   achieves straight-line knowledge-soundness error at most:

       eps_QROM(t) = eps_FS(t) + eps_Merkle(t)

   where:
       eps_FS(t)     = 320 * (t + k + 1) * (t + k) * eps_rbr
       eps_Merkle(t) = (
           1280 * t * (2 * t + 1)^2
           + 320 * c_oracle * (t + 2) * (t + 2 + q_V + k)^2
           + 160 * q_V^2 * (k_c + 2 * (t + 1 + k + q_V) + 2)
       ) / 2^{lambda_H}

   Here:
   - `t` is the adversary's quantum query budget;
   - `k` is the number of Fiat-Shamir challenge groups / rounds;
   - `k_c` is the number of Merkle trees committed per proof;
   - `q_V` is the maximum number of hash queries performed by the verifier;
   - `lambda_H` is the Merkle / hash digest length in bits;
   - `c_oracle = k_c + 2` when all Merkle trees share one random oracle
     (Naraghi's shared-oracle refinement of CDHZ25), or `c_oracle = 3` when
     each Merkle tree uses an independent random oracle (baseline CDHZ25
     Theorem 11.3, scaling by `(k_c + 2) / 3`).

Crucial accounting note on PoW grinding in QROM:
In `eps_FS(t) = 320 * (t + k + 1) * (t + k) * eps_rbr`, the classical single-try
transition error `eps_rbr = eps_raw * 2^{-g}` is NOT pre-halved before insertion.
Because `eps_FS(t)` scales quadratically in `t`, solving `eps_FS(t) <= 1/2`
automatically takes a square root of `1 / eps_rbr`, yielding:

    log2(T_Q) ~= (b_raw + g - log2(640)) / 2 = b_raw / 2 + g / 2 - 4.661

Thus `g` bits of PoW grinding automatically contribute `g / 2` quantum query bits
under CDHZ25 Theorem 11.3 (never double-halved). Separately, we also report:
- `classical_iop_rbr_bits`: `min_i (b_raw_i + g_i)` (soundcalc default);
- `classical_iop_rbr_bits_no_pow`: `min_i b_raw_i` (zero-grinding IOP floor);
- `grover_adjusted_pow_rbr_bits`: `min_i (b_raw_i + g_i / 2)` (classical-scale
  diagnostic crediting PoW only at its Grover work factor `g / 2`);
- `grover_attack_ceiling_bits`: `min(b_rbr / 2 + log2(pi / 4), lambda_H / 3)`.

All error evaluations and query-security bisections use exact `fractions.Fraction`
and arbitrary-precision integer arithmetic, avoiding floating-point underflow.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from typing import Callable

from soundcalc.circuits.circuit import Circuit
from soundcalc.circuits.deep_ali import DeepAliCircuit
from soundcalc.circuits.jagged import JaggedCircuit
from soundcalc.circuits.swirl.circuit import SWIRLCircuit
from soundcalc.pcs.fri import FRI
from soundcalc.pcs.stir import STIR
from soundcalc.pcs.whir import WHIR


# Exact rational precision exponent for converting fractional bit counts into a
# guaranteed rational upper bound on 2^{-bits}.
_FRAC_BITS_PRECISION = 52
_FRAC_BITS_SCALE = 1 << _FRAC_BITS_PRECISION

# Certified rational bounds on pi (accurate to 15 decimal digits) for exact
# rational BHT collision bounds:
#   Q_BHT(n) = 3 * (pi / 8)^{2/3} * 2^{n / 3}
# Cubing eliminates fractional exponents:
#   Q_BHT(n)^3 = (27 * pi^2 / 64) * 2^n.
_PI_LOWER_BOUND = Fraction(3141592653589793, 10**15)
_PI_UPPER_BOUND = Fraction(3141592653589794, 10**15)
_BHT_COEFF_CUBED_LB = Fraction(27, 64) * _PI_LOWER_BOUND * _PI_LOWER_BOUND
_BHT_COEFF_CUBED_UB = Fraction(27, 64) * _PI_UPPER_BOUND * _PI_UPPER_BOUND
_DEFAULT_DIGEST_PROBES = (256, 384, 392, 397, 398, 400, 512)


def _bits_to_exact_error_ub(bits: float) -> Fraction:
    """
    Convert a non-negative security bit count `b` into a certified exact
    rational upper bound `eps >= 2^{-b}`.

    For exact integers (such as soundcalc's floored per-round bit counts),
    this returns the exact Fraction `1 / 2^b`. For fractional bit counts
    `b = k + f` with `0 < f < 1`, this returns a rational upper bound accurate
    to 52 bits of significand and never underestimates the error.
    """
    if math.isnan(bits):
        raise ValueError("Security bits cannot be NaN")
    if bits <= 0.0:
        return Fraction(1, 1)
    if math.isinf(bits):
        return Fraction(0, 1)

    if isinstance(bits, int) or float(bits).is_integer():
        return Fraction(1, 1 << int(bits))

    whole = math.floor(bits)
    frac = bits - whole
    # Upper bound on 2^{-frac} in (0.5, 1.0): ceil(2^{-frac} * 2^52) / 2^52.
    scaled_num = math.ceil(math.ldexp(2.0 ** (-frac), _FRAC_BITS_PRECISION))
    return Fraction(scaled_num, _FRAC_BITS_SCALE << whole)


def _exact_log2_int(value: int) -> float:
    """
    Compute log2(value) accurately for arbitrarily large positive integers
    without overflowing IEEE 754 float conversion.
    """
    if value <= 0:
        return 0.0
    bit_len = value.bit_length()
    if bit_len <= 1020:
        return math.log2(value)
    # Shift down to top 53 bits so float conversion is exact to ULP.
    shift = bit_len - 53
    mantissa = value >> shift
    return shift + math.log2(mantissa)


def _exact_neg_log2_fraction(value: Fraction) -> float:
    """
    Compute -log2(value) accurately for an arbitrary positive Fraction without
    floating-point underflow on very small errors (e.g. 2^{-2000}).
    """
    if value <= 0:
        return math.inf
    return _exact_log2_int(value.denominator) - _exact_log2_int(value.numerator)


def _combine_bits_additive(bits_a: float, bits_b: float) -> float:
    """Numerically stable -log2(2^{-bits_a} + 2^{-bits_b})."""
    if math.isinf(bits_a) and bits_a > 0:
        return bits_b
    if math.isinf(bits_b) and bits_b > 0:
        return bits_a
    lo, hi = (bits_a, bits_b) if bits_a <= bits_b else (bits_b, bits_a)
    return max(0.0, lo - math.log2(1.0 + 2.0 ** (lo - hi)))


@dataclass(frozen=True)
class RoundSoundnessInput:
    """
    Per-round classical RBR soundness input for BCS / QROM analysis.

    Attributes:
        name: Descriptive label for the round (e.g. "query phase", "fold(i=0,s=1)").
        rbr_bits_with_pow: Classical RBR security bits INCLUDING any PoW grinding
            applied to this round (`-log2(eps_raw * 2^{-pow_bits})`).
        pow_bits: Proof-of-Work grinding bits credited to this round (>= 0).
        rbr_error_with_pow: Optional exact rational RBR error (including PoW).
            When provided, this exact Fraction is used directly instead of
            converting `rbr_bits_with_pow`.
        rbr_error_no_pow: Optional exact rational RBR error with PoW stripped.
            Use this for combined rounds that sum a PoW-protected term and an
            unground term (such as SWIRL's `whir_shift_rbr = whir_query +
            whir_gamma_batching`) so PoW is never over-subtracted from the
            unground sub-term.
        rbr_bits_grover_pow: Optional classical-scale security bits when PoW is
            credited at `g / 2` for mixed-PoW combined rounds.
    """

    name: str
    rbr_bits_with_pow: float
    pow_bits: int = 0
    rbr_error_with_pow: Fraction | None = None
    rbr_error_no_pow: Fraction | None = None
    rbr_bits_grover_pow: float | None = None

    def __post_init__(self) -> None:
        if self.pow_bits < 0:
            raise ValueError(f"pow_bits must be >= 0, got {self.pow_bits}")
        if self.rbr_error_with_pow is not None and self.rbr_error_with_pow < 0:
            raise ValueError("rbr_error_with_pow must be >= 0")
        if self.rbr_error_no_pow is not None and self.rbr_error_no_pow < 0:
            raise ValueError("rbr_error_no_pow must be >= 0")
        if self.rbr_bits_grover_pow is not None and self.rbr_bits_grover_pow < 0:
            raise ValueError("rbr_bits_grover_pow must be >= 0")

    def error_with_pow(self) -> Fraction:
        """Exact rational classical RBR error including PoW grinding."""
        if self.rbr_error_with_pow is not None:
            return self.rbr_error_with_pow
        return _bits_to_exact_error_ub(self.rbr_bits_with_pow)

    def error_no_pow(self) -> Fraction:
        """Exact rational raw IOP RBR error with PoW grinding removed."""
        if self.rbr_error_no_pow is not None:
            return min(self.rbr_error_no_pow, Fraction(1, 1))
        raw = self.error_with_pow() * (1 << self.pow_bits)
        return min(raw, Fraction(1, 1))

    def bits_with_pow(self) -> float:
        """Classical RBR security bits including PoW grinding."""
        if self.rbr_error_with_pow is not None:
            return _exact_neg_log2_fraction(self.rbr_error_with_pow)
        return float(self.rbr_bits_with_pow)

    def bits_no_pow(self) -> float:
        """Raw IOP RBR security bits with PoW grinding stripped."""
        if self.rbr_error_no_pow is not None:
            return max(0.0, _exact_neg_log2_fraction(self.error_no_pow()))
        return max(0.0, self.bits_with_pow() - self.pow_bits)

    def bits_grover_adjusted_pow(self) -> float:
        """
        Per-round security bits on the classical scale when PoW grinding is
        credited only at its Grover work factor (`g -> g / 2`).
        """
        if self.rbr_bits_grover_pow is not None:
            return float(self.rbr_bits_grover_pow)
        return max(0.0, self.bits_no_pow() + 0.5 * self.pow_bits)


@dataclass(frozen=True)
class BCSParameters:
    """
    Parameters governing the non-interactive BCS transform over a hash-based IOP.

    Attributes:
        rounds: Non-empty sequence of per-round classical RBR soundness inputs.
        hash_size_bits: Output length lambda_H of the Merkle / Fiat-Shamir hash
            function in bits (e.g. 256 for SHA-256 / Keccak-256, 248 for
            8-element KoalaBear Poseidon2).
        num_merkle_trees: Number k_c of Merkle trees committed in the proof.
        verifier_hash_queries: Maximum number q_V of hash calls executed by the
            verifier while checking Merkle authentication paths and transcript.
        num_challenge_groups: Number k of Fiat-Shamir challenge groups / rounds.
            Defaults to `len(rounds)` when None.
        shared_hash_oracle: If True (default), models all k_c Merkle trees as
            sharing a single hash oracle (scaling the CDHZ25 Merkle extraction
            factor from 3 to k_c + 2). If False, models each Merkle tree with
            its own domain-separated independent oracle (factor 3).
        target_advantage: Soundness error threshold for query security
            (default `Fraction(1, 2)`, matching standard `eps(T) <= 1/2`).
    """

    rounds: tuple[RoundSoundnessInput, ...]
    hash_size_bits: int = 256
    num_merkle_trees: int = 1
    verifier_hash_queries: int = 0
    num_challenge_groups: int | None = None
    shared_hash_oracle: bool = True
    target_advantage: Fraction = Fraction(1, 2)

    def __post_init__(self) -> None:
        if not self.rounds:
            raise ValueError("BCSParameters requires at least one round")
        if self.hash_size_bits <= 0:
            raise ValueError(f"hash_size_bits must be > 0, got {self.hash_size_bits}")
        if self.num_merkle_trees < 0:
            raise ValueError(f"num_merkle_trees must be >= 0, got {self.num_merkle_trees}")
        if self.verifier_hash_queries < 0:
            raise ValueError(
                f"verifier_hash_queries must be >= 0, got {self.verifier_hash_queries}"
            )
        if self.num_challenge_groups is not None and self.num_challenge_groups <= 0:
            raise ValueError(
                f"num_challenge_groups must be > 0, got {self.num_challenge_groups}"
            )
        if not (Fraction(0, 1) < self.target_advantage <= Fraction(1, 1)):
            raise ValueError(
                f"target_advantage must be in (0, 1], got {self.target_advantage}"
            )

    def effective_num_challenge_groups(self) -> int:
        if self.num_challenge_groups is not None:
            return self.num_challenge_groups
        return len(self.rounds)

    def worst_rbr_round(self, include_pow: bool = True) -> RoundSoundnessInput:
        # Break equal-error ties in favor of the round carrying higher PoW
        # grinding so PoW-dependent bottlenecks are never masked by an unground
        # round at the same integer bit level (e.g. ZisK Main / Final_Compressed).
        if include_pow:
            return max(self.rounds, key=lambda r: (r.error_with_pow(), r.pow_bits))
        return max(self.rounds, key=lambda r: (r.error_no_pow(), r.pow_bits))

    def max_rbr_error(self, include_pow: bool = True) -> Fraction:
        worst = self.worst_rbr_round(include_pow=include_pow)
        return worst.error_with_pow() if include_pow else worst.error_no_pow()


@dataclass(frozen=True)
class QROMDiagnosticReport:
    """
    Complete classical vs. QROM non-interactive BCS diagnostic summary.

    Separates:
    - Interactive IOP RBR bits (with PoW and without PoW);
    - Per-round Grover-adjusted PoW bits (`g -> g / 2` on the classical scale);
    - Classical ROM BCS query security (BCS16 / GMW25);
    - Theoretical Grover attack ceiling (`min(b_rbr / 2 + log2(pi/4), lambda_H / 3)`);
    - Provable QROM straight-line extraction security under CDHZ25 Theorem 11.3
      (both with PoW and without PoW), with exact max query counts and exact
      Fiat-Shamir vs. Merkle error breakdown at `T_Q`.
    """

    label: str
    hash_size_bits: int
    num_merkle_trees: int
    verifier_hash_queries: int
    num_challenge_groups: int
    max_round_pow_bits: int
    bottleneck_round: str
    bottleneck_round_pow_bits: int
    classical_iop_rbr_bits: float
    classical_iop_rbr_bits_no_pow: float
    grover_adjusted_pow_rbr_bits: float
    classical_rom_bcs_bits: float
    classical_rom_max_queries: int
    grover_attack_ceiling_bits: float
    qrom_cdhz25_bits: float
    qrom_cdhz25_max_queries: int
    qrom_cdhz25_bits_no_pow: float
    qrom_cdhz25_max_queries_no_pow: int
    qrom_fs_error_at_tq: Fraction
    qrom_merkle_error_at_tq: Fraction
    qrom_dominant_term: str


def classical_rom_bcs_error(
    params: BCSParameters,
    queries: int,
    *,
    include_pow: bool = True,
) -> Fraction:
    """
    Exact rational classical ROM BCS soundness error bound for a T-query
    adversary (BCS16 / CCHLRR19 / GMW25 ePrint 2025/1993):

        eps_ROM(T) = (T + 1) * eps_rbr + 3 * (T + q_V + 1)^2 / 2^{lambda_H}
    """
    if queries < 0:
        raise ValueError(f"queries must be >= 0, got {queries}")

    eps_rbr = params.max_rbr_error(include_pow=include_pow)
    fs_term = (queries + 1) * eps_rbr
    total_q = queries + params.verifier_hash_queries + 1
    merkle_term = Fraction(3 * total_q * total_q, 1 << params.hash_size_bits)
    return fs_term + merkle_term


def qrom_cdhz25_merkle_error(
    hash_size_bits: int,
    queries: int,
    *,
    num_merkle_trees: int = 5,
    verifier_hash_queries: int = 0,
    num_challenge_groups: int = 10,
    shared_hash_oracle: bool = True,
) -> Fraction:
    """
    Exact rational CDHZ25 (ePrint 2025/2166, Theorem 11.3) Merkle/hash
    extraction error term `eps_Merkle(t)` for a `t`-query quantum adversary:

        eps_Merkle(t) = (
            1280 * t * (2 * t + 1)^2
            + 320 * c_oracle * (t + 2) * (t + 2 + q_V + k)^2
            + 160 * q_V^2 * (k_c + 2 * (t + 1 + k + q_V) + 2)
        ) / 2^{lambda_H}

    where `c_oracle = max(3, k_c + 2)` when all `k_c` Merkle trees share a
    single random oracle, and `c_oracle = 3` when each tree uses an independent
    domain-separated oracle.
    """
    if hash_size_bits <= 0:
        raise ValueError(f"hash_size_bits must be > 0, got {hash_size_bits}")
    if queries < 0:
        raise ValueError(f"queries must be >= 0, got {queries}")
    if num_merkle_trees < 0:
        raise ValueError(f"num_merkle_trees must be >= 0, got {num_merkle_trees}")
    if verifier_hash_queries < 0:
        raise ValueError(
            f"verifier_hash_queries must be >= 0, got {verifier_hash_queries}"
        )
    if num_challenge_groups <= 0:
        raise ValueError(
            f"num_challenge_groups must be > 0, got {num_challenge_groups}"
        )

    t = queries
    k = num_challenge_groups
    k_c = num_merkle_trees
    q_v = verifier_hash_queries

    c_oracle = max(3, k_c + 2) if shared_hash_oracle else 3
    q_total = t + 2 + q_v + k
    merkle_num = (
        1280 * t * (2 * t + 1) * (2 * t + 1)
        + 320 * c_oracle * (t + 2) * q_total * q_total
        + 160 * q_v * q_v * (k_c + 2 * (t + 1 + k + q_v) + 2)
    )
    return Fraction(merkle_num, 1 << hash_size_bits)


def qrom_cdhz25_error_components(
    params: BCSParameters,
    queries: int,
    *,
    include_pow: bool = True,
) -> tuple[Fraction, Fraction]:
    """
    Exact rational components `(eps_fs, eps_merkle)` of the CDHZ25
    (ePrint 2025/2166, Theorem 11.3) QROM straight-line knowledge-soundness
    bound for a t-query quantum adversary:

        eps_fs(t)     = 320 * (t + k + 1) * (t + k) * eps_rbr
        eps_merkle(t) = (
            1280 * t * (2 * t + 1)^2
            + 320 * c_oracle * (t + 2) * (t + 2 + q_V + k)^2
            + 160 * q_V^2 * (k_c + 2 * (t + 1 + k + q_V) + 2)
        ) / 2^{lambda_H}

    where `c_oracle = k_c + 2` for a shared Merkle hash oracle (default) and
    `c_oracle = 3` for distinct domain-separated Merkle tree oracles.
    """
    if queries < 0:
        raise ValueError(f"queries must be >= 0, got {queries}")

    t = queries
    k = params.effective_num_challenge_groups()
    eps_rbr = params.max_rbr_error(include_pow=include_pow)

    fs_term = 320 * (t + k + 1) * (t + k) * eps_rbr
    merkle_term = qrom_cdhz25_merkle_error(
        hash_size_bits=params.hash_size_bits,
        queries=t,
        num_merkle_trees=params.num_merkle_trees,
        verifier_hash_queries=params.verifier_hash_queries,
        num_challenge_groups=k,
        shared_hash_oracle=params.shared_hash_oracle,
    )
    return fs_term, merkle_term


def qrom_cdhz25_error(
    params: BCSParameters,
    queries: int,
    *,
    include_pow: bool = True,
) -> Fraction:
    """
    Total exact rational QROM straight-line BCS soundness error under CDHZ25
    Theorem 11.3: `eps_QROM(t) = eps_fs(t) + eps_merkle(t)`.
    """
    fs_term, merkle_term = qrom_cdhz25_error_components(
        params,
        queries,
        include_pow=include_pow,
    )
    return fs_term + merkle_term


def exact_query_security_bits(
    error_fn: Callable[[int], Fraction],
    target_advantage: Fraction = Fraction(1, 2),
) -> tuple[int, float]:
    """
    Find the exact largest non-negative integer `T_max` such that
    `error_fn(T_max) <= target_advantage`, returning `(T_max, log2(T_max))`.

    Uses exact integer exponential bracketing followed by binary search,
    requiring `error_fn` to be monotonically non-decreasing in `T >= 0`.
    """
    if error_fn(0) > target_advantage:
        return 0, 0.0

    lo = 0
    hi = 1
    while error_fn(hi) <= target_advantage:
        lo = hi
        hi <<= 1
        # Guard against degenerate zero-error functions.
        if hi.bit_length() > 4096:
            return hi, float(hi.bit_length() - 1)

    while lo + 1 < hi:
        mid = (lo + hi) >> 1
        if error_fn(mid) <= target_advantage:
            lo = mid
        else:
            hi = mid

    return lo, _exact_log2_int(lo)


def analyze_bcs_qrom(
    params: BCSParameters,
    *,
    label: str = "BCS",
) -> QROMDiagnosticReport:
    """
    Compute the full classical vs. QROM non-interactive BCS diagnostic report.
    """
    worst_with_pow = params.worst_rbr_round(include_pow=True)
    worst_no_pow = params.worst_rbr_round(include_pow=False)

    classical_rbr_bits = worst_with_pow.bits_with_pow()
    classical_rbr_bits_no_pow = worst_no_pow.bits_no_pow()
    grover_adj_pow_bits = min(r.bits_grover_adjusted_pow() for r in params.rounds)

    t_c, rom_bits = exact_query_security_bits(
        lambda t: classical_rom_bcs_error(params, t, include_pow=True),
        target_advantage=params.target_advantage,
    )

    t_q, qrom_bits = exact_query_security_bits(
        lambda t: qrom_cdhz25_error(params, t, include_pow=True),
        target_advantage=params.target_advantage,
    )
    t_q_no_pow, qrom_bits_no_pow = exact_query_security_bits(
        lambda t: qrom_cdhz25_error(params, t, include_pow=False),
        target_advantage=params.target_advantage,
    )

    fs_at_tq, merkle_at_tq = qrom_cdhz25_error_components(
        params,
        t_q,
        include_pow=True,
    )
    dominant = "fiat_shamir_rbr" if fs_at_tq >= merkle_at_tq else "merkle_hash"

    # Single-round Grover attack ceiling: (pi / 4) * sqrt(1 / eps_rbr),
    # capped by the BHT quantum collision ceiling 2^{lambda_H / 3}.
    grover_fs_ceiling = 0.5 * classical_rbr_bits + math.log2(math.pi / 4.0)
    bht_collision_ceiling = params.hash_size_bits / 3.0
    grover_ceiling = max(0.0, min(grover_fs_ceiling, bht_collision_ceiling))

    return QROMDiagnosticReport(
        label=label,
        hash_size_bits=params.hash_size_bits,
        num_merkle_trees=params.num_merkle_trees,
        verifier_hash_queries=params.verifier_hash_queries,
        num_challenge_groups=params.effective_num_challenge_groups(),
        max_round_pow_bits=max(r.pow_bits for r in params.rounds),
        bottleneck_round=worst_with_pow.name,
        bottleneck_round_pow_bits=worst_with_pow.pow_bits,
        classical_iop_rbr_bits=classical_rbr_bits,
        classical_iop_rbr_bits_no_pow=classical_rbr_bits_no_pow,
        grover_adjusted_pow_rbr_bits=grover_adj_pow_bits,
        classical_rom_bcs_bits=rom_bits,
        classical_rom_max_queries=t_c,
        grover_attack_ceiling_bits=grover_ceiling,
        qrom_cdhz25_bits=qrom_bits,
        qrom_cdhz25_max_queries=t_q,
        qrom_cdhz25_bits_no_pow=qrom_bits_no_pow,
        qrom_cdhz25_max_queries_no_pow=t_q_no_pow,
        qrom_fs_error_at_tq=fs_at_tq,
        qrom_merkle_error_at_tq=merkle_at_tq,
        qrom_dominant_term=dominant,
    )


def _extract_pcs_metadata(
    circuit: Circuit,
) -> tuple[int, int, int, dict[str, int]]:
    """
    Extract `(hash_size_bits, num_merkle_trees, verifier_hash_queries, pow_map)`
    from any live soundcalc Circuit without mutating the circuit.
    """
    pow_map: dict[str, int] = {}

    if isinstance(circuit, SWIRLCircuit):
        whir = circuit.pcs
        params = circuit.params
        hash_bits = whir.hash_size_bits
        # Initial commitment trees (default 2) plus one tree per non-final WHIR
        # folded oracle (num_iterations - 1).
        init_trees = circuit.proof_size_num_commitments or 2
        num_trees = init_trees + max(whir.num_iterations - 1, 0)

        q_v = 0
        for i in range(whir.num_iterations):
            depth = whir.log_degrees[i] + whir.log_inv_rates[i] - whir.folding_factors[i]
            trees_at_layer = init_trees if i == 0 else 1
            q_v += trees_at_layer * whir.num_queries[i] * max(depth, 1)

        # Map SWIRL component keys to their PoW grinding bits.
        pow_map["whir_mu_batching"] = params.whir.mu_pow_bits
        pow_map["whir_proximity_gaps"] = params.whir.folding_pow_bits
        pow_map["whir_sumcheck"] = params.whir.folding_pow_bits
        pow_map["whir_fold_rbr"] = params.whir.folding_pow_bits
        pow_map["whir_query"] = params.whir.query_phase_pow_bits
        pow_map["whir_shift_rbr"] = params.whir.query_phase_pow_bits
        pow_map["logup"] = params.logup.pow_bits
        return hash_bits, num_trees, q_v, pow_map

    if isinstance(circuit, JaggedCircuit):
        fri = circuit._jagged_pcs.dense_pcs
        hash_bits, num_trees, q_v, pow_map = _extract_fri_metadata(fri)
        for lookup in circuit.get_lookups():
            pow_map[lookup.get_name()] = lookup.config.grinding_bits_lookup
        return hash_bits, num_trees, q_v, pow_map

    if isinstance(circuit, DeepAliCircuit):
        pcs = circuit.pcs
        if isinstance(pcs, FRI):
            hash_bits, num_trees, q_v, pow_map = _extract_fri_metadata(pcs)
        elif isinstance(pcs, WHIR):
            hash_bits, num_trees, q_v, pow_map = _extract_whir_metadata(pcs)
        elif isinstance(pcs, STIR):
            hash_bits, num_trees, q_v, pow_map = _extract_stir_metadata(pcs)
        else:
            hash_bits, num_trees, q_v, pow_map = 256, 1, 0, {}

        pow_map["DEEP"] = circuit.grinding_deep
        for lookup in circuit.get_lookups():
            pow_map[lookup.get_name()] = lookup.config.grinding_bits_lookup
        return hash_bits, num_trees, q_v, pow_map

    return 256, 1, 0, pow_map


def _extract_fri_metadata(fri: FRI) -> tuple[int, int, int, dict[str, int]]:
    init_trees = len(fri.initial_tree_widths) if fri.initial_tree_widths else 1
    num_trees = init_trees + fri.FRI_rounds_n

    n = int(fri.D)
    q_v = init_trees * fri.num_queries * max(math.ceil(math.log2(n)), 1)
    for factor in fri.FRI_folding_factors:
        num_leafs = max(n // int(factor), 1)
        q_v += fri.num_queries * max(math.ceil(math.log2(num_leafs)), 1)
        n = num_leafs

    pow_map: dict[str, int] = {
        "batching": fri.grinding_batching_phase,
        "query phase": fri.grinding_query_phase,
    }
    for i in range(fri.FRI_rounds_n):
        pow_map[f"commit round {i + 1}"] = fri.grinding_commit_phase
    return fri.hash_size_bits, num_trees, q_v, pow_map


def _extract_whir_metadata(whir: WHIR) -> tuple[int, int, int, dict[str, int]]:
    num_trees = whir.num_iterations
    q_v = 0
    for i in range(whir.num_iterations):
        depth = whir.log_degrees[i] + whir.log_inv_rates[i] - whir.folding_factors[i]
        q_v += whir.num_queries[i] * max(depth, 1)

    pow_map: dict[str, int] = {"batching": whir.grinding_batching_phase}
    for i in range(whir.num_iterations):
        for s_idx, g in enumerate(whir.grinding_bits_folding[i], start=1):
            pow_map[f"fold(i={i},s={s_idx})"] = g
        if i >= 1:
            pow_map[f"OOD(i={i})"] = whir.grinding_bits_ood[i - 1]
            pow_map[f"Shift(i={i})"] = whir.grinding_bits_queries[i - 1]
    pow_map["fin"] = whir.grinding_bits_queries[-1]
    return whir.hash_size_bits, num_trees, q_v, pow_map


def _extract_stir_metadata(stir: STIR) -> tuple[int, int, int, dict[str, int]]:
    init_trees = len(stir.initial_tree_widths) if stir.initial_tree_widths else 1
    num_trees = init_trees + stir.num_iterations

    batched_depth = stir.log_degrees[0] + stir.log_inv_rates[0]
    q_v = init_trees * stir.num_queries[0] * max(batched_depth, 1)
    for i in range(stir.num_iterations):
        depth = stir.log_degrees[i] + stir.log_inv_rates[i] - stir.folding_factors[i]
        q_v += stir.num_queries[i] * max(depth, 1)

    pow_map: dict[str, int] = {
        "batching": stir.grinding_batching_phase,
        "fold(i=0)": stir.grinding_bits_folding,
    }
    for i in range(1, stir.num_iterations):
        pow_map[f"OOD(i={i})"] = stir.grinding_bits_ood[i - 1]
        pow_map[f"shift(i={i})"] = stir.grinding_bits_queries[i - 1]
    pow_map["fin"] = stir.grinding_bits_queries[-1]
    return stir.hash_size_bits, num_trees, q_v, pow_map


def analyze_circuit_qrom(
    circuit: Circuit,
    *,
    regime_name: str | None = None,
    shared_hash_oracle: bool = True,
    target_advantage: Fraction = Fraction(1, 2),
    num_challenge_groups: int | None = None,
) -> QROMDiagnosticReport:
    """
    Opt-in bridge that evaluates any live soundcalc Circuit under classical ROM
    and QROM (CDHZ25 Theorem 11.3) without modifying default soundcalc outputs.

    When `regime_name` is None, selects the regime with the highest classical
    total security bits (matching soundcalc's summary convention).

    When `num_challenge_groups` is None, defaults to the count of deduplicated
    reported round keys (`len(rounds)`). Because soundcalc aggregates some
    multi-round sub-protocols (e.g. `gkr_sumcheck`, `zerocheck`, `reduce to
    dense PCS`) under one summary key, `len(rounds)` is a lower bound on the
    transcript's exact challenge-group count; callers with an exact transcript
    count may pass `num_challenge_groups` explicitly.
    """
    all_regimes = circuit.get_security_levels()
    if not all_regimes:
        raise ValueError(f"Circuit {circuit.get_name()!r} reported no regimes")

    if regime_name is None:
        selected_regime = max(
            all_regimes.keys(),
            key=lambda name: all_regimes[name]["total"],
        )
    else:
        if regime_name not in all_regimes:
            raise KeyError(
                f"Regime {regime_name!r} not available for circuit "
                f"{circuit.get_name()!r}; available: {sorted(all_regimes.keys())}"
            )
        selected_regime = regime_name

    regime_levels = all_regimes[selected_regime]
    hash_bits, num_trees, q_v, pow_map = _extract_pcs_metadata(circuit)

    # Exclude aggregate rollups ("total") and, for SWIRLCircuit, deduplicate
    # sub-components already folded into `whir_fold_rbr` and `whir_shift_rbr`
    # so they are not double-counted in `k` or `rounds`.
    excluded_keys = {"total"}
    if isinstance(circuit, SWIRLCircuit):
        excluded_keys.update({
            "whir",
            "whir_proximity_gaps",
            "whir_sumcheck",
            "whir_query",
            "whir_gamma_batching",
        })

    round_list: list[RoundSoundnessInput] = []
    for key, bits in regime_levels.items():
        if key in excluded_keys:
            continue

        # SWIRL's `whir_shift_rbr` sums `whir_query` (which has query_phase_pow_bits
        # PoW) with `whir_gamma_batching` (which has 0b PoW). Compute its exact
        # no-PoW and Grover-adjusted-PoW values directly from those two sub-keys
        # so PoW is never over-subtracted from `whir_gamma_batching`.
        if (
            isinstance(circuit, SWIRLCircuit)
            and key == "whir_shift_rbr"
            and "whir_query" in regime_levels
            and "whir_gamma_batching" in regime_levels
        ):
            g_query = pow_map.get("whir_query", 0)
            q_bits = float(regime_levels["whir_query"])
            gamma_bits = float(regime_levels["whir_gamma_batching"])
            err_query_no_pow = _bits_to_exact_error_ub(q_bits) * (1 << g_query)
            err_gamma = _bits_to_exact_error_ub(gamma_bits)
            shift_no_pow = min(Fraction(1, 1), err_query_no_pow + err_gamma)
            shift_grov_bits = _combine_bits_additive(
                max(0.0, q_bits - 0.5 * g_query),
                gamma_bits,
            )
            round_list.append(
                RoundSoundnessInput(
                    name=key,
                    rbr_bits_with_pow=float(bits),
                    pow_bits=g_query,
                    rbr_error_no_pow=shift_no_pow,
                    rbr_bits_grover_pow=shift_grov_bits,
                )
            )
        else:
            round_list.append(
                RoundSoundnessInput(
                    name=key,
                    rbr_bits_with_pow=float(bits),
                    pow_bits=pow_map.get(key, 0),
                )
            )

    rounds = tuple(round_list)

    bcs_params = BCSParameters(
        rounds=rounds,
        hash_size_bits=hash_bits,
        num_merkle_trees=num_trees,
        verifier_hash_queries=q_v,
        num_challenge_groups=(
            num_challenge_groups if num_challenge_groups is not None else len(rounds)
        ),
        shared_hash_oracle=shared_hash_oracle,
        target_advantage=target_advantage,
    )
    return analyze_bcs_qrom(
        bcs_params,
        label=f"{circuit.get_name()} [{selected_regime}]",
    )


def analyze_qrom(
    target: BCSParameters | Circuit | object,
    *,
    label: str | None = None,
    regime_name: str | None = None,
    shared_hash_oracle: bool = True,
    target_advantage: Fraction = Fraction(1, 2),
    num_challenge_groups: int | None = None,
    use_combined_rbr_ub: bool = False,
) -> QROMDiagnosticReport:
    """
    Unified opt-in QROM / classical ROM BCS evaluator supporting:
    - `BCSParameters` (directly via `analyze_bcs_qrom`);
    - Any live `Circuit` (`DeepAliCircuit`, `JaggedCircuit`, `SWIRLCircuit`);
    - Any custom PCS object exposing a `to_bcs_parameters(...)` hook returning
      `BCSParameters`.
    """
    if isinstance(target, BCSParameters):
        return analyze_bcs_qrom(target, label=label or "BCS")

    if isinstance(target, Circuit):
        report = analyze_circuit_qrom(
            target,
            regime_name=regime_name,
            shared_hash_oracle=shared_hash_oracle,
            target_advantage=target_advantage,
            num_challenge_groups=num_challenge_groups,
        )
        if label is not None and label != report.label:
            return QROMDiagnosticReport(
                label=label,
                hash_size_bits=report.hash_size_bits,
                num_merkle_trees=report.num_merkle_trees,
                verifier_hash_queries=report.verifier_hash_queries,
                num_challenge_groups=report.num_challenge_groups,
                max_round_pow_bits=report.max_round_pow_bits,
                bottleneck_round=report.bottleneck_round,
                bottleneck_round_pow_bits=report.bottleneck_round_pow_bits,
                classical_iop_rbr_bits=report.classical_iop_rbr_bits,
                classical_iop_rbr_bits_no_pow=report.classical_iop_rbr_bits_no_pow,
                grover_adjusted_pow_rbr_bits=report.grover_adjusted_pow_rbr_bits,
                classical_rom_bcs_bits=report.classical_rom_bcs_bits,
                classical_rom_max_queries=report.classical_rom_max_queries,
                grover_attack_ceiling_bits=report.grover_attack_ceiling_bits,
                qrom_cdhz25_bits=report.qrom_cdhz25_bits,
                qrom_cdhz25_max_queries=report.qrom_cdhz25_max_queries,
                qrom_cdhz25_bits_no_pow=report.qrom_cdhz25_bits_no_pow,
                qrom_cdhz25_max_queries_no_pow=report.qrom_cdhz25_max_queries_no_pow,
                qrom_fs_error_at_tq=report.qrom_fs_error_at_tq,
                qrom_merkle_error_at_tq=report.qrom_merkle_error_at_tq,
                qrom_dominant_term=report.qrom_dominant_term,
            )
        return report

    to_bcs = getattr(target, "to_bcs_parameters", None)
    if callable(to_bcs):
        params = to_bcs(
            shared_hash_oracle=shared_hash_oracle,
            target_advantage=target_advantage,
            use_combined_rbr_ub=use_combined_rbr_ub,
            num_challenge_groups=num_challenge_groups,
        )
        default_label = getattr(target, "name", None) or getattr(target, "label", "PCS")
        return analyze_bcs_qrom(params, label=label or str(default_label))

    raise TypeError(
        "analyze_qrom expects a BCSParameters, Circuit, or PCS implementing "
        f"to_bcs_parameters(), got {type(target).__name__}"
    )


@dataclass(frozen=True)
class MerkleDigestFloor:
    """
    Exact CDHZ25 Theorem 11.3 Merkle digest floor for a target QROM query
    security level `target_qrom_bits` (so `t = 2^{target_qrom_bits}`).

    Under CDHZ25 Theorem 11.3, the Merkle extraction error scales cubically in
    `t` as `(5120 + 320 * c_oracle) * t^3 / 2^{lambda_H}` (plus lower-order
    terms). At `target_qrom_bits = 128` (`Q-128`) and `target_advantage = 1/2`:
    - `c_oracle = 7` (`k_c = 5`, shared oracle): `(5120 + 2240) = 7360`,
      requiring `lambda_H >= 398` bits (`B_min = 50` bytes = `400` bits).
    - `c_oracle = 3` (distinct per-tree oracles): `(5120 + 960) = 6080`,
      also requiring `lambda_H >= 398` bits (`B_min = 50` bytes = `400` bits).
    Thus `SHA-384` (48 bytes = 384 bits) fails the CDHZ25 Q-128 Merkle bound by
    factors of `7360.0` (shared) and `6080.0` (distinct), whereas 50-byte
    digests (`400` bits) clear `eps_Merkle(2^{128}) <= 1/2` cleanly.
    """

    target_qrom_bits: int
    queries: int
    num_merkle_trees: int
    verifier_hash_queries: int
    num_challenge_groups: int
    shared_hash_oracle: bool
    target_advantage: Fraction
    min_digest_bits: int
    min_digest_bytes: int
    error_at_min_bits: Fraction
    error_at_min_bits_minus_one: Fraction
    digest_errors: tuple[tuple[int, Fraction], ...]


def merkle_digest_floor(
    target_qrom_bits: int = 128,
    *,
    num_merkle_trees: int = 5,
    verifier_hash_queries: int = 0,
    num_challenge_groups: int = 10,
    shared_hash_oracle: bool = True,
    target_advantage: Fraction = Fraction(1, 2),
    probe_bits: tuple[int, ...] = _DEFAULT_DIGEST_PROBES,
) -> MerkleDigestFloor:
    """
    Compute the exact minimum Merkle digest width (`min_digest_bits` and
    byte-aligned `min_digest_bytes = ceil(min_digest_bits / 8)`) such that the
    CDHZ25 Theorem 11.3 Merkle extraction error satisfies:

        eps_Merkle(2^{target_qrom_bits}) <= target_advantage

    in exact integer and `fractions.Fraction` arithmetic, and evaluate exact
    `eps_Merkle(2^{target_qrom_bits})` across all widths in `probe_bits`.
    """
    if target_qrom_bits <= 0:
        raise ValueError(f"target_qrom_bits must be > 0, got {target_qrom_bits}")
    if not (Fraction(0, 1) < target_advantage <= Fraction(1, 1)):
        raise ValueError(
            f"target_advantage must be in (0, 1], got {target_advantage}"
        )

    queries = 1 << target_qrom_bits

    # Evaluate the exact integer numerator using lambda_H = 1, then scale by 2.
    # Because eps_Merkle(t, lambda_H) = merkle_num / 2^{lambda_H}, the condition
    # merkle_num / 2^{lambda_H} <= p / q holds iff 2^{lambda_H} >= ceil(merkle_num * q / p).
    err_at_1 = qrom_cdhz25_merkle_error(
        hash_size_bits=1,
        queries=queries,
        num_merkle_trees=num_merkle_trees,
        verifier_hash_queries=verifier_hash_queries,
        num_challenge_groups=num_challenge_groups,
        shared_hash_oracle=shared_hash_oracle,
    )
    merkle_num = (err_at_1 * 2).numerator
    assert (err_at_1 * 2).denominator == 1

    req_denom = (
        merkle_num * target_advantage.denominator + target_advantage.numerator - 1
    ) // target_advantage.numerator
    min_bits = (req_denom - 1).bit_length() if req_denom > 1 else 1
    min_bytes = (min_bits + 7) // 8

    err_at_min = qrom_cdhz25_merkle_error(
        hash_size_bits=min_bits,
        queries=queries,
        num_merkle_trees=num_merkle_trees,
        verifier_hash_queries=verifier_hash_queries,
        num_challenge_groups=num_challenge_groups,
        shared_hash_oracle=shared_hash_oracle,
    )
    err_at_prev = (
        qrom_cdhz25_merkle_error(
            hash_size_bits=min_bits - 1,
            queries=queries,
            num_merkle_trees=num_merkle_trees,
            verifier_hash_queries=verifier_hash_queries,
            num_challenge_groups=num_challenge_groups,
            shared_hash_oracle=shared_hash_oracle,
        )
        if min_bits > 1
        else Fraction(1, 1)
    )
    assert err_at_min <= target_advantage
    if min_bits > 1:
        assert err_at_prev > target_advantage

    probes = tuple(
        (
            bits,
            qrom_cdhz25_merkle_error(
                hash_size_bits=bits,
                queries=queries,
                num_merkle_trees=num_merkle_trees,
                verifier_hash_queries=verifier_hash_queries,
                num_challenge_groups=num_challenge_groups,
                shared_hash_oracle=shared_hash_oracle,
            ),
        )
        for bits in probe_bits
    )

    return MerkleDigestFloor(
        target_qrom_bits=target_qrom_bits,
        queries=queries,
        num_merkle_trees=num_merkle_trees,
        verifier_hash_queries=verifier_hash_queries,
        num_challenge_groups=num_challenge_groups,
        shared_hash_oracle=shared_hash_oracle,
        target_advantage=target_advantage,
        min_digest_bits=min_bits,
        min_digest_bytes=min_bytes,
        error_at_min_bits=err_at_min,
        error_at_min_bits_minus_one=err_at_prev,
        digest_errors=probes,
    )


def bht_collision_query_bits(cv_bits: int) -> float:
    """
    Brassard-Hoyer-Tapp (BHT) quantum collision query security in log2 queries
    for an internal chaining value or sponge capacity of `cv_bits` bits:

        Q_BHT(n) = 3 * (pi / 8)^{2/3} * 2^{n / 3}
        log2(Q_BHT(n)) = n / 3 + log2(3 * (pi / 8)^{2/3}) ~= n / 3 + 0.6860

    For `cv_bits = 256` (e.g. SHA-256 or BLAKE3 internal chaining value), this
    gives `86.02` quantum query bits (`2^{86.02} << 2^{128}`). For `cv_bits = 512`
    (e.g. BLAKE2b, SHAKE256 capacity, SHA-512), this gives `171.35` bits.
    """
    if cv_bits <= 0:
        raise ValueError(f"cv_bits must be > 0, got {cv_bits}")
    bht_const = 3.0 * ((math.pi / 8.0) ** (2.0 / 3.0))
    return (cv_bits / 3.0) + math.log2(bht_const)


def bht_passes_target_exact(cv_bits: int, target_qrom_bits: int = 128) -> bool:
    """
    Exact rational certification check for `Q_BHT(cv_bits) >= 2^{target_qrom_bits}`.

    Cubing both sides eliminates fractional exponents:
        Q_BHT(cv_bits)^3 = (27 * pi^2 / 64) * 2^{cv_bits}
    and compares against `2^{3 * target_qrom_bits}` using certified rational
    lower and upper bounds on `pi`.
    """
    if cv_bits <= 0:
        raise ValueError(f"cv_bits must be > 0, got {cv_bits}")
    if target_qrom_bits <= 0:
        raise ValueError(f"target_qrom_bits must be > 0, got {target_qrom_bits}")

    target_cubed = Fraction(1 << (3 * target_qrom_bits), 1)
    q_cubed_lb = _BHT_COEFF_CUBED_LB * (1 << cv_bits)
    q_cubed_ub = _BHT_COEFF_CUBED_UB * (1 << cv_bits)

    if q_cubed_lb >= target_cubed:
        return True
    if q_cubed_ub < target_cubed:
        return False
    # Practically unreachable for integer bit widths because (27*pi^2/64) is
    # irrational, far from any dyadic rational at 15 digits of precision.
    return bht_collision_query_bits(cv_bits) >= float(target_qrom_bits)


@dataclass(frozen=True)
class MerkleHashCandidate:
    """
    Specification of a concrete Merkle hash instantiation for QROM auditing.

    Attributes:
        name: Human-readable hash identifier (e.g. "BLAKE3-400", "BLAKE2b-400").
        digest_bits: Output digest width `outlen` in bits.
        cv_bits: Internal chaining value or sponge capacity width in bits.
            Crucial for XOFs: extending XOF output length (`digest_bits = 400`)
            does NOT widen an internal 256-bit chaining value (`cv_bits = 256`).
        block_bytes: Compression block size (or sponge absorption rate) in bytes.
        padding_overhead_bytes: Minimum mandatory padding/length footer bytes
            appended inside the compression/sponge block (0 for BLAKE2b/BLAKE3,
            1 for SHAKE256, 9 for SHA-256, 17 for SHA-384/SHA-512).
        notes: Short architectural note shown in reports.
    """

    name: str
    digest_bits: int
    cv_bits: int
    block_bytes: int
    padding_overhead_bytes: int = 0
    notes: str = ""

    def __post_init__(self) -> None:
        if self.digest_bits <= 0:
            raise ValueError(f"digest_bits must be > 0, got {self.digest_bits}")
        if self.cv_bits <= 0:
            raise ValueError(f"cv_bits must be > 0, got {self.cv_bits}")
        if self.block_bytes <= 0:
            raise ValueError(f"block_bytes must be > 0, got {self.block_bytes}")
        if self.padding_overhead_bytes < 0:
            raise ValueError(
                "padding_overhead_bytes must be >= 0, "
                f"got {self.padding_overhead_bytes}"
            )


@dataclass(frozen=True)
class MerkleHashAudit:
    """
    Combined CDHZ25 digest-floor and internal-CV BHT audit for one Merkle hash
    candidate at a target QROM security level.
    """

    candidate: MerkleHashCandidate
    target_qrom_bits: int
    min_digest_bits: int
    min_digest_bytes: int
    merkle_error_shared: Fraction
    merkle_error_distinct: Fraction
    digest_passes: bool
    bht_cv_query_bits: float
    cv_passes: bool
    parent_input_bytes: int
    parent_blocks: int
    passed: bool
    status: str


def audit_merkle_hash_candidate(
    candidate: MerkleHashCandidate,
    *,
    target_qrom_bits: int = 128,
    num_merkle_trees: int = 5,
    verifier_hash_queries: int = 0,
    num_challenge_groups: int = 10,
    shared_hash_oracle: bool = True,
    target_advantage: Fraction = Fraction(1, 2),
    domain_separator_bytes: int = 1,
) -> MerkleHashAudit:
    """
    Audit a concrete Merkle hash candidate against both:
    1. The exact CDHZ25 Theorem 11.3 output-digest floor (`eps_Merkle <= 1/2`),
       which requires `>= 398` bits (`B_min = 50` bytes = `400` bits) at Q-128;
    2. The internal chaining-value / sponge-capacity BHT collision guard
       (`Q_BHT(cv_bits) >= 2^{target_qrom_bits}`), which catches multi-block
       256-bit CV traps such as `BLAKE3-400` (`101 B` 2-to-1 parent takes 2
       blocks with a 256-bit internal CV -> `2^{86.02}` BHT break).
    """
    if domain_separator_bytes < 0:
        raise ValueError(
            f"domain_separator_bytes must be >= 0, got {domain_separator_bytes}"
        )

    floor_info = merkle_digest_floor(
        target_qrom_bits=target_qrom_bits,
        num_merkle_trees=num_merkle_trees,
        verifier_hash_queries=verifier_hash_queries,
        num_challenge_groups=num_challenge_groups,
        shared_hash_oracle=shared_hash_oracle,
        target_advantage=target_advantage,
        probe_bits=(),
    )
    queries = floor_info.queries

    err_shared = qrom_cdhz25_merkle_error(
        hash_size_bits=candidate.digest_bits,
        queries=queries,
        num_merkle_trees=num_merkle_trees,
        verifier_hash_queries=verifier_hash_queries,
        num_challenge_groups=num_challenge_groups,
        shared_hash_oracle=True,
    )
    err_distinct = qrom_cdhz25_merkle_error(
        hash_size_bits=candidate.digest_bits,
        queries=queries,
        num_merkle_trees=num_merkle_trees,
        verifier_hash_queries=verifier_hash_queries,
        num_challenge_groups=num_challenge_groups,
        shared_hash_oracle=False,
    )
    active_err = err_shared if shared_hash_oracle else err_distinct
    digest_passes = active_err <= target_advantage

    bht_bits = bht_collision_query_bits(candidate.cv_bits)
    cv_passes = bht_passes_target_exact(candidate.cv_bits, target_qrom_bits)

    digest_bytes = (candidate.digest_bits + 7) // 8
    parent_input_bytes = 2 * digest_bytes + domain_separator_bytes
    padded_bytes = parent_input_bytes + candidate.padding_overhead_bytes
    parent_blocks = (padded_bytes + candidate.block_bytes - 1) // candidate.block_bytes

    passed = digest_passes and cv_passes
    if passed:
        status = f"PASS ({candidate.cv_bits}b CV)"
    elif not digest_passes and not cv_passes:
        status = (
            f"FAIL ({candidate.digest_bits}b < {floor_info.min_digest_bits}b, "
            f"{candidate.cv_bits}b CV)"
        )
    elif not digest_passes:
        status = f"FAIL ({candidate.digest_bits}b < {floor_info.min_digest_bits}b)"
    else:
        status = f"FAIL ({candidate.cv_bits}b CV)"

    return MerkleHashAudit(
        candidate=candidate,
        target_qrom_bits=target_qrom_bits,
        min_digest_bits=floor_info.min_digest_bits,
        min_digest_bytes=floor_info.min_digest_bytes,
        merkle_error_shared=err_shared,
        merkle_error_distinct=err_distinct,
        digest_passes=digest_passes,
        bht_cv_query_bits=bht_bits,
        cv_passes=cv_passes,
        parent_input_bytes=parent_input_bytes,
        parent_blocks=parent_blocks,
        passed=passed,
        status=status,
    )


def default_q128_merkle_hash_candidates() -> tuple[MerkleHashCandidate, ...]:
    """
    Standard hash candidates illustrating the CDHZ25 Q-128 `B_min = 50 B`
    digest floor and the 256-bit internal-CV BHT trap (`BLAKE3-400`).
    """
    return (
        MerkleHashCandidate(
            name="SHA-256",
            digest_bits=256,
            cv_bits=256,
            block_bytes=64,
            padding_overhead_bytes=9,
            notes="Standard 32 B digest; far below 398b CDHZ25 floor",
        ),
        MerkleHashCandidate(
            name="SHA-384",
            digest_bits=384,
            cv_bits=512,
            block_bytes=128,
            padding_overhead_bytes=17,
            notes="48 B digest fails CDHZ25 Q-128 cubic bound (384b < 398b)",
        ),
        MerkleHashCandidate(
            name="49 B (392b)",
            digest_bits=392,
            cv_bits=512,
            block_bytes=128,
            padding_overhead_bytes=0,
            notes="1 byte short of 50 B floor (392b < 398b)",
        ),
        MerkleHashCandidate(
            name="BLAKE3-400",
            digest_bits=400,
            cv_bits=256,
            block_bytes=64,
            padding_overhead_bytes=0,
            notes="XOF trap: 101 B parent spans 2 blocks over 256b internal CV",
        ),
        MerkleHashCandidate(
            name="BLAKE2b-400",
            digest_bits=400,
            cv_bits=512,
            block_bytes=128,
            padding_overhead_bytes=0,
            notes="50 B digest, 512b state, 1-block 101 B parent",
        ),
        MerkleHashCandidate(
            name="SHAKE256-400",
            digest_bits=400,
            cv_bits=512,
            block_bytes=136,
            padding_overhead_bytes=1,
            notes="50 B digest, 512b Keccak capacity, 1-block 101 B parent",
        ),
        MerkleHashCandidate(
            name="SHA-512/400",
            digest_bits=400,
            cv_bits=512,
            block_bytes=128,
            padding_overhead_bytes=17,
            notes="50 B digest (distinct IV), 512b CV, 1-block 101 B parent",
        ),
        MerkleHashCandidate(
            name="SHA-512",
            digest_bits=512,
            cv_bits=512,
            block_bytes=128,
            padding_overhead_bytes=17,
            notes="64 B digest, 512b CV, 2-block 129 B parent",
        ),
    )
