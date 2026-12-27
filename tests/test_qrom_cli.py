"""Unit and CLI integration tests for opt-in `python3 -m soundcalc --qrom`."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from soundcalc.qrom.report import run_qrom_cli


def test_qrom_cli_prints_every_loadable_zkvm_and_merkle_digest_guard(tmp_path: Path):
    """
    Running `python3 -m soundcalc --qrom --out <path>` succeeds with zero
    warnings, writes the exact Markdown report to `<path>`, lists every
    loadable zkVM, and includes the Q-128 B_min = 50 B Merkle digest and
    internal chaining-value (CV) guard table.
    """
    out_file = tmp_path / "qrom_report.md"
    proc = subprocess.run(
        [sys.executable, "-W", "error", "-m", "soundcalc", "--qrom", "--out", str(out_file)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stderr == ""
    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert proc.stdout == content

    # Every loadable zkVM in soundcalc must appear in Section 1.
    for vm_name in (
        "Airbender",
        "OpenVM",
        "OpenVM2",
        "Pico",
        "SP1",
        "Venus",
        "ZisK",
        "zkDTVM",
        "DummySTIR (test fixture)",
        "DummyWHIR (test fixture)",
    ):
        assert vm_name in content, f"Missing loadable zkVM {vm_name!r} in --qrom output"

    # Skipped incomplete TOML configs are disclosed transparently.
    assert "Miden" in content
    assert "RISC0" in content

    # Section 2 verifies the Q-128 B_min = 50 B floor and internal-CV guard.
    assert "B_min = 50 B" in content
    assert "398" in content
    assert "SHA-256" in content
    assert "SHA-384" in content
    assert "7360.0 / 6080.0" in content
    assert "BLAKE3-400" in content
    assert "FAIL (256b CV)" in content
    assert "BLAKE2b-400" in content
    assert "SHAKE256-400" in content
    assert "SHA-512/400" in content
    assert "PASS (512b CV)" in content
    assert "SHA-512" in content
    assert "2.16e-35 / 1.79e-35" in content


def test_qrom_cli_print_only_filter_and_out_requires_qrom(tmp_path: Path):
    """Verify `--print-only` filtering works with `--qrom` and `--out` requires `--qrom`."""
    md = run_qrom_cli(print_only=["ZisK", "Pico"], include_merkle_audit=False)
    assert "| ZisK |" in md
    assert "| Pico |" in md
    assert "| Airbender |" not in md
    assert "B_min = 50 B" not in md

    bad = subprocess.run(
        [sys.executable, "-m", "soundcalc", "--out", str(tmp_path / "bad.md")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode != 0
    assert "--out requires --qrom" in bad.stderr


def test_default_cli_leaves_reports_byte_identical():
    """
    Running default `python3 -m soundcalc` must succeed with zero warnings and
    leave every file in `reports/` byte-identical.
    """
    repo_root = Path(__file__).resolve().parent.parent
    reports_dir = repo_root / "reports"
    before = {
        p.name: p.read_bytes()
        for p in sorted(reports_dir.iterdir())
        if p.is_file()
    }

    proc = subprocess.run(
        [sys.executable, "-W", "error", "-m", "soundcalc"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stderr == ""

    after = {
        p.name: p.read_bytes()
        for p in sorted(reports_dir.iterdir())
        if p.is_file()
    }
    assert after == before
