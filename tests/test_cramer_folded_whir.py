"""Unit tests for first-class CramerFoldedWHIR(PCS)."""

from __future__ import annotations

from fractions import Fraction

import pytest

from soundcalc.common.fields import GOLDILOCKS_3, KOALABEAR_5
from soundcalc.common.utils import KIB
from soundcalc.pcs.cramer_folded_whir import (
    B32_6,
    BF64_2,
    CramerFoldedRound,
    CramerFoldedWHIR,
    CramerFoldedWHIRConfig,
    preset_cramer_whir_profiles,
)
from soundcalc.pcs.pcs import PCS
from soundcalc.proxgaps.cramer_folded import BF64_3, KOALABEAR_6, CramerFoldedRegime


def test_cramer_folded_whir_implements_pcs_contract():
    """Verify full PCS base-class compatibility and metadata reporting."""
    profiles = preset_cramer_whir_profiles()
    pcs = profiles["kb_e6_cramer_k20"]

    assert isinstance(pcs, PCS)
    assert pcs.get_dimension() == 1 << 20
    assert pcs.get_trace_length() == 1 << 20
    assert pcs.get_rate() == pytest.approx(0.125)

    wc_bits = pcs.get_proof_size_bits()
    exp_bits = pcs.get_expected_proof_size_bits()
    assert 0 < exp_bits <= wc_bits

    levels = pcs.get_pcs_security_levels()
    assert min(levels.values()) >= 128
    assert "fold(i=0)" in levels
    assert "fin" in levels

    # Also works when passed an explicit CramerFoldedRegime.
    regime = CramerFoldedRegime(KOALABEAR_6, folding_param=16, delta=Fraction(70, 100))
    levels_with_regime = pcs.get_pcs_security_levels(regime)
    assert levels_with_regime == levels

    summary = pcs.get_parameter_summary()
    assert "kb_e6_cramer_k20" in summary
    param_lines = pcs.get_report_parameter_lines()
    assert any("accidental-cancellation" in line for line in param_lines)


def test_cramer_folded_whir_reproduces_exact_engine_profiles_and_sizes():
    """
    Verify exact rational soundness and exact folded Merkle multi-proof sizes
    (worst-case and expected KiB) across the flagship zero-PoW engine profiles.
    """
    profiles = preset_cramer_whir_profiles()

    # KB-E6 4 MiB, 0b PoW: 169.75 KiB WC, 162.51 KiB expected (live disk 162.94 KiB), 128.04b.
    kb6 = profiles["kb_e6_cramer_k20"].audit_exact()
    assert kb6.passed is True
    assert kb6.max_pow_bits == 0
    assert kb6.overall_bits == pytest.approx(128.04, abs=0.01)
    assert kb6.worst_case_kib == pytest.approx(169.75, abs=0.01)
    assert kb6.expected_kib == pytest.approx(162.51, abs=0.01)
    assert kb6.total_queries == 282
    assert kb6.rounds[0].h_min == 76
    assert kb6.rounds[0].list_size == 6

    # BF64^3 8 MiB, 0b PoW: 200.19 KiB WC, 193.38 KiB expected (live disk 194.00 KiB), 130.16b.
    bf64 = profiles["bf64_e3_cramer_k20"].audit_exact()
    assert bf64.passed is True
    assert bf64.max_pow_bits == 0
    assert bf64.overall_bits == pytest.approx(130.16, abs=0.01)
    assert bf64.worst_case_kib == pytest.approx(200.19, abs=0.01)
    assert bf64.expected_kib == pytest.approx(193.38, abs=0.01)
    assert bf64.total_queries == 264
    assert bf64.rounds[0].cancellation_bad > 0

    # KB-E6 256 KiB and BF64^3 512 KiB, 0b PoW.
    kb6_16 = profiles["kb_e6_cramer_k16"].audit_exact()
    assert kb6_16.passed is True
    assert kb6_16.worst_case_kib == pytest.approx(95.89, abs=0.01)
    assert kb6_16.overall_bits == pytest.approx(130.08, abs=0.01)

    bf64_16 = profiles["bf64_e3_cramer_k16"].audit_exact()
    assert bf64_16.passed is True
    assert bf64_16.worst_case_kib == pytest.approx(114.28, abs=0.01)
    assert bf64_16.overall_bits == pytest.approx(131.55, abs=0.01)

    # KB-E5 4 MiB hybrid and full folded, 0b PoW (155-bit field!).
    kb5_hyb = profiles["kb_e5_cramer_hyb_k20"].audit_exact()
    assert kb5_hyb.passed is True
    assert kb5_hyb.worst_case_kib == pytest.approx(309.08, abs=0.01)
    assert kb5_hyb.rounds[0].h_min == 0

    kb5_full = profiles["kb_e5_cramer_k20"].audit_exact()
    assert kb5_full.passed is True
    assert kb5_full.worst_case_kib == pytest.approx(442.53, abs=0.01)
    assert kb5_full.rounds[0].h_min == 0

    # KB-E6 64 MiB (interleaved round 0 only), 0b PoW.
    kb6_24 = profiles["kb_e6_cramer_k24"].audit_exact()
    assert kb6_24.passed is True
    assert kb6_24.worst_case_kib == pytest.approx(332.29, abs=0.01)
    assert kb6_24.rounds[0].interleaved is True
    assert kb6_24.rounds[1].interleaved is False


def test_cramer_folded_whir_reproduces_exact_rate_quartering_frontier():
    """
    Verify exact rate-quartering frontier sizes (105.33 / 109.86 / 128.16 KiB
    plus 75.84 / 96.86 KiB at K = 2^20) synthesized from first principles.
    """
    profiles = preset_cramer_whir_profiles()

    stir_k20_0b = profiles["kb_e6_icf_stir_k20_0b"].audit_exact()
    assert stir_k20_0b.passed is True
    assert stir_k20_0b.worst_case_kib == pytest.approx(109.86, abs=0.01)
    assert stir_k20_0b.expected_kib < stir_k20_0b.worst_case_kib

    stir_k20_16b = profiles["kb_e6_icf_stir_k20_16b"].audit_exact()
    assert stir_k20_16b.passed is True
    assert stir_k20_16b.worst_case_kib == pytest.approx(96.86, abs=0.01)

    rs_k24_16b = profiles["b32_e6_rs_whir_k24_16b"].audit_exact()
    assert rs_k24_16b.passed is True
    assert rs_k24_16b.worst_case_kib == pytest.approx(105.33, abs=0.01)

    stir_k24_16b = profiles["b32_e6_icf_stir_k24_16b"].audit_exact()
    assert stir_k24_16b.passed is True
    assert stir_k24_16b.worst_case_kib == pytest.approx(128.16, abs=0.01)

    # Also verify K = 2^20 IRS-WHIR 75.84 KiB (16b) / 85.59 KiB (0b) via optimizer.
    irs_16b = CramerFoldedWHIR.optimize_frontier(
        name="kb_e6_irs_k20_16b",
        field=KOALABEAR_6,
        mode="irs_whir",
        log_degree=20,
        log_inv_rate=5,
        round_specs=[(1, 6, 4)] + [(1, 4, 4)] * 8,
        pow_bits=16,
        max_2adic_base=1 << 24,
        max_2adic_ext=1 << 25,
    )
    assert irs_16b is not None
    assert irs_16b.audit_exact().passed is True
    assert irs_16b.audit_exact().worst_case_kib == pytest.approx(75.84, abs=0.01)

    # BF64^2 128b target must be rejected as infeasible (cannot achieve 128b on 128b field).
    infeasible_bf2 = CramerFoldedWHIR.optimize_frontier(
        name="bf64_e2_128b_infeasible",
        field=BF64_2,
        mode="icf_whir",
        log_degree=20,
        log_inv_rate=3,
        round_specs=[(32, 2, 2)] + [(8, 2, 2)] * 12,
        pow_bits=16,
        target_bits=128,
    )
    assert infeasible_bf2 is None


def test_cramer_folded_whir_interleaved_cancellation_slot_batching_and_leaf_packing():
    """
    Verify exact accounting of:
    1. Binary-tree interleaved folding accidental-cancellation bound
       +(2^k - 2) * L * floor(delta * n_leaf) on interleaved rounds with k >= 2 (d > 2);
    2. Folded-bundle slot-batching L_next * q * (s - 1) / |F| on non-final
       s >= 2 rounds vs. 0 on s = 1 or final rounds;
    3. Exact s-factor leaf packing `q * d * s * elem_bytes` in Merkle multi-proofs.
    """
    profiles = preset_cramer_whir_profiles()
    bf64 = profiles["bf64_e3_cramer_k20"]
    audit_on = bf64.audit_exact()

    regime_off = CramerFoldedRegime(
        BF64_3,
        folding_param=16,
        delta=Fraction(70, 100),
        include_interleaved_cancellation_term=False,
    )
    audit_off = bf64.audit_exact(regime_off)

    r0_on = audit_on.rounds[0]
    r0_off = audit_off.rounds[0]
    assert r0_off.cancellation_bad == 0
    expected_cancel = ((1 << r0_on.folding_factor) - 2) * r0_on.list_size * (
        (r0_on.delta * r0_on.n_leaf).numerator // (r0_on.delta * r0_on.n_leaf).denominator
    )
    assert r0_on.cancellation_bad == expected_cancel
    assert r0_on.fold_bad - r0_off.fold_bad == expected_cancel

    # Slot-batching on round 0 (s = 16, non-final) is exact L_next * q * (s - 1) / |F|.
    l_next = audit_on.rounds[1].list_size
    expected_slot = Fraction(l_next * r0_on.num_queries * (16 - 1), 1 << 192)
    assert r0_on.slot_batch_error == expected_slot
    # Round 1 has s = 1 => slot_batch_error == 0; final round => slot_batch_error == 0.
    assert audit_on.rounds[1].slot_batch_error == Fraction(0, 1)
    assert audit_on.rounds[-1].slot_batch_error == Fraction(0, 1)

    # Exact s-factor leaf packing on round 0: q=76, d=8, s=16, base_elem=64b.
    assert r0_on.leaf_bits == 76 * 8 * 16 * 64

    # Batching (batch_size > 1) scales Round-0 leaf size and adds a "batching" round.
    cfg_b = CramerFoldedWHIRConfig(
        name="batched_test",
        field=KOALABEAR_6,
        log_degree=16,
        rounds=profiles["kb_e6_cramer_k16"].rounds,
        batch_size=4,
        power_batching=True,
        rs_mca_model="bciks20",
        ood_mode="per_row",
        include_final_ood=True,
        header_bytes=48,
        per_round_framing_bytes=4,
        shift_batch_extra=2,
    )
    batched_pcs = CramerFoldedWHIR(cfg_b)
    assert "batching" in batched_pcs.get_pcs_security_levels()
    assert batched_pcs.audit_exact().rounds[0].leaf_bits == (
        4 * profiles["kb_e6_cramer_k16"].audit_exact().rounds[0].leaf_bits
    )
    assert batched_pcs.get_proof_size_bits() // KIB > profiles["kb_e6_cramer_k16"].get_proof_size_bits() // KIB


def test_cramer_folded_whir_high_security_zero_pow_and_incoming_sumcheck_batching():
    """
    Verify:
    1. High-security zero-PoW schedules (140b+ and 151b+ exact classical IOP);
    2. Frontier WHIR shift-batching includes the +1 incoming sumcheck claim
       (degree `s_ood + t_i`, i.e., `L_next * (s_ood + t_i) / |F|`).
    """
    profiles = preset_cramer_whir_profiles()

    # High-security zero-PoW schedules.
    q64 = profiles["bf64_e3_cfr_k20_qrom64"].audit_exact()
    assert q64.passed is True
    assert q64.max_pow_bits == 0
    assert q64.overall_bits >= 140.2
    assert q64.worst_case_kib == pytest.approx(318.97, abs=0.01)

    q70 = profiles["gl_e3_cfr_k20_qrom70"].audit_exact()
    assert q70.passed is True
    assert q70.max_pow_bits == 0
    assert q70.overall_bits >= 151.9
    assert q70.worst_case_kib == pytest.approx(341.12, abs=0.01)

    # Exact incoming sumcheck shift batching: L_next * (s_ood + t_i) / |F|.
    rs_whir = profiles["b32_e6_rs_whir_k24_16b"]
    rs_audit = rs_whir.audit_exact()
    for idx in range(len(rs_audit.rounds) - 1):
        ra = rs_audit.rounds[idx]
        l_next = rs_audit.rounds[idx + 1].list_size
        expected_shift = Fraction(
            l_next * (ra.ood_count + ra.num_queries),
            rs_whir.field_order << ra.pow_bits_commit,
        )
        assert ra.shift_batch_error == expected_shift


def test_cramer_folded_whir_validation_guards():
    with pytest.raises(ValueError, match="at least one round"):
        CramerFoldedWHIRConfig(name="empty", field=KOALABEAR_6, log_degree=16, rounds=())

    with pytest.raises(ValueError, match="delta must be in"):
        CramerFoldedRound(log_inv_rate=3, folding_factor=3, folding_param=16, delta=Fraction(1, 1), num_queries=50)

    with pytest.raises(ValueError, match="protocol_mode"):
        CramerFoldedWHIRConfig(
            name="bad_mode",
            field=KOALABEAR_6,
            log_degree=16,
            rounds=(
                CramerFoldedRound(3, 3, 16, Fraction(7, 10), 76),
            ),
            protocol_mode="fri",
        )
