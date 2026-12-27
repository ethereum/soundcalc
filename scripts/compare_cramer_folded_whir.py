#!/usr/bin/env python3
"""
Standalone comparison of UDR, JBR, and CramerFoldedRegime across
KoalaBear^5, KoalaBear^6, Goldilocks^3, and BF64^3.

Demonstrates:
1. Direct plug-in compatibility of `CramerFoldedRegime` with soundcalc's
   existing `WHIR` proximity/MCA hooks (`WHIR.get_pcs_security_levels(regime)`).
2. Exact rational (`fractions.Fraction`) proximity radius, list size, minimal
   `H_min`, MCA folding bits, and zero-PoW query counts needed for 128-bit
   classical RBR soundness across the four field families.

Scope note: soundcalc's existing `WHIR` class models plain-RS (`s = 1`) proof
sizes and shift checks (omitting `s`-factor leaf packing and the
`q * (s - 1) / |F|` folded-bundle slot-batching term). This script compares
the proximity-gap and MCA hooks only; end-to-end Folded-RS WHIR proof sizes
and shift soundness are modeled by `soundcalc.pcs.cramer_folded_whir.CramerFoldedWHIR`.
"""

from __future__ import annotations

import math
import sys
from fractions import Fraction
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from soundcalc.common.fields import GOLDILOCKS_3, KOALABEAR_5, FieldParams
from soundcalc.pcs.whir import WHIR, WHIRConfig
from soundcalc.proxgaps.cramer_folded import (
    BF64_3,
    KOALABEAR_6,
    CramerFoldedRegime,
)
from soundcalc.proxgaps.johnson_bound import JohnsonBoundRegime
from soundcalc.proxgaps.unique_decoding import UniqueDecodingRegime


def _queries_for_bits(delta: float, target_bits: int) -> int:
    return math.ceil(-target_bits / math.log2(1.0 - delta))


def _neg_log2(val: float) -> float:
    if val <= 0.0:
        return math.inf
    return -math.log2(val)


def main() -> None:
    cases: list[tuple[str, FieldParams, int, int, int, Fraction]] = [
        # (label, field, log_degree, log_inv_rate, s, delta_cfr)
        ("KoalaBear^5 (155b)", KOALABEAR_5, 20, 3, 32, Fraction(69, 100)),
        ("KoalaBear^6 (186b)", KOALABEAR_6, 20, 3, 16, Fraction(70, 100)),
        ("Goldilocks^3 (192b)", GOLDILOCKS_3, 20, 3, 16, Fraction(70, 100)),
        ("BF64^3 (192b)", BF64_3, 20, 3, 16, Fraction(70, 100)),
    ]

    print("=" * 116)
    print("UDR vs. JBR vs. CramerFoldedRegime (WHIR Round 0: k = 2^20, rho = 1/8, 0b PoW)")
    print("=" * 116)
    print(
        f"{'Field':20s} | {'Regime':20s} | {'delta':7s} | {'L':6s} | "
        f"{'H_min':5s} | {'MCA bits':9s} | {'q(128b,0bPoW)':13s} | {'WHIR RBR min':12s}"
    )
    print("-" * 116)

    for label, field, log_deg, log_inv_rate, s, delta_cfr in cases:
        dim = 1 << log_deg
        rate = 2.0 ** (-log_inv_rate)

        regimes = [
            UniqueDecodingRegime(field),
            JohnsonBoundRegime(field),
            CramerFoldedRegime(field, folding_param=s, delta=delta_cfr),
        ]

        # Build a zero-PoW 2-iteration WHIR instance exercising the proximity
        # and MCA hooks across all three regimes.
        for regime in regimes:
            delta = regime.get_proximity_parameter(rate, dim)
            list_size = regime.get_max_list_size(rate, dim)
            q0 = _queries_for_bits(delta, 128)
            mca_err = regime.get_error_powers(rate, dim, 2)
            mca_bits = _neg_log2(mca_err)

            if isinstance(regime, CramerFoldedRegime):
                bound = regime.get_bound_exact(rate, dim, ell=1)
                h_str = str(bound.H)
            else:
                h_str = "-"

            whir_cfg = WHIRConfig(
                hash_size_bits=256,
                log_inv_rate=log_inv_rate,
                num_iterations=2,
                folding_factors=[3, 3],
                field=field,
                log_degree=log_deg,
                batch_size=1,
                power_batching=True,
                grinding_batching_phase=0,
                constraint_degree=3,
                grinding_bits_folding=[[0, 0, 0], [0, 0, 0]],
                num_queries=[q0, q0],
                grinding_bits_queries=[0, 0],
                num_ood_samples=[2],
                grinding_bits_ood=[0],
            )

            whir = WHIR(whir_cfg)
            levels = whir.get_pcs_security_levels(regime)
            whir_min = min(levels.values())

            print(
                f"{label:20s} | {regime.identifier():20s} | {delta:7.4f} | "
                f"{list_size:6.1f} | {h_str:5s} | {mca_bits:8.2f}b | "
                f"{q0:13d} | {whir_min:10d}b"
            )
        print("-" * 116)
    print(
        "Note: WHIR RBR min exercises soundcalc's plain-RS WHIR proximity/MCA hooks only "
        "(see soundcalc.pcs.cramer_folded_whir.CramerFoldedWHIR for full folded-RS proof sizes and slot-batching)."
    )


if __name__ == "__main__":
    main()
