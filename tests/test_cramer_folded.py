"""Unit tests for opt-in CramerFoldedRegime (exact rational capacity-curve MCA)."""

from __future__ import annotations

import math
from fractions import Fraction

import pytest

from soundcalc.common.fields import GOLDILOCKS_3, KOALABEAR_5
from soundcalc.pcs.fri import FRI, FRIConfig
from soundcalc.pcs.whir import WHIR, WHIRConfig
from soundcalc.proxgaps.cramer_folded import (
    BF64_3,
    KOALABEAR_6,
    CramerFoldedRegime,
    cramer_folded_mca_exact,
)
from soundcalc.proxgaps.johnson_bound import JohnsonBoundRegime
from soundcalc.proxgaps.unique_decoding import UniqueDecodingRegime


def test_cramer_folded_h0_sharpening_exact():
    """
    Verify minimal H = H_min = 0 sharpening on KoalaBear^5 K = 2^22, R = 1/4,
    s = 64, delta = 0.600 (strictly beyond the plain-RS Johnson bound 0.500).
    """
    # Step 1 of 3-step folding: N = 2^24, d_coset = 4, s = 64 => n_leaf = 2^16, k = 2^21.
    bound = cramer_folded_mca_exact(
        n_leaf=1 << 16,
        d_coset=4,
        s=64,
        k=1 << 21,
        delta=Fraction(600, 1000),
        ell=1,
    )
    assert bound is not None
    assert bound.H == 0
    assert bound.list_size == bound.m
    assert 1 <= bound.m < 64
    assert bound.bad_challenges > 0

    # Verify single-step MCA error over KoalaBear^5 exceeds 130 bits.
    q_kb5 = KOALABEAR_5.p ** 5
    err = bound.error_fraction(q_kb5)
    bits = math.log2(err.denominator) - math.log2(err.numerator)
    assert bits > 130.0


@pytest.mark.parametrize(
    "field,s,delta_frac,min_mca_bits",
    [
        (KOALABEAR_5, 32, Fraction(69, 100), 131.0),
        (KOALABEAR_6, 16, Fraction(70, 100), 152.0),
        (GOLDILOCKS_3, 16, Fraction(70, 100), 158.0),
        (BF64_3, 16, Fraction(70, 100), 158.0),
    ],
)
def test_cramer_folded_exceeds_johnson_and_udr_across_four_fields(
    field,
    s,
    delta_frac,
    min_mca_bits,
):
    """
    Across KoalaBear^5, KoalaBear^6, Goldilocks^3, and BF64^3 at rho = 1/8 and
    k = 2^20, CramerFoldedRegime certifies proximity radii strictly beyond both
    UDR (0.4375) and the plain-RS Johnson ceiling (1 - sqrt(1/8) ~= 0.6464).
    """
    rate = 0.125
    dim = 1 << 20

    udr = UniqueDecodingRegime(field)
    jbr = JohnsonBoundRegime(field)
    cfr = CramerFoldedRegime(field, folding_param=s, delta=delta_frac)

    delta_udr = udr.get_proximity_parameter(rate, dim)
    delta_jbr = jbr.get_proximity_parameter(rate, dim)
    delta_cfr = cfr.get_proximity_parameter(rate, dim)

    assert delta_cfr > 1.0 - math.sqrt(rate) > delta_jbr > delta_udr

    err_exact = cfr.get_error_linear_exact(rate, dim)
    mca_bits = math.log2(err_exact.denominator) - math.log2(err_exact.numerator)
    assert mca_bits >= min_mca_bits
    assert cfr.get_error_powers_exact(rate, dim, 2) == err_exact


def test_cramer_folded_interleaved_cancellation_bound():
    """
    Verify the binary-tree interleaved folding accidental-cancellation bound for
    multilinear / interleaved folding:
      eps_ml(B) = (B - 1) * eps_1 + max(0, B - 2) * L * floor(delta * n_leaf) / |F|.
    """
    rate = 0.125
    dim = 1 << 17
    s = 16
    delta = Fraction(70, 100)

    cfr_with = CramerFoldedRegime(
        KOALABEAR_6,
        folding_param=s,
        delta=delta,
        include_interleaved_cancellation_term=True,
    )
    cfr_without = CramerFoldedRegime(
        KOALABEAR_6,
        folding_param=s,
        delta=delta,
        include_interleaved_cancellation_term=False,
    )

    assert cfr_with.get_error_multilinear_exact(rate, dim, 1) == Fraction(0, 1)
    assert cfr_with.get_error_multilinear_exact(
        rate, dim, 2
    ) == cfr_without.get_error_multilinear_exact(rate, dim, 2)

    bound = cfr_with.get_bound_exact(rate, dim, ell=1)
    expected_disagree = (bound.delta * bound.n_leaf).numerator // (
        bound.delta * bound.n_leaf
    ).denominator

    for batch_size in (4, 8, 16):
        diff = cfr_with.get_error_multilinear_exact(
            rate, dim, batch_size
        ) - cfr_without.get_error_multilinear_exact(rate, dim, batch_size)
        expected_diff = Fraction(
            (batch_size - 2) * bound.list_size * expected_disagree,
            cfr_with.field_order,
        )
        assert diff == expected_diff


@pytest.mark.parametrize("field", [KOALABEAR_6, GOLDILOCKS_3, BF64_3])
def test_cramer_folded_plugs_directly_into_whir_zero_pow(field):
    """
    CramerFoldedRegime implements ProximityGapsRegime and plugs directly into
    soundcalc's existing WHIR class at zero PoW grinding.
    """
    regime = CramerFoldedRegime(field, folding_param=16, delta=Fraction(70, 100))
    # Zero-PoW 2-iteration WHIR: delta = 0.70 => 74 queries gives (0.30)^74 < 2^{-128}.
    whir = WHIR(
        WHIRConfig(
            hash_size_bits=256,
            log_inv_rate=3,
            num_iterations=2,
            folding_factors=[3, 3],
            field=field,
            log_degree=20,
            batch_size=1,
            power_batching=True,
            grinding_batching_phase=0,
            constraint_degree=3,
            grinding_bits_folding=[[0, 0, 0], [0, 0, 0]],
            num_queries=[74, 74],
            grinding_bits_queries=[0, 0],
            num_ood_samples=[2],
            grinding_bits_ood=[0],
        )
    )

    levels = whir.get_pcs_security_levels(regime)
    assert min(levels.values()) >= 128
    assert levels["fin"] >= 128
    assert levels["Shift(i=1)"] >= 128
    assert levels["OOD(i=1)"] >= 128


def test_cramer_folded_auto_delta_and_validation():
    regime = CramerFoldedRegime(KOALABEAR_6, folding_param=16)
    delta = regime.get_proximity_parameter_exact(0.125, 1 << 20)
    assert delta > Fraction(1, 2)
    assert regime.identifier() == "CFR(s=16)"

    with pytest.raises(ValueError, match="folding_param"):
        CramerFoldedRegime(KOALABEAR_6, folding_param=1)

    with pytest.raises(ValueError, match="divisible"):
        # n = 16 / 0.5 = 32, not divisible by s=64
        CramerFoldedRegime(KOALABEAR_6, folding_param=64).get_proximity_parameter(0.5, 16)

    assert (
        cramer_folded_mca_exact(
            n_leaf=1024,
            d_coset=1,
            s=8,
            k=2048,
            delta=Fraction(95, 100),  # Above 1 - R = 0.75
        )
        is None
    )


def test_cramer_folded_accepts_float_integer_dimension_and_plugs_into_fri():
    """
    `FRI._get_commit_phase_error` computes `dimension = trace_length / acc_folding_factor`
    using float division. CramerFoldedRegime must accept integer-valued floats
    without raising TypeError and reject non-integer or boolean dimensions cleanly.
    """
    regime = CramerFoldedRegime(KOALABEAR_6, folding_param=16, delta=Fraction(70, 100))

    assert regime.get_error_powers_exact(0.125, 65536.0, 2) == (
        regime.get_error_powers_exact(0.125, 65536, 2)
    )

    # Full FRI integration: trace_length = 2^18, rho = 1/8 => D = 2^21;
    # fold [4, 4, 4, 4] => early stop 8192 (all round domains divisible by s=16).
    fri = FRI(
        FRIConfig(
            hash_size_bits=256,
            rho=0.125,
            trace_length=1 << 18,
            field=KOALABEAR_6,
            batch_size=4,
            power_batching=True,
            multilinear_batching=False,
            num_queries=74,
            FRI_folding_factors=[4, 4, 4, 4],
            FRI_early_stop_degree=8192,
            grinding_query_phase=0,
        )
    )
    levels = fri.get_pcs_security_levels(regime)
    assert levels["query phase"] >= 128
    assert levels["batching"] >= 128
    assert all(levels[f"commit round {i}"] >= 128 for i in range(1, 5))

    with pytest.raises(ValueError, match="integer"):
        regime.get_proximity_parameter_exact(0.125, 65536.5)

    with pytest.raises(ValueError, match="integer"):
        regime.get_proximity_parameter_exact(0.125, True)
