"""Unit tests for opt-in QROM / ROM BCS diagnostics (CDHZ25 Theorem 11.3)."""

from __future__ import annotations

import math
from fractions import Fraction

import pytest

from soundcalc.qrom.cdhz25 import (
    BCSParameters,
    MerkleHashCandidate,
    RoundSoundnessInput,
    analyze_bcs_qrom,
    analyze_circuit_qrom,
    audit_merkle_hash_candidate,
    bht_collision_query_bits,
    bht_passes_target_exact,
    classical_rom_bcs_error,
    default_q128_merkle_hash_candidates,
    exact_query_security_bits,
    merkle_digest_floor,
    qrom_cdhz25_error,
    qrom_cdhz25_error_components,
    qrom_cdhz25_merkle_error,
)
from soundcalc.zkvms import (
    airbender,
    dummy_stir,
    dummy_whir,
    openvm2,
    pico,
    sp1,
    venus,
    zisk,
    zkdtvm_v080,
)


def test_cdhz25_calibrates_against_leanvm_two_oracle_qrom_benchmark():
    """
    Calibrate against the published leanVM two-oracle QROM benchmark
    (Naraghi, Dec 2026, applying CDHZ25 ePrint 2025/2166 Theorem 11.3):
      eps* = 2^{-125}, k = 546, k_c = 6, q_V = 13708, lambda_H = 256.
    Expected: log2(T_Q) ~= 57.84, Grover ceiling ~= 62.15, FS-dominated.
    """
    params = BCSParameters(
        rounds=(RoundSoundnessInput(name="iop_bottleneck", rbr_bits_with_pow=125),),
        hash_size_bits=256,
        num_merkle_trees=6,
        verifier_hash_queries=13708,
        num_challenge_groups=546,
        shared_hash_oracle=True,
    )
    report = analyze_bcs_qrom(params, label="leanVM-benchmark")

    assert 57.83 <= report.qrom_cdhz25_bits <= 57.85
    assert 62.14 <= report.grover_attack_ceiling_bits <= 62.16
    assert report.qrom_dominant_term == "fiat_shamir_rbr"

    # Exact integer boundary check on T_Q.
    t_q = report.qrom_cdhz25_max_queries
    assert qrom_cdhz25_error(params, t_q) <= Fraction(1, 2)
    assert qrom_cdhz25_error(params, t_q + 1) > Fraction(1, 2)


def test_cdhz25_shared_vs_distinct_merkle_oracle_scaling():
    """
    Sharing one Merkle hash oracle across k_c trees multiplies the online
    extraction term by (k_c + 2) / 3 relative to distinct per-tree oracles.
    """
    rounds = (RoundSoundnessInput(name="r0", rbr_bits_with_pow=128),)
    shared = BCSParameters(
        rounds=rounds,
        hash_size_bits=256,
        num_merkle_trees=7,
        verifier_hash_queries=0,
        num_challenge_groups=1,
        shared_hash_oracle=True,
    )
    distinct = BCSParameters(
        rounds=rounds,
        hash_size_bits=256,
        num_merkle_trees=7,
        verifier_hash_queries=0,
        num_challenge_groups=1,
        shared_hash_oracle=False,
    )

    t = 1 << 50
    fs_s, merkle_s = qrom_cdhz25_error_components(shared, t)
    fs_d, merkle_d = qrom_cdhz25_error_components(distinct, t)

    assert fs_s == fs_d
    assert merkle_s > merkle_d

    # Subtract the common 1280 * t * (2t + 1)^2 / 2^256 collision term and
    # verify the remaining extraction term scales by exactly (k_c + 2) / 3 = 9 / 3 = 3.
    collision = Fraction(1280 * t * (2 * t + 1) ** 2, 1 << 256)
    assert (merkle_s - collision) == Fraction(7 + 2, 3) * (merkle_d - collision)


def test_cdhz25_merkle_bottleneck_crossover_on_short_hash():
    """
    When the IOP RBR security far exceeds the hash digest's cubic QROM bound,
    the Merkle/hash extraction term becomes the bottleneck.
    """
    params = BCSParameters(
        rounds=(RoundSoundnessInput(name="strong_iop", rbr_bits_with_pow=180),),
        hash_size_bits=128,
        num_merkle_trees=4,
        verifier_hash_queries=500,
        num_challenge_groups=10,
    )
    report = analyze_bcs_qrom(params, label="short-hash")

    assert report.qrom_dominant_term == "merkle_hash"
    assert report.qrom_merkle_error_at_tq > report.qrom_fs_error_at_tq
    assert report.qrom_cdhz25_bits < 128.0 / 3.0


def test_classical_rom_and_qrom_exact_boundaries_and_monotonicity():
    params = BCSParameters(
        rounds=(
            RoundSoundnessInput(name="fold", rbr_bits_with_pow=135, pow_bits=0),
            RoundSoundnessInput(name="query", rbr_bits_with_pow=128, pow_bits=20),
        ),
        hash_size_bits=256,
        num_merkle_trees=5,
        verifier_hash_queries=2000,
    )

    t_c, rom_bits = exact_query_security_bits(
        lambda t: classical_rom_bcs_error(params, t),
        Fraction(1, 2),
    )
    assert classical_rom_bcs_error(params, t_c) <= Fraction(1, 2)
    assert classical_rom_bcs_error(params, t_c + 1) > Fraction(1, 2)
    assert rom_bits == pytest.approx(math.log2(t_c), rel=1e-12)
    # Classical ROM BCS on 128b RBR with 256b hash is limited by birthday bound
    # ~126.7b (3 * T^2 / 2^256 <= 1/2 => T <= 2^{126.7}) and (T+1)*2^{-128} <= 1/2.
    assert 126.0 <= rom_bits <= 127.0

    t_q, qrom_bits = exact_query_security_bits(
        lambda t: qrom_cdhz25_error(params, t),
        Fraction(1, 2),
    )
    assert qrom_cdhz25_error(params, t_q) <= Fraction(1, 2)
    assert qrom_cdhz25_error(params, t_q + 1) > Fraction(1, 2)
    assert qrom_bits < rom_bits


def test_pow_grinding_adds_g_classically_and_half_g_in_qrom_without_double_halving():
    """
    A round with 108 raw IOP bits and g = 20 PoW bits:
    - Classical IOP RBR: 108 -> 128 (+20 bits)
    - Un-ground IOP RBR: 108 -> 108 (+0 bits)
    - Grover-adjusted PoW RBR (g -> g/2): 108 -> 118 (+10 bits)
    - CDHZ25 QROM bits: increases by exactly +10.0 bits (= g / 2), NOT g / 4.
    """
    p_no_pow = BCSParameters(
        rounds=(RoundSoundnessInput(name="query", rbr_bits_with_pow=108, pow_bits=0),),
        hash_size_bits=256,
        num_merkle_trees=4,
        verifier_hash_queries=1000,
    )
    p_with_pow = BCSParameters(
        rounds=(RoundSoundnessInput(name="query", rbr_bits_with_pow=128, pow_bits=20),),
        hash_size_bits=256,
        num_merkle_trees=4,
        verifier_hash_queries=1000,
    )

    rep0 = analyze_bcs_qrom(p_no_pow)
    rep20 = analyze_bcs_qrom(p_with_pow)

    assert rep20.classical_iop_rbr_bits - rep0.classical_iop_rbr_bits == pytest.approx(20.0)
    assert rep20.classical_iop_rbr_bits_no_pow == pytest.approx(108.0)
    assert rep20.grover_adjusted_pow_rbr_bits - rep0.grover_adjusted_pow_rbr_bits == pytest.approx(10.0)
    assert rep20.qrom_cdhz25_bits - rep0.qrom_cdhz25_bits == pytest.approx(10.0, abs=1e-4)
    assert rep20.qrom_cdhz25_bits_no_pow == pytest.approx(rep0.qrom_cdhz25_bits, abs=1e-9)


@pytest.mark.parametrize(
    "loader",
    [airbender, openvm2, pico, sp1, venus, zisk, zkdtvm_v080],
)
def test_analyze_circuit_qrom_on_live_zkvms_is_non_mutating(loader):
    zkvm = loader.load()
    circuit = zkvm.get_circuits()[0]
    levels_before = circuit.get_security_levels()

    report = analyze_circuit_qrom(circuit)

    # Zero mutation to default soundcalc security calculation.
    assert circuit.get_security_levels() == levels_before

    # Fundamental hierarchy: CDHZ25 QROM < Grover ceiling < Classical IOP RBR.
    assert 0.0 < report.qrom_cdhz25_bits < report.grover_attack_ceiling_bits
    assert report.grover_attack_ceiling_bits < report.classical_iop_rbr_bits
    assert report.classical_iop_rbr_bits_no_pow <= report.grover_adjusted_pow_rbr_bits
    assert report.grover_adjusted_pow_rbr_bits <= report.classical_iop_rbr_bits


def test_qrom_input_validation():
    with pytest.raises(ValueError, match="pow_bits"):
        RoundSoundnessInput(name="bad", rbr_bits_with_pow=100, pow_bits=-1)

    with pytest.raises(ValueError, match="at least one round"):
        BCSParameters(rounds=())

    with pytest.raises(ValueError, match="hash_size_bits"):
        BCSParameters(
            rounds=(RoundSoundnessInput(name="r", rbr_bits_with_pow=100),),
            hash_size_bits=0,
        )

    with pytest.raises(ValueError, match="target_advantage"):
        BCSParameters(
            rounds=(RoundSoundnessInput(name="r", rbr_bits_with_pow=100),),
            target_advantage=Fraction(0, 1),
        )


def test_cdhz25_tie_breaking_prefers_higher_pow_bottleneck_round():
    """
    When two rounds tie at the minimum integer bit level (e.g. ZisK Main tying
    0b `batching` with 24b `query phase`, or ZisK Final_Compressed tying 0b
    `batching` with 27b `shift(i=1)`), tie-breaking must report the higher-PoW
    bottleneck round.
    """
    zisk_circuits = {c.get_name(): c for c in zisk.load().get_circuits()}
    rep_main = analyze_circuit_qrom(zisk_circuits["Main"])
    assert rep_main.bottleneck_round == "query phase"
    assert rep_main.bottleneck_round_pow_bits == 24
    assert rep_main.classical_iop_rbr_bits_no_pow == pytest.approx(104.0)

    rep_fc = analyze_circuit_qrom(zisk_circuits["Final_Compressed"])
    assert rep_fc.bottleneck_round == "shift(i=1)"
    assert rep_fc.bottleneck_round_pow_bits == 27
    assert rep_fc.classical_iop_rbr_bits_no_pow == pytest.approx(101.0)

    openvm2_hook = {c.get_name(): c for c in openvm2.load().get_circuits()}["hook"]
    rep_hook = analyze_circuit_qrom(openvm2_hook)
    assert rep_hook.bottleneck_round == "whir_shift_rbr"
    assert rep_hook.bottleneck_round_pow_bits == 20

    pico_compress = {c.get_name(): c for c in pico.load().get_circuits()}["compress"]
    rep_compress = analyze_circuit_qrom(pico_compress)
    assert rep_compress.bottleneck_round == "whir_shift_rbr"
    assert rep_compress.bottleneck_round_pow_bits == 20


def test_cdhz25_swirl_deduplication_and_mixed_pow_shift_round():
    """
    Verify SWIRLCircuit round accounting:
    1. SWIRLCircuit deduplicates sub-components folded into `whir_fold_rbr`
       and `whir_shift_rbr` (10 non-overlapping groups on OpenVM2/Pico, 9 on
       zkDTVM root_shrink with w_stack=1).
    2. Mixed-PoW `whir_shift_rbr` never over-subtracts PoW from the 0b-PoW
       `whir_gamma_batching` sub-term when gamma dominates query.
    """
    openvm2_app = openvm2.load().get_circuits()[0]
    rep_app = analyze_circuit_qrom(openvm2_app)
    assert rep_app.num_challenge_groups == 10
    assert rep_app.num_merkle_trees == 5
    assert rep_app.verifier_hash_queries == 12863

    pico_riscv = pico.load().get_circuits()[0]
    rep_pico = analyze_circuit_qrom(pico_riscv)
    assert rep_pico.num_challenge_groups == 10
    assert rep_pico.num_merkle_trees == 6
    assert rep_pico.verifier_hash_queries == 21754

    zkdtvm_root = {
        c.get_name(): c for c in zkdtvm_v080.load().get_circuits()
    }["root_shrink"]
    rep_root = analyze_circuit_qrom(zkdtvm_root)
    assert rep_root.num_challenge_groups == 9
    assert rep_root.hash_size_bits == 256
    assert rep_root.classical_iop_rbr_bits == pytest.approx(128.0)

    # Synthetic mixed-PoW round: whir_query = 150b (20b PoW => 130b raw) +
    # whir_gamma_batching = 135b (0b PoW => 135b raw).
    # Naive subtraction from combined 134b would yield 114b (-16b error);
    # exact mixed-PoW error is 2^{-130} + 2^{-135} => 129.96b!
    err_no_pow = Fraction(1, 1 << 130) + Fraction(1, 1 << 135)
    mixed_round = RoundSoundnessInput(
        name="whir_shift_rbr",
        rbr_bits_with_pow=134.0,
        pow_bits=20,
        rbr_error_no_pow=err_no_pow,
        rbr_bits_grover_pow=134.955,
    )
    rep_mixed = analyze_bcs_qrom(BCSParameters(rounds=(mixed_round,)))
    assert rep_mixed.classical_iop_rbr_bits_no_pow == pytest.approx(129.955, abs=0.01)
    assert rep_mixed.grover_adjusted_pow_rbr_bits == pytest.approx(134.955, abs=0.01)


def test_cdhz25_covers_stir_whir_and_zero_tree_oracle_clamp_and_k_override():
    """
    Verify STIR/WHIR extraction, shared-oracle clamp, and `k` override:
    - Exercises standalone STIR (DummySTIR) and WHIR (DummyWHIR) PCS extraction.
    - Verifies `c_oracle = max(3, k_c + 2)` never drops below 3 at k_c = 0.
    - Verifies explicit `num_challenge_groups` override on `analyze_circuit_qrom`.
    """
    rep_stir = analyze_circuit_qrom(dummy_stir.load().get_circuits()[0])
    assert rep_stir.bottleneck_round == "shift(i=3)"
    assert rep_stir.classical_iop_rbr_bits == pytest.approx(129.0)
    assert 59.8 <= rep_stir.qrom_cdhz25_bits <= 59.9

    rep_whir = analyze_circuit_qrom(dummy_whir.load().get_circuits()[0])
    assert rep_whir.bottleneck_round == "fin"
    assert rep_whir.classical_iop_rbr_bits == pytest.approx(128.0)
    assert 59.3 <= rep_whir.qrom_cdhz25_bits <= 59.4

    # Explicit num_challenge_groups override.
    rep_override = analyze_circuit_qrom(
        dummy_stir.load().get_circuits()[0],
        num_challenge_groups=500,
    )
    assert rep_override.num_challenge_groups == 500

    # At k_c = 0, shared_hash_oracle=True must clamp c_oracle to 3 (matching
    # distinct-oracle factor 3 rather than dropping to 2).
    rounds = (RoundSoundnessInput(name="r0", rbr_bits_with_pow=128),)
    p_shared = BCSParameters(
        rounds=rounds,
        hash_size_bits=256,
        num_merkle_trees=0,
        verifier_hash_queries=0,
        shared_hash_oracle=True,
    )
    p_distinct = BCSParameters(
        rounds=rounds,
        hash_size_bits=256,
        num_merkle_trees=0,
        verifier_hash_queries=0,
        shared_hash_oracle=False,
    )
    assert qrom_cdhz25_error_components(p_shared, 1 << 40) == (
        qrom_cdhz25_error_components(p_distinct, 1 << 40)
    )


def test_cdhz25_merkle_digest_floor_q128_50_bytes_exact():
    """
    Verify exact CDHZ25 Theorem 11.3 Merkle digest floor at Q-128 (t = 2^{128},
    eps_Merkle(t) <= 1/2, k_c = 5 trees):
    - Exact minimum bit width is 398 bits (B_min = 50 bytes = 400 bits) under
      both shared (c_oracle = 7) and distinct (c_oracle = 3) Merkle oracles.
    - 397b fails (> 1/2), 398b passes (<= 1/2), 400b passes (<= 1/2).
    - SHA-384 (384b) fails with eps_Merkle ~= 7360.0 (shared) / 6080.0 (distinct).
    - SHA-512 (512b) passes with eps_Merkle ~= 2.16e-35 (shared) / 1.79e-35 (distinct).
    """
    floor_shared = merkle_digest_floor(
        128,
        num_merkle_trees=5,
        shared_hash_oracle=True,
    )
    floor_distinct = merkle_digest_floor(
        128,
        num_merkle_trees=5,
        shared_hash_oracle=False,
    )

    assert floor_shared.min_digest_bits == 398
    assert floor_shared.min_digest_bytes == 50
    assert floor_distinct.min_digest_bits == 398
    assert floor_distinct.min_digest_bytes == 50

    probes_s = dict(floor_shared.digest_errors)
    probes_d = dict(floor_distinct.digest_errors)

    # Exact pass/fail boundary at 397b vs. 398b vs. 400b.
    assert probes_s[397] > Fraction(1, 2)
    assert probes_d[397] > Fraction(1, 2)
    assert probes_s[398] <= Fraction(1, 2)
    assert probes_d[398] <= Fraction(1, 2)
    assert probes_s[400] <= Fraction(1, 2)
    assert probes_d[400] <= Fraction(1, 2)

    # Exact SHA-384 failure magnitudes: 7360.0 (shared k_c=5) / 6080.0 (distinct).
    assert float(probes_s[384]) == pytest.approx(7360.0, rel=1e-12)
    assert float(probes_d[384]) == pytest.approx(6080.0, rel=1e-12)
    # 49 B (392b) is still 28.75 / 23.75 >> 0.5.
    assert float(probes_s[392]) == pytest.approx(28.75, rel=1e-12)
    assert float(probes_d[392]) == pytest.approx(23.75, rel=1e-12)
    # SHA-512 (512b): 2.16e-35 (shared) / 1.79e-35 (distinct).
    assert float(probes_s[512]) == pytest.approx(2.16290915e-35, rel=1e-6)
    assert float(probes_d[512]) == pytest.approx(1.78675104e-35, rel=1e-6)

    # Consistency with direct qrom_cdhz25_merkle_error call.
    assert probes_s[400] == qrom_cdhz25_merkle_error(
        400,
        1 << 128,
        num_merkle_trees=5,
        shared_hash_oracle=True,
    )


def test_internal_cv_bht_guard_rejects_blake3_400_and_sha384_accepts_512b_cv():
    """
    Verify internal chaining-value (CV) BHT collision guard at Q-128:
    - BHT(256b) = 86.02bQ < 128 -> rejects BLAKE3-400 (outlen=400b, cv=256b,
      2-block 101 B parent) even though outlen >= 398b.
    - Rejects SHA-384 (outlen=384b < 398b) despite 512b internal CV.
    - Accepts BLAKE2b-400, SHAKE256-400, and SHA-512/400 (outlen=400b,
      cv=512b -> 171.35bQ >= 128, 1-block 101 B parent) and SHA-512.
    """
    assert bht_collision_query_bits(256) == pytest.approx(86.019285, abs=1e-4)
    assert bht_collision_query_bits(512) == pytest.approx(171.352619, abs=1e-4)
    assert bht_passes_target_exact(256, 128) is False
    assert bht_passes_target_exact(381, 128) is False
    assert bht_passes_target_exact(382, 128) is True
    assert bht_passes_target_exact(512, 128) is True

    audits = {
        c.name: audit_merkle_hash_candidate(c, target_qrom_bits=128, num_merkle_trees=5)
        for c in default_q128_merkle_hash_candidates()
    }

    # SHA-256 fails both digest floor and internal CV.
    assert audits["SHA-256"].passed is False
    assert audits["SHA-256"].digest_passes is False
    assert audits["SHA-256"].cv_passes is False

    # SHA-384 fails digest floor (7360.0 / 6080.0), passes 512b CV.
    sha384 = audits["SHA-384"]
    assert sha384.passed is False
    assert sha384.digest_passes is False
    assert sha384.cv_passes is True
    assert float(sha384.merkle_error_shared) == pytest.approx(7360.0, rel=1e-12)
    assert float(sha384.merkle_error_distinct) == pytest.approx(6080.0, rel=1e-12)

    # 49 B (392b) fails digest floor despite 512b CV.
    assert audits["49 B (392b)"].passed is False
    assert audits["49 B (392b)"].digest_passes is False

    # BLAKE3-400 passes output digest floor (400b >= 398b) but FAILS 256b internal CV.
    blake3 = audits["BLAKE3-400"]
    assert blake3.digest_passes is True
    assert blake3.cv_passes is False
    assert blake3.passed is False
    assert blake3.parent_input_bytes == 101
    assert blake3.parent_blocks == 2
    assert blake3.bht_cv_query_bits == pytest.approx(86.02, abs=0.01)
    assert "256b CV" in blake3.status

    # BLAKE2b-400, SHAKE256-400, and SHA-512/400 all PASS with 1-block 101 B parents.
    for name in ("BLAKE2b-400", "SHAKE256-400", "SHA-512/400"):
        res = audits[name]
        assert res.passed is True
        assert res.digest_passes is True
        assert res.cv_passes is True
        assert res.parent_input_bytes == 101
        assert res.parent_blocks == 1
        assert res.bht_cv_query_bits == pytest.approx(171.35, abs=0.01)

    # SHA-512 passes cleanly with 2.16e-35 / 1.79e-35 Merkle error.
    sha512 = audits["SHA-512"]
    assert sha512.passed is True
    assert float(sha512.merkle_error_shared) == pytest.approx(2.16290915e-35, rel=1e-6)
    assert float(sha512.merkle_error_distinct) == pytest.approx(1.78675104e-35, rel=1e-6)

    # Validation guards on MerkleHashCandidate and merkle_digest_floor.
    with pytest.raises(ValueError, match="digest_bits"):
        MerkleHashCandidate(name="bad", digest_bits=0, cv_bits=256, block_bytes=64)
    with pytest.raises(ValueError, match="target_qrom_bits"):
        merkle_digest_floor(0)
