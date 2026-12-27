from __future__ import annotations
import argparse

from .main import main

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="soundcalc - Analyze zkVM security levels"
    )
    parser.add_argument(
        "--print-only",
        nargs="+",
        help="Only print specified zkVMs to console (e.g., --print-only ZisK Miden)",
        default=None,
    )
    parser.add_argument(
        "--qrom",
        action="store_true",
        help="Print opt-in classical ROM, CDHZ25 QROM BCS, and Merkle digest audit report (does not modify reports/)",
    )
    parser.add_argument(
        "--out",
        type=str,
        default=None,
        help="Optional Markdown output file path (requires --qrom)",
    )

    args = parser.parse_args()
    if args.out is not None and not args.qrom:
        parser.error("--out requires --qrom")

    if args.qrom:
        from .qrom.report import run_qrom_cli

        run_qrom_cli(print_only=args.print_only, out_path=args.out)
    else:
        main(print_only=args.print_only)



