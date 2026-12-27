"""Unit tests for first-class SubHermitianAGWHIR(PCS)."""

from __future__ import annotations

from fractions import Fraction

import pytest

from soundcalc.pcs.pcs import PCS
from soundcalc.pcs.sub_hermitian_ag_whir import (
    GF2_16_EXT12,
    H256_GENUS,
    T28_GENUS,
    SubHermitianAGRound,
    SubHermitianAGWHIR,
    SubHermitianAGWHIRConfig,
    lxyz26_ag_mca_exact,
    preset_sub_hermitian_ag_whir_profiles,
    sub_hermitian_curve_genus,
)


def test_sub_hermitian_exact_intermediate_genera():
    """
    Verify exact Stichtenoth Prop. 3.7.10 and Riemann-Hurwitz intermediate
    genera on H256 (g_0 = 32,640) and T28 (g_0 = 1,017,600), plus RH upper bound.
    """
    # H256: g(cum_fib) = 128 * (2^{8 - cum_fib} - 1) for cum_fib < 8, else 0.
    assert sub_hermitian_curve_genus("H256", 0) == H256_GENUS == 32640
    assert sub_hermitian_curve_genus("H256", 4) == 1920
    assert sub_hermitian_curve_genus("H256", 5) == 896
    assert sub_hermitian_curve_genus("H256", 6) == 384
    assert sub_hermitian_curve_genus("H256", 7) == 128
    assert sub_hermitian_curve_genus("H256", 8) == 0

    # T28 exact intermediate genera (collapses onto H256 quotients at cum_fib >= 4).
    assert sub_hermitian_curve_genus("T28", 0) == T28_GENUS == 1017600
    assert sub_hermitian_curve_genus("T28", 4) == 32640
    assert sub_hermitian_curve_genus("T28", 5) == 16256
    assert sub_hermitian_curve_genus("T28", 6) == 8064
    assert sub_hermitian_curve_genus("T28", 8) == 1920
    assert sub_hermitian_curve_genus("T28", 9) == 896
    assert sub_hermitian_curve_genus("T28", 10) == 384
    assert sub_hermitian_curve_genus("T28", 12) == 0

    # Conservative RH upper bound is strictly >= exact genus for intermediate T28 folds.
    for cf in range(1, 12):
        assert sub_hermitian_curve_genus("T28", cf, genus_mode="rh_upper_bound") >= (
            sub_hermitian_curve_genus("T28", cf, genus_mode="exact")
        )


def test_lxyz26_ag_mca_enforces_genus_hypotheses_and_subcode_transfer():
    """
    Verify verbatim [LXYZ26] Theorem 4.1 AG MCA checks:
    - rejects m_deg < 2 * g - 1 (Lemma 4.4);
    - Subcode-MCA adds exact +ell * L_J relative to full Riemann-Roch code.
    """
    # Rejects m_deg < 2*g - 1 when g > 0.
    assert lxyz26_ag_mca_exact(1 << 24, 2 * H256_GENUS - 2, H256_GENUS, 500, 1000) is None

    # Exact Subcode-MCA transfer difference == ell * L_J.
    m_deg = (1 << 20) + 2 * H256_GENUS - 1
    res_sub = lxyz26_ag_mca_exact(1 << 24, m_deg, H256_GENUS, 700, 1000, ell=1, is_subcode=True)
    res_full = lxyz26_ag_mca_exact(1 << 24, m_deg, H256_GENUS, 700, 1000, ell=1, is_subcode=False)
    assert res_sub is not None and res_full is not None
    assert res_sub[1] == res_full[1]
    assert res_sub[0] - res_full[0] == res_sub[1]


def test_sub_hermitian_ag_whir_reproduces_exact_repaired_frontier():
    """
    Verify all 6 exact +2g rectangular-subcode AG-WHIR champions across
    H256 (K = 2^20) and T28 (K = 2^24) at R_0 in {1/16, 1/32, 1/64}:
      - K = 2^20 (16b PoW): 73.45 / 67.64 / 63.64 KiB (0b PoW @ 1/64: 71.42 KiB)
      - K = 2^24 (16b PoW): 105.32 / 96.54 / 90.57 KiB (0b PoW @ 1/64: 103.04 KiB)
    plus exact genus sequences and Hasse-Weil OOD soundness (>= 149.5b at s_ood=1).
    """
    profiles = preset_sub_hermitian_ag_whir_profiles()

    expected = {
        "h256_k20_r16_16b": (73.45, (32640, 384, 0), 155.0),
        "h256_k20_r32_16b": (67.64, (32640, 896, 0), 153.0),
        "h256_k20_r64_16b": (63.64, (32640, 1920, 0), 153.5),
        "h256_k20_r64_0b": (71.42, (32640, 1920, 0), 153.5),
        "t28_k24_r16_16b": (105.32, (1017600, 8064, 384, 0), 151.0),
        "t28_k24_r32_16b": (96.54, (1017600, 16256, 896, 0), 150.5),
        "t28_k24_r64_16b": (90.57, (1017600, 32640, 1920, 0), 149.4),
        "t28_k24_r64_0b": (103.04, (1017600, 32640, 1920, 0), 149.4),
    }

    for key, (exp_wc_kib, exp_genera, min_ood_b) in expected.items():
        pcs = profiles[key]
        assert isinstance(pcs, PCS)
        audit = pcs.audit_exact()
        assert audit.passed is True
        assert audit.overall_bits >= 128.0
        assert audit.genus_sequence == exp_genera
        assert audit.worst_case_kib == pytest.approx(exp_wc_kib, abs=0.01)
        assert audit.expected_kib < audit.worst_case_kib
        assert audit.min_ood_bits >= min_ood_b
        # Verify mandatory +2g pole order on every positive-genus round.
        for ra in audit.rounds:
            if ra.genus > 0:
                assert ra.m_pole_order == ra.k_mca + 2 * ra.genus - 1
            else:
                assert ra.m_pole_order == ra.k_mca

    # Verify conservative RH upper-bound diagnostic at K = 2^24, R_0 = 1/64 -> 92.10 KiB.
    t28_rh = SubHermitianAGWHIR.optimize(
        name="t28_k24_r64_rh",
        log_degree=24,
        log_inv_rate=6,
        k0=6,
        rdiv0=8,
        k1=4,
        rdiv1=8,
        pow_bits=16,
        s_ood=1,
        genus_mode="rh_upper_bound",
    )
    assert t28_rh is not None
    assert t28_rh.audit_exact().passed is True
    assert t28_rh.audit_exact().worst_case_kib == pytest.approx(92.10, abs=0.01)


def test_sub_hermitian_ag_whir_pcs_contract_and_incoming_sumcheck_batching():
    """
    Verify PCS ABC methods, assumption disclosure, and exact incoming sumcheck
    batching `L_next * (s_ood + t_i) / |F_ext|` on every non-final round.
    """
    ag = preset_sub_hermitian_ag_whir_profiles()["h256_k20_r64_16b"]

    assert ag.get_dimension() == 1 << 20
    assert ag.get_trace_length() == 1 << 20
    assert ag.get_rate() == pytest.approx(1.0 / 64.0)
    assert 0 < ag.get_expected_proof_size_bits() < ag.get_proof_size_bits()

    levels = ag.get_pcs_security_levels()
    assert min(levels.values()) >= 128
    assert "OOD(i=0)" in levels
    assert "fin" in levels

    param_lines = ag.get_report_parameter_lines()
    assert any("[LXYZ26]" in line for line in param_lines)
    assert any("accidental-cancellation" in line for line in param_lines)
    assert "H256" in ag.get_parameter_summary()

    audit = ag.audit_exact()
    for idx in range(len(audit.rounds) - 1):
        ra = audit.rounds[idx]
        l_next = audit.rounds[idx + 1].list_size
        rnd = ag.rounds[idx]
        expected_comb = Fraction(
            l_next * (rnd.num_ood_samples + ra.num_queries),
            ag.field_order << rnd.pow_bits_commit,
        )
        assert ra.comb_error == expected_comb
    assert audit.rounds[-1].comb_error == Fraction(0, 1)


def test_sub_hermitian_ag_whir_rejects_defective_1g_subcode_and_non_p1_landing():
    with pytest.raises(ValueError, match="\\+2g rectangular"):
        SubHermitianAGWHIRConfig(
            name="bad_1g",
            curve="H256",
            log_degree=20,
            rounds=(SubHermitianAGRound(4, 6, Fraction(7, 10), 50),),
            field=GF2_16_EXT12,
            use_2g_rectangular_subcode=False,
        )

    # Folding only 6 fiber steps on H256 (needs 8 to reach P^1) must fail fast.
    with pytest.raises(ValueError, match="P\\^1"):
        SubHermitianAGWHIR(
            SubHermitianAGWHIRConfig(
                name="incomplete_fold",
                curve="H256",
                log_degree=20,
                rounds=(SubHermitianAGRound(4, 6, Fraction(65, 100), 60),),
                field=GF2_16_EXT12,
            )
        )
