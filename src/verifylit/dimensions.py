"""Physical-dimension algebra for a conservative, pure-Python unit guard."""

import re
import unicodedata

Dimension = tuple[int, int, int, int, int, int]

# Mass, length, time, current, temperature, and amount of substance.
_DIMENSIONLESS: Dimension = (0, 0, 0, 0, 0, 0)
_UNITS: dict[str, Dimension] = {
    "%": _DIMENSIONLESS,
    "m": (0, 1, 0, 0, 0, 0),
    "g": (1, 0, 0, 0, 0, 0),
    "s": (0, 0, 1, 0, 0, 0),
    "min": (0, 0, 1, 0, 0, 0),
    "h": (0, 0, 1, 0, 0, 0),
    "A": (0, 0, 0, 1, 0, 0),
    "K": (0, 0, 0, 0, 1, 0),
    "°C": (0, 0, 0, 0, 1, 0),
    "°F": (0, 0, 0, 0, 1, 0),
    "mol": (0, 0, 0, 0, 0, 1),
    "L": (0, 3, 0, 0, 0, 0),
    "Hz": (0, 0, -1, 0, 0, 0),
    "N": (1, 1, -2, 0, 0, 0),
    "Pa": (1, -1, -2, 0, 0, 0),
    "J": (1, 2, -2, 0, 0, 0),
    "W": (1, 2, -3, 0, 0, 0),
    "Wh": (1, 2, -2, 0, 0, 0),
    "C": (0, 0, 1, 1, 0, 0),
    "Ah": (0, 0, 1, 1, 0, 0),
    "V": (1, 2, -3, -1, 0, 0),
    "F": (-1, -2, 4, 2, 0, 0),
    "Ω": (1, 2, -3, -2, 0, 0),
    "ohm": (1, 2, -3, -2, 0, 0),
    "S": (-1, -2, 3, 2, 0, 0),
    "T": (1, 0, -2, -1, 0, 0),
    "eV": (1, 2, -2, 0, 0, 0),
}
_PREFIXES = {
    "f": -15,
    "p": -12,
    "n": -9,
    "u": -6,
    "µ": -6,
    "μ": -6,
    "m": -3,
    "c": -2,
    "d": -1,
    "k": 3,
    "M": 6,
    "G": 9,
    "T": 12,
}

# Longest matches prevent Wh from being read as W followed by h, and mS from
# being read as metres followed by siemens. Prefix magnitudes do not affect
# dimensions, but recognizing them keeps compound units intact.
_CANDIDATES = sorted(
    [
        *_UNITS.items(),
        *((prefix + unit, dim) for prefix in _PREFIXES for unit, dim in _UNITS.items()),
    ],
    key=lambda item: len(item[0]),
    reverse=True,
)

_DIMENSION_NAMES = {
    _DIMENSIONLESS: "dimensionless",
    _UNITS["m"]: "length",
    _UNITS["g"]: "mass",
    _UNITS["s"]: "time",
    _UNITS["A"]: "electric current",
    _UNITS["K"]: "temperature",
    _UNITS["mol"]: "amount of substance",
    _UNITS["L"]: "volume",
    _UNITS["Hz"]: "frequency",
    _UNITS["N"]: "force",
    _UNITS["Pa"]: "pressure",
    _UNITS["J"]: "energy",
    _UNITS["W"]: "power",
    _UNITS["C"]: "electric charge",
    _UNITS["V"]: "voltage",
    _UNITS["F"]: "capacitance",
    _UNITS["Ω"]: "resistance",
    _UNITS["S"]: "conductance",
    _UNITS["T"]: "magnetic flux density",
}

_PHRASES = {
    "ionic conductivity": "S/m",
    "electrical conductivity": "S/m",
    "thermal conductivity": "W/mK",
    "specific energy": "J/kg",
    "specific capacity": "Ah/kg",
    "ionic conductance": "S",
}
_AXES = ("M", "L", "T", "I", "Θ", "N")
_IN_UNIT = re.compile(
    r"\bin\s+([A-Za-zµμΩ°%][^\s(),;?.!]*"
    r"(?:\s+(?:cm|mm|m|kg|g|h|s|mol|L)(?:\^?[+-]?\d+)?)*)",
    re.IGNORECASE,
)


def _scaled(dim: Dimension, factor: int) -> Dimension:
    return tuple(power * factor for power in dim)


def _combined(left: Dimension, right: Dimension) -> Dimension:
    return tuple(a + b for a, b in zip(left, right, strict=True))


def _factor(unit: str, start: int) -> tuple[Dimension, int] | None:
    for symbol, dim in _CANDIDATES:
        if not unit.startswith(symbol, start):
            continue
        end = start + len(symbol)
        match = re.match(r"\^?([+-]?\d+)", unit[end:])
        exponent = int(match.group(1)) if match else 1
        if match:
            end += match.end()
        return _scaled(dim, exponent), end
    return None


def unit_dimension(unit: str) -> tuple[int, ...] | None:
    """Return the SI dimension tuple for a unit, or None if it is unrecognized."""
    compact = unicodedata.normalize("NFKC", unit)
    compact = compact.replace("−", "-").replace("–", "-").replace("—", "-")
    compact = re.sub(r"\s+", "", compact)
    # In thermal-conductivity units, W/mK conventionally means W/(m K), not
    # watts per millikelvin. A standalone mK still parses as millikelvin.
    compact = compact.replace("W/mK", "W/m·K")
    if not compact:
        return None

    result = _DIMENSIONLESS
    position = 0
    sign = 1
    need_factor = True
    while position < len(compact):
        char = compact[position]
        if char in "/·*":
            if need_factor:
                return None
            if char == "/":
                sign = -1
            position += 1
            need_factor = True
            continue
        parsed = _factor(compact, position)
        if parsed is None:
            return None
        dim, position = parsed
        result = _combined(result, _scaled(dim, sign))
        need_factor = False
    return None if need_factor else result


def dimension_name(dim: tuple[int, ...]) -> str:
    """Return a concise physical-quantity name or an SI exponent expression."""
    if dim in _DIMENSION_NAMES:
        return _DIMENSION_NAMES[dim]
    if len(dim) != 6:
        return "unknown dimension"
    conductivity = _combined(_UNITS["S"], _scaled(_UNITS["m"], -1))
    if dim == conductivity:
        return "electrical conductivity"
    thermal = _combined(_UNITS["W"], _scaled(_UNITS["m"], -1))
    thermal = _combined(thermal, _scaled(_UNITS["K"], -1))
    if dim == thermal:
        return "thermal conductivity"
    if dim == _combined(_UNITS["J"], _scaled(_UNITS["g"], -1)):
        return "specific energy"
    if dim == _combined(_UNITS["Ah"], _scaled(_UNITS["g"], -1)):
        return "specific capacity"
    return " ".join(
        axis if power == 1 else f"{axis}^{power}"
        for axis, power in zip(_AXES, dim, strict=True)
        if power
    )


def expected_dimensions(
    question: str, expected_unit: str | None = None
) -> tuple[set[tuple[int, ...]], str]:
    """Infer acceptable dimensions and a target label from a question or unit."""
    normalized = unicodedata.normalize("NFKC", question).replace("µ", "μ")
    phrases = [phrase for phrase in _PHRASES if re.search(rf"\b{phrase}\b", normalized, re.I)]
    label = " or ".join(phrases)

    if expected_unit is not None:
        dim = unit_dimension(expected_unit)
        return ({dim}, label or dimension_name(dim)) if dim is not None else (set(), "")

    candidates = [match.group(1) for match in re.finditer(r"\(([^()]*)\)", normalized)]
    candidates.extend(match.group(1) for match in _IN_UNIT.finditer(normalized))
    dimensions = set()
    for candidate in candidates:
        dim = unit_dimension(candidate)
        if dim is not None:
            dimensions.add(dim)
    if dimensions:
        return dimensions, label or " or ".join(sorted(dimension_name(d) for d in dimensions))
    if phrases:
        return {unit_dimension(_PHRASES[phrase]) for phrase in phrases}, label
    return set(), ""
