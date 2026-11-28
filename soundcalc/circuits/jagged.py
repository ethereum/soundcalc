from __future__ import annotations

from dataclasses import dataclass
from math import log2, ceil

from soundcalc.circuits.circuit import Circuit
from soundcalc.common.fields import FieldParams
from soundcalc.common.utils import get_bits_of_security_from_error
from soundcalc.lookups.logup import LogUp
from soundcalc.pcs.pcs import PCS
from soundcalc.pcs.fri import FRI
from soundcalc.pcs.whir import WHIR
from soundcalc.proxgaps.johnson_bound import JohnsonBoundRegime
from soundcalc.proxgaps.per_code import PerRateRegime
from soundcalc.proxgaps.proxgaps_regime import ProximityGapsRegime
from soundcalc.proxgaps.unique_decoding import UniqueDecodingRegime


def sumcheck_size_bits(
    degree: int,
    num_variables: int,
    field_size_bits: int
) -> int:
    return (num_variables * (degree + 2) + 2) * field_size_bits


@dataclass(frozen=True)
class JaggedConfig:
    """
    Configuration for Jagged PCS over a dense PCS (FRI/Basefold or WHIR).
    """
    # The configuration for the dense PCS
    dense_pcs: FRI | WHIR

    # The maximum height of the trace.
    trace_length: int

    # The maximum width of the trace.
    trace_width: int

class JaggedPCS(PCS):
    """
    Jagged Polynomial Commitment Scheme.
    """

    def __init__(self, config: JaggedConfig):
        self.dense_pcs = config.dense_pcs
        self.trace_length = config.trace_length
        self.trace_width = config.trace_width
        self.label = config.dense_pcs.label

    def get_pcs_security_levels(self, regime: ProximityGapsRegime) -> dict[str, int]:
        """
        Returns PCS-specific security levels for a given regime.
        """
        bits = self.dense_pcs.get_pcs_security_levels(regime)
        bits["reduce to dense PCS"] = get_bits_of_security_from_error(self._get_reduction_error())
        return bits

    def _get_reduction_error(self) -> float:
        """
        Returns the error from the zerocheck evaluation claims to the dense PCS.
        """
        log_trace = self._log_dense_trace()
        epsilon_RLC = ceil(log2(self.trace_width)) / self.dense_pcs.field.F
        epsilon_jagged_sumcheck = (2 * log_trace) / self.dense_pcs.field.F
        epsilon_jagged_evaluation_sumcheck = (2 * (2 * log_trace + 2)) / self.dense_pcs.field.F
        return epsilon_RLC + epsilon_jagged_sumcheck + epsilon_jagged_evaluation_sumcheck

    def _log_dense_trace(self) -> int:
        """
        Number of variables the jagged reduction runs over: the dense trace plus
        the batch it is committed in.  Read through the PCS getters so the dense
        scheme can be FRI or WHIR.
        """
        return ceil(log2(self.dense_pcs.get_trace_length())) + ceil(log2(self.dense_pcs.batch_size))

    def _reduction_proof_size_bits(self) -> int:
        log_trace = self._log_dense_trace()
        field_bits = self.dense_pcs.field.extension_field_element_size_bits()

        jagged_sumcheck_size = sumcheck_size_bits(
            degree = 2,
            num_variables = log_trace,
            field_size_bits = field_bits
        )

        jagged_evaluation_sumcheck_size = sumcheck_size_bits(
            degree = 2,
            num_variables = 2 * log_trace + 2,
            field_size_bits = field_bits
        )

        return jagged_sumcheck_size + jagged_evaluation_sumcheck_size


    def _get_proof_size_bits(self, expected: bool) -> int:
        """
        Returns an estimate for the proof size, given in bits.
        """
        return self.dense_pcs._get_proof_size_bits(expected) + self._reduction_proof_size_bits()

    def get_rate(self) -> float:
        return self.dense_pcs.get_rate()

    def get_dimension(self) -> int:
        return self.dense_pcs.get_dimension()

    def get_trace_length(self) -> int:
        return self.trace_length

    def get_parameter_summary(self) -> str:
        """
        Returns a description of the parameters of the PCS.
        """
        if not isinstance(self.dense_pcs, FRI):
            return self._non_fri_parameter_summary()

        lines = []
        lines.append("")
        lines.append("```")

        params = {
            "hash_size_bits": self.dense_pcs.hash_size_bits,
            "rho": self.dense_pcs.rho,
            "k = -log2(rho)": self.dense_pcs.k,
            "dense_length": self.dense_pcs.trace_length,
            "trace_length": self.trace_length,
            "h = log2(dense_length)": self.dense_pcs.h,
            "domain_size D = dense_length / rho": self.dense_pcs.D,
            "dense_batch_size": self.dense_pcs.batch_size,
            "trace_width": self.trace_width,
            "power_batching": self.dense_pcs.power_batching,
            "multilinear_batching": self.dense_pcs.multilinear_batching,
            "num_queries": self.dense_pcs.num_queries,
            "gap_to_radius": self.dense_pcs.gap_to_radius,
            "FRI_folding_factors": self.dense_pcs.FRI_folding_factors,
            "FRI_early_stop_degree": self.dense_pcs.FRI_early_stop_degree,
            "FRI_rounds_n": self.dense_pcs.FRI_rounds_n,
            "grinding_query_phase": self.dense_pcs.grinding_query_phase,
            "grinding_commit_phase": self.dense_pcs.grinding_commit_phase,
            "field": self.dense_pcs.field.to_string(),
            "field_extension_degree": self.dense_pcs.field_extension_degree,
        }

        key_width = max(len(k) for k in params.keys())
        for k, v in params.items():
            lines.append(f"  {k:<{key_width}} : {v}")

        lines.append("```")
        return "\n".join(lines)

    def _non_fri_parameter_summary(self) -> str:
        """
        The jagged layer's own parameters, followed by the dense PCS's summary.
        FRI and WHIR do not share a parameter set, so a dense scheme other than
        FRI describes itself.
        """
        dense_summary = self.dense_pcs.get_parameter_summary().split("\n")

        jagged_params = {
            "dense_pcs": self.dense_pcs.label,
            "trace_length": self.trace_length,
            "trace_width": self.trace_width,
        }
        key_width = max(len(k) for k in jagged_params.keys())
        jagged_lines = [f"  {k:<{key_width}} : {v}" for k, v in jagged_params.items()]

        # Insert the jagged keys at the top of the dense PCS's code block.
        for i, line in enumerate(dense_summary):
            if line.strip() == "```":
                return "\n".join(dense_summary[:i + 1] + jagged_lines + dense_summary[i + 1:])
        return "\n".join(dense_summary + jagged_lines)

    def get_report_parameter_lines(self) -> list[str]:
        return self.dense_pcs.get_report_parameter_lines()


@dataclass(frozen=True)
class JaggedCircuitConfig:
    """Configuration for a JaggedCircuit."""
    name: str
    dense_pcs: FRI | WHIR
    field: FieldParams
    trace_length: int
    trace_width: int
    num_constraints: int
    AIR_max_degree: int
    lookups: list[LogUp] | None = None
    # "unique" (default) or "list": the proximity regime the dense PCS is
    # analysed in.  The reduction, the zerocheck and the lookups depend on it
    # only through the list size of the first oracle.
    explicit_regime: str | None = None
    # The Johnson-bound multiplicity m when explicit_regime is "list".
    explicit_m: int | None = None
    # WHIR only, in place of explicit_regime: the Johnson-bound multiplicity
    # each iteration's oracle is counted with, 0 for unique decoding.
    whir_johnson_m: list[int] | None = None


class JaggedCircuit(Circuit):
    """
    Circuit using the Jagged proof system over a dense PCS.

    Jagged adds a sumcheck-based reduction layer on top of a dense PCS, plus a
    multilinear zerocheck for constraint satisfaction.  The dense scheme is FRI
    (Basefold) for SP1 and WHIR for Ziren; the reduction analysis itself is the
    same either way.  The dense PCS is analysed in the unique-decoding regime
    unless the config names the list-decoding (Johnson-bound) regime, for the
    whole PCS or per WHIR iteration.
    """

    def __init__(self, config: JaggedCircuitConfig):
        self.name = config.name
        self.field = config.field
        self.proof_system_name = "Jagged"
        self._jagged_pcs = JaggedPCS(JaggedConfig(
            dense_pcs=config.dense_pcs,
            trace_length=config.trace_length,
            trace_width=config.trace_width,
        ))
        self.pcs = self._jagged_pcs
        self.num_constraints = config.num_constraints
        self.AIR_max_degree = config.AIR_max_degree
        self._lookups = config.lookups or []
        if config.whir_johnson_m is not None:
            self._regime = self._per_iteration_regime(config)
        elif config.explicit_regime in (None, "unique"):
            self._regime = UniqueDecodingRegime(config.field)
        elif config.explicit_regime == "list":
            self._regime = JohnsonBoundRegime(config.field, explicit_m=config.explicit_m)
        else:
            raise ValueError(
                f"circuit {config.name!r}: explicit_regime must be \"unique\" or \"list\", "
                f"got {config.explicit_regime!r}"
            )

    @staticmethod
    def _per_iteration_regime(config: JaggedCircuitConfig) -> ProximityGapsRegime:
        """
        The regime `whir_johnson_m` describes: iteration i's oracle in unique
        decoding when its entry is 0, under the Johnson bound at that
        multiplicity otherwise.  The regime is looked up by the rate of the
        code, so two iterations at one rate must share an entry.
        """
        dense = config.dense_pcs
        multiplicities = config.whir_johnson_m
        if not isinstance(dense, WHIR):
            raise ValueError(f"circuit {config.name!r}: whir_johnson_m needs dense_pcs = \"whir\"")
        if config.explicit_regime is not None:
            raise ValueError(
                f"circuit {config.name!r}: set explicit_regime or whir_johnson_m, not both"
            )
        if len(multiplicities) != dense.num_iterations:
            raise ValueError(
                f"circuit {config.name!r}: whir_johnson_m must have {dense.num_iterations} "
                f"entries (one per iteration), got {len(multiplicities)}"
            )
        m_by_log_inv_rate: dict[int, int] = {}
        for log_inv_rate, m in zip(dense.log_inv_rates, multiplicities):
            if m_by_log_inv_rate.setdefault(log_inv_rate, m) != m:
                raise ValueError(
                    f"circuit {config.name!r}: whir_johnson_m gives two multiplicities "
                    f"for the iterations at rate 2^-{log_inv_rate}"
                )
        return PerRateRegime(config.field, {
            log_inv_rate: UniqueDecodingRegime(config.field) if m == 0
            else JohnsonBoundRegime(config.field, explicit_m=m)
            for log_inv_rate, m in m_by_log_inv_rate.items()
        })

    def get_lookups(self) -> list[LogUp]:
        """Returns the list of lookups for this circuit."""
        return self._lookups

    def get_security_levels(self) -> dict[str, dict[str, float]]:
        regime = self._regime
        pcs_levels = self.pcs.get_pcs_security_levels(regime)

        # The arguments above the PCS (reduction, zerocheck, lookups) are
        # analysed for one committed polynomial.  When the first oracle is not
        # in the unique-decoding regime the commitment admits a list of them,
        # and a union bound over the list multiplies those errors by its size.
        # In unique decoding the list has one element and nothing changes.
        list_size = regime.get_max_list_size(self.pcs.get_rate(), self.pcs.get_dimension())
        list_bits = log2(list_size) if list_size > 1 else 0
        pcs_levels["reduce to dense PCS"] -= list_bits

        # Multilinear zerocheck error
        log_height = ceil(log2(self.pcs.get_trace_length()))
        zerocheck_error = (self.num_constraints + (self.AIR_max_degree + 2) * log_height) / self.field.F
        all_levels = pcs_levels | {
            "zerocheck": get_bits_of_security_from_error(zerocheck_error * list_size)
        }

        # Add lookup security levels
        for lookup in self._lookups:
            all_levels[lookup.get_name()] = lookup.get_soundness_bits() - list_bits

        all_levels["total"] = min(all_levels.values())
        return {regime.identifier(): all_levels}

    def get_parameter_summary(self) -> str:
        """Returns a description of the parameters of the circuit."""
        pcs_summary = self.pcs.get_parameter_summary()
        lines = pcs_summary.split("\n")

        # Find the closing ``` (last one) and insert params before it
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip() == "```":
                extra_lines = []
                for lookup in self._lookups:
                    extra_lines.append(f"  lookup (logup)                     : {lookup.get_name()}")
                if extra_lines:
                    lines = lines[:i] + extra_lines + lines[i:]
                break

        return "\n".join(lines)

    def get_report_parameter_lines(self) -> list[str]:
        """Returns markdown-formatted parameter lines for reports."""
        dense = self._jagged_pcs.dense_pcs
        if not isinstance(dense, FRI):
            # FRI and WHIR do not share a parameter set (rates per round, early
            # stop degree, ...), so a dense scheme other than FRI reports its own.
            lines = [
                f"- Proof system: {self.proof_system_name} over {dense.label}",
                f"- Trace length: {self._jagged_pcs.trace_length}",
                f"- Trace width: {self._jagged_pcs.trace_width}",
            ]
            lines.extend(dense.get_report_parameter_lines())
            for lookup in self._lookups:
                lines.append(f"- Lookup (logup): {lookup.get_name()}")
            return lines

        batching = "Powers" if dense.power_batching else "Affine"
        lines = [
            f"- Proof system: {self.proof_system_name}",
            f"- PCS: {dense.label}",
            f"- Hash size (bits): {dense.hash_size_bits}",
            f"- Number of queries: {dense.num_queries}",
            f"- Grinding query phase (bits): {dense.grinding_query_phase}",
        ]
        if dense.grinding_commit_phase > 0:
            lines.append(f"- Grinding commit phase (bits): {dense.grinding_commit_phase}")
        lines.extend([
            f"- Field: {dense.field.to_string()}",
            f"- Rate (ρ): {dense.rho}",
            f"- Dense trace length: $2^{{{dense.h}}}$",
            f"- Trace length: {self._jagged_pcs.trace_length}",
            f"- Trace width: {self._jagged_pcs.trace_width}",
            f"- FRI rounds: {dense.FRI_rounds_n}",
            f"- FRI folding factors: {dense.FRI_folding_factors}",
            f"- FRI early stop degree: {dense.FRI_early_stop_degree}",
            f"- Dense batch size: {dense.batch_size}",
            f"- Batching: {batching}",
        ])
        for lookup in self._lookups:
            lines.append(f"- Lookup (logup): {lookup.get_name()}")
        return lines
