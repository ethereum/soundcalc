from __future__ import annotations

import math

from soundcalc.common.fields import FieldParams
from soundcalc.proxgaps.proxgaps_regime import ProximityGapsRegime


class PerRateRegime(ProximityGapsRegime):
    """
    A regime chosen per code.

    WHIR's soundness theorem takes one proximity parameter per iteration, so an
    instance may count its first oracle in the unique-decoding regime and the
    oracles it commits later under the Johnson bound.  Every code of one
    iteration has that iteration's rate, so the regime is looked up by the
    rate; iterations that share a rate share a regime.
    """

    def __init__(self, field: FieldParams, by_log_inv_rate: dict[int, ProximityGapsRegime]):
        super().__init__(field)
        self.by_log_inv_rate = by_log_inv_rate

    def identifier(self) -> str:
        names = [self.by_log_inv_rate[k].identifier() for k in sorted(self.by_log_inv_rate)]
        if all(name == names[0] for name in names):
            return names[0]
        return " / ".join(names)

    def _regime(self, rate: float) -> ProximityGapsRegime:
        return self.by_log_inv_rate[round(-math.log2(rate))]

    def get_proximity_parameter(self, rate: float, dimension: int) -> float:
        return self._regime(rate).get_proximity_parameter(rate, dimension)

    def get_max_list_size(self, rate: float, dimension: int) -> float:
        return self._regime(rate).get_max_list_size(rate, dimension)

    def get_error_powers(self, rate: float, dimension: int, batch_size: int) -> float:
        return self._regime(rate).get_error_powers(rate, dimension, batch_size)

    def get_error_linear(self, rate: float, dimension: int) -> float:
        return self._regime(rate).get_error_linear(rate, dimension)

    def get_error_multilinear(self, rate: float, dimension: int, batch_size: int) -> float:
        return self._regime(rate).get_error_multilinear(rate, dimension, batch_size)
