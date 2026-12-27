"""
Opt-in Markdown QROM BCS diagnostic report generator for `python3 -m soundcalc --qrom`.

Produces a self-contained Markdown report containing:
1. Every loadable zkVM's Classical IOP RBR bits, PoW grinding `g`, Classical ROM
   BCS bits (BCS16 / GMW25), provable CDHZ25 QROM bits (`eps <= 1/2`), Grover
   ceiling, and final proof size (expected / worst-case KiB), plus an explicit
   note for any incomplete TOML configs skipped during loading.
2. The exact CDHZ25 Theorem 11.3 `Q-128` Merkle digest floor (`398` bits exact,
   `B_min = 50 B = 400b`) and internal chaining-value (`cv_bits`) BHT guard
   table comparing `SHA-256`, `SHA-384`, `49 B`, `BLAKE3-400`, `BLAKE2b-400`,
   `SHAKE256-400`, `SHA-512/400`, and `SHA-512`.
"""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

from soundcalc.common.utils import KIB
from soundcalc.main import _LOADERS
from soundcalc.qrom.cdhz25 import (
    _extract_pcs_metadata,
    analyze_circuit_qrom,
    audit_merkle_hash_candidate,
    default_q128_merkle_hash_candidates,
    merkle_digest_floor,
)
from soundcalc.report_md import _best_security_across_circuits
from soundcalc.zkvms.zkvm import zkVM

_TEST_FIXTURE_ZKVMS = {"DummyWHIR", "DummySTIR"}


def _load_zkvms_quiet() -> tuple[list[zkVM], list[tuple[str, str]]]:
    """Load all zkVMs without printing unstructured stdout notices."""
    zkvms: list[zkVM] = []
    skipped: list[tuple[str, str]] = []
    for name, loader in _LOADERS:
        try:
            zkvms.append(loader())
        except KeyError as exc:
            skipped.append((name, str(exc.args[0])))
    return zkvms, skipped


def _format_proof_size(circuit) -> str:
    if circuit.proof_size_todo:
        return "TODO"
    exp_kib = int(circuit.get_expected_proof_size_bits() // KIB)
    wc_kib = int(circuit.get_proof_size_bits() // KIB)
    return f"{exp_kib} / {wc_kib} KiB"


def _zkvm_max_pow_bits(zkvm: zkVM) -> int:
    max_pow = 0
    for circuit in zkvm.get_circuits():
        _, _, _, pow_map = _extract_pcs_metadata(circuit)
        if pow_map:
            max_pow = max(max_pow, max(pow_map.values()))
    return max_pow


def _format_merkle_error(err: Fraction) -> str:
    """Format an exact rational Merkle error cleanly across 80 orders of magnitude."""
    val = float(err)
    if val >= 1e5 or (0.0 < val < 1e-3):
        return f"{val:.2e}"
    if val >= 100.0:
        return f"{val:.1f}"
    if val >= 1.0:
        return f"{val:.2f}"
    return f"{val:.4f}"


def _build_merkle_digest_guard_block(
    *,
    target_qrom_bits: int = 128,
    num_merkle_trees: int = 5,
) -> list[str]:
    """
    Build Section 2: the exact CDHZ25 Q-128 Merkle digest floor (`B_min = 50 B`)
    and internal chaining-value (`cv_bits`) BHT collision guard table.
    """
    floor_shared = merkle_digest_floor(
        target_qrom_bits=target_qrom_bits,
        num_merkle_trees=num_merkle_trees,
        shared_hash_oracle=True,
    )
    floor_distinct = merkle_digest_floor(
        target_qrom_bits=target_qrom_bits,
        num_merkle_trees=num_merkle_trees,
        shared_hash_oracle=False,
    )
    probe_shared = dict(floor_shared.digest_errors)
    probe_distinct = dict(floor_distinct.digest_errors)

    lines: list[str] = [
        "",
        f"## 2. Q-{target_qrom_bits} Merkle Digest Floor (`B_min = {floor_shared.min_digest_bytes} B`) and Internal-CV Guard",
        "",
        (
            f"Under CDHZ25 Theorem 11.3 at `t = 2^{target_qrom_bits}` (`eps_Merkle(t) <= 1/2`, "
            f"`k_c = {num_merkle_trees}` trees): exact minimum digest width is "
            f"**`{floor_shared.min_digest_bits}` bits** (`B_min = {floor_shared.min_digest_bytes} B = "
            f"{8 * floor_shared.min_digest_bytes}` bits) under both shared (`c_oracle = {num_merkle_trees + 2}`) "
            f"and distinct (`c_oracle = 3`) Merkle oracles. "
            f"Exact boundary check: `397b` fails "
            f"(`{_format_merkle_error(probe_shared[397])}` / `{_format_merkle_error(probe_distinct[397])}` > 0.5), "
            f"`398b` passes "
            f"(`{_format_merkle_error(probe_shared[398])}` / `{_format_merkle_error(probe_distinct[398])}` <= 0.5), "
            f"`400b` passes "
            f"(`{_format_merkle_error(probe_shared[400])}` / `{_format_merkle_error(probe_distinct[400])}` <= 0.5)."
        ),
        "",
        (
            "**Internal chaining-value (CV) guard:** Extending XOF output length to 400 bits "
            "does not widen a 256-bit internal chaining value. On a 2-to-1 Merkle parent "
            "(`2 * 50 + 1 = 101 B`), BHT finds an internal CV collision in "
            "`Q_BHT(cv_bits) = 3 * (pi / 8)^{2/3} * 2^{cv_bits / 3}` quantum queries "
            "(`2^{86.02}` for `256b` CV vs. `2^{171.35}` for `512b` CV)."
        ),
        "",
        (
            "| Hash Candidate | Digest | Internal CV | 2-to-1 Parent (`1 B` DS) "
            "| `eps_Merkle(2^128)` (Shared / Distinct) | BHT CV Bound | Q-128 Verdict |"
        ),
        "| :--- | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]

    for cand in default_q128_merkle_hash_candidates():
        audit = audit_merkle_hash_candidate(
            cand,
            target_qrom_bits=target_qrom_bits,
            num_merkle_trees=num_merkle_trees,
            shared_hash_oracle=True,
        )
        digest_bytes = (cand.digest_bits + 7) // 8
        block_label = "block" if audit.parent_blocks == 1 else "blocks"
        parent_cell = f"{audit.parent_input_bytes} B ({audit.parent_blocks} {block_label})"
        err_cell = (
            f"{_format_merkle_error(audit.merkle_error_shared)} / "
            f"{_format_merkle_error(audit.merkle_error_distinct)}"
        )
        lines.append(
            f"| {cand.name} | {cand.digest_bits}b ({digest_bytes} B) | {cand.cv_bits}b "
            f"| {parent_cell} | {err_cell} | {audit.bht_cv_query_bits:.2f}bQ | {audit.status} |"
        )

    return lines


def build_qrom_markdown_report(
    zkvms: list[zkVM],
    skipped: list[tuple[str, str]] | None = None,
    *,
    include_merkle_audit: bool = True,
    shared_hash_oracle: bool = True,
) -> str:
    """
    Build the opt-in QROM BCS Markdown report for a list of loaded zkVMs and
    the optional Q-128 Merkle digest floor and internal-CV guard block.
    """
    lines: list[str] = [
        "# soundcalc Opt-In QROM BCS Diagnostic Report",
        "",
        "Model summary (`eps <= 1/2`, exact `fractions.Fraction` arithmetic):",
        "- **Classical IOP RBR:** minimum per-round classical RBR security across the weakest circuit (exact `soundcalc` convention).",
        "- **Classical ROM BCS:** `eps_ROM(T) = (T + 1) * eps_rbr + 3 * (T + q_V + 1)^2 / 2^{lambda_H}` (BCS16 / GMW25 ePrint 2025/1993).",
        "- **CDHZ25 QROM:** straight-line QROM BCS bound `eps_QROM(t) = eps_FS(t) + eps_Merkle(t)` (CDHZ25 ePrint 2025/2166, Theorem 11.3) with "
        + (
            "shared Merkle hash oracle factor `c_oracle = max(3, k_c + 2)`."
            if shared_hash_oracle
            else "distinct per-tree Merkle oracles (`c_oracle = 3`)."
        ),
        "- **Grover Ceiling:** `min(b_rbr / 2 + log2(pi / 4), lambda_H / 3)` (single-round Grover / BHT collision upper bound).",
        "- **PoW Grinding `g`:** shown as `bottleneck / max` bits across circuits; `CDHZ25` naturally credits `g / 2` quantum query bits without double-halving.",
        "",
        "## 1. Loadable zkVMs (Full Proof Systems: AIR / Lookup / Recursion + PCS)",
        "",
        "| zkVM | Version | Field | Regime | Weakest Circuit | Classical IOP | PoW `g` (b/m) | Classical ROM BCS | Grover Ceiling | CDHZ25 QROM | CDHZ25 (0b PoW) | Final Proof Size (Exp / WC) |",
        "| :--- | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]

    # Sort production zkVMs first alphabetically, then synthetic test fixtures.
    ordered_zkvms = sorted(
        zkvms,
        key=lambda vm: (vm.get_name() in _TEST_FIXTURE_ZKVMS, vm.get_name().lower()),
    )

    for vm in ordered_zkvms:
        circuits = vm.get_circuits()
        if not circuits:
            continue
        sec = _best_security_across_circuits(circuits)
        weak_circuit = sec["circuit"]
        regime = sec["regime"]
        if regime == "mixed":
            rep = analyze_circuit_qrom(
                weak_circuit,
                shared_hash_oracle=shared_hash_oracle,
            )
        else:
            rep = analyze_circuit_qrom(
                weak_circuit,
                regime_name=regime,
                shared_hash_oracle=shared_hash_oracle,
            )

        max_pow = max(rep.max_round_pow_bits, _zkvm_max_pow_bits(vm))
        name_cell = (
            f"{vm.get_name()} (test fixture)"
            if vm.get_name() in _TEST_FIXTURE_ZKVMS
            else vm.get_name()
        )
        version_cell = f"v{vm.version}" if vm.version else "-"
        field_cell = circuits[0].field.to_string()
        pow_cell = f"{rep.bottleneck_round_pow_bits}b / {max_pow}b"
        size_cell = _format_proof_size(circuits[-1])

        lines.append(
            f"| {name_cell} | {version_cell} | {field_cell} | {regime} | {weak_circuit.get_name()} "
            f"| {rep.classical_iop_rbr_bits:.1f}b | {pow_cell} "
            f"| {rep.classical_rom_bcs_bits:.2f}b | {rep.grover_attack_ceiling_bits:.2f}b "
            f"| {rep.qrom_cdhz25_bits:.2f}b | {rep.qrom_cdhz25_bits_no_pow:.2f}b | {size_cell} |"
        )

    if skipped:
        skipped_str = ", ".join(f"{name} (missing `{key}`)" for name, key in skipped)
        lines.extend(
            [
                "",
                f"*Skipped incomplete TOML configs:* {skipped_str}.",
            ]
        )

    if include_merkle_audit:
        lines.extend(_build_merkle_digest_guard_block())

    lines.append("")
    return "\n".join(lines)


def run_qrom_cli(
    *,
    print_only: list[str] | None = None,
    out_path: str | None = None,
    include_merkle_audit: bool = True,
) -> str:
    """
    Execute the opt-in `python3 -m soundcalc --qrom` CLI workflow.

    Prints the Markdown report to stdout and, when `out_path` is provided,
    writes the exact same Markdown text to `out_path`. Never touches `reports/`.
    """
    all_zkvms, skipped = _load_zkvms_quiet()
    if print_only:
        filter_names = {name.lower() for name in print_only}
        zkvms = [vm for vm in all_zkvms if vm.get_name().lower() in filter_names]
        skipped_filtered = [item for item in skipped if item[0].lower() in filter_names]
    else:
        zkvms = all_zkvms
        skipped_filtered = skipped

    report_md = build_qrom_markdown_report(
        zkvms=zkvms,
        skipped=skipped_filtered,
        include_merkle_audit=include_merkle_audit,
    )
    if out_path is not None:
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(report_md, encoding="utf-8")
    print(report_md, end="")
    return report_md
