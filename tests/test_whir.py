# tests/test_whir.py
import pytest

from soundcalc.common.fields import GOLDILOCKS_3
from soundcalc.pcs.whir import WHIR, WHIRConfig
from soundcalc.proxgaps.johnson_bound import JohnsonBoundRegime
from soundcalc.proxgaps.unique_decoding import UniqueDecodingRegime
from soundcalc.zkvms import dummy_whir


def _whir(folding_factors, log_inv_rates=None, log_degree=20, log_inv_rate=1):
    num_iterations = len(folding_factors)
    return WHIR(WHIRConfig(
        hash_size_bits=256,
        log_inv_rate=log_inv_rate,
        num_iterations=num_iterations,
        folding_factors=folding_factors,
        field=GOLDILOCKS_3,
        log_degree=log_degree,
        batch_size=1,
        power_batching=True,
        grinding_batching_phase=0,
        constraint_degree=3,
        grinding_bits_folding=[[0] * k for k in folding_factors],
        num_queries=[100] * num_iterations,
        grinding_bits_queries=[0] * num_iterations,
        num_ood_samples=[1] * (num_iterations - 1),
        grinding_bits_ood=[0] * (num_iterations - 1),
        log_inv_rates=log_inv_rates,
    ))


def test_domain_halves_by_default():
    # The paper's schedule: the rate falls by k_i - 1 bits after iteration i.
    default = _whir([4, 4, 4])
    assert default.log_degrees == [20, 16, 12, 8]
    assert default.log_inv_rates == [1, 4, 7, 10]

    # Giving that schedule explicitly changes no level and no size.
    explicit = _whir([4, 4, 4], [1, 4, 7, 10])
    for regime in (UniqueDecodingRegime(GOLDILOCKS_3), JohnsonBoundRegime(GOLDILOCKS_3)):
        assert explicit.get_pcs_security_levels(regime) == default.get_pcs_security_levels(regime)
    assert explicit.get_proof_size_bits() == default.get_proof_size_bits()
    assert explicit.get_expected_proof_size_bits() == default.get_expected_proof_size_bits()

    # Only an explicit schedule is reported.
    line = "- Log inverse rates (explicit schedule): [1, 4, 7, 10]"
    assert line in explicit.get_report_parameter_lines()
    assert not any("explicit schedule" in line for line in default.get_report_parameter_lines())


def test_explicit_rates_replace_the_recurrence():
    # A domain that shrinks by 2^3 after every iteration: the rate falls by k_i - 3 bits.
    paper = _whir([6, 4, 4])
    whir = _whir([6, 4, 4], [1, 4, 5, 5])
    assert whir.log_degrees == paper.log_degrees == [20, 14, 10, 6]
    assert whir.log_inv_rates == [1, 4, 5, 5]

    # The first function has the same code under both schedules, so its terms agree.
    regime = JohnsonBoundRegime(GOLDILOCKS_3)
    levels, paper_levels = whir.get_pcs_security_levels(regime), paper.get_pcs_security_levels(regime)
    for term in ("fold(i=0,s=1)", "fold(i=0,s=6)", "Shift(i=1)"):
        assert levels[term] == paper_levels[term]

    # At a higher rate, the queries of a later iteration buy fewer bits and open a smaller tree.
    assert levels["fin"] < paper_levels["fin"]
    assert whir.get_proof_size_bits() < paper.get_proof_size_bits()


def test_explicit_rates_are_validated():
    # One rate for each iteration and a final one.
    with pytest.raises(AssertionError):
        _whir([4, 4, 4], [1, 4, 7])
    # The schedule starts at the initial rate.
    with pytest.raises(AssertionError):
        _whir([4, 4, 4], [2, 4, 7, 10])
    # Every rate is below 1.
    with pytest.raises(AssertionError):
        _whir([4, 4, 4], [1, 0, 7, 10])
    # A later domain the field has no subgroup for: 2^(16 + 21) / 2^4.
    with pytest.raises(AssertionError):
        _whir([4, 4, 4], [1, 21, 22, 23])


def test_dummy_whir_keeps_the_papers_schedule():
    for circuit in dummy_whir.load().get_circuits():
        whir = circuit.pcs
        assert not whir.has_explicit_rates
        for i, k in enumerate(whir.folding_factors):
            assert whir.log_inv_rates[i + 1] == whir.log_inv_rates[i] + k - 1

