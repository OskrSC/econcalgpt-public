"""Explicit scaling; never infer a vendor's unit from an ambiguous string."""

from decimal import Decimal, localcontext

from mmis.domain.enums import Unit
from mmis.domain.value_objects import EconomicValue


def scale_value(value: Decimal, unit: Unit, scale: str = "1") -> EconomicValue:
    if scale not in ("1", "K", "M", "B"):
        raise ValueError("Unknown scale")
    if scale != "1" and unit not in (Unit.COUNT, Unit.BARREL, Unit.USD):
        raise ValueError("Scale incompatible with unit")
    EconomicValue(value, unit)
    exponent = {"1": 0, "K": 3, "M": 6, "B": 9}[scale]
    with localcontext() as context:
        context.prec = max(context.prec, len(value.as_tuple().digits) + exponent)
        return EconomicValue(value.scaleb(exponent), unit)
