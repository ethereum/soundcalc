"""
Opt-in Quantum Random Oracle Model (QROM) non-interactive soundness diagnostics.

Addresses the non-interactive compilation TODO in soundcalc's README by providing
exact rational bounds for classical ROM BCS compilation (BCS16 / GMW25),
post-quantum QROM straight-line BCS compilation (CDHZ25, ePrint 2025/2166,
Theorem 11.3), and Q-128 Merkle digest-width and internal chaining-value
auditing (`B_min = 50 B`, 256-bit CV BHT guard).
"""

from soundcalc.qrom.cdhz25 import (
    BCSParameters,
    MerkleDigestFloor,
    MerkleHashAudit,
    MerkleHashCandidate,
    QROMDiagnosticReport,
    RoundSoundnessInput,
    analyze_bcs_qrom,
    analyze_circuit_qrom,
    analyze_qrom,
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

__all__ = [
    "BCSParameters",
    "MerkleDigestFloor",
    "MerkleHashAudit",
    "MerkleHashCandidate",
    "QROMDiagnosticReport",
    "RoundSoundnessInput",
    "analyze_bcs_qrom",
    "analyze_circuit_qrom",
    "analyze_qrom",
    "audit_merkle_hash_candidate",
    "bht_collision_query_bits",
    "bht_passes_target_exact",
    "classical_rom_bcs_error",
    "default_q128_merkle_hash_candidates",
    "exact_query_security_bits",
    "merkle_digest_floor",
    "qrom_cdhz25_error",
    "qrom_cdhz25_error_components",
    "qrom_cdhz25_merkle_error",
]
