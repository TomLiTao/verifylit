import pytest

from verifylit.dimensions import dimension_name, expected_dimensions, unit_dimension
from verifylit.verifier import dimension_errors

CONDUCTIVITY_QUESTION = "What room-temperature ionic conductivity (mS/cm) is reported?"


@pytest.mark.parametrize(
    "left,right",
    [
        ("mS/cm", "S/m"),
        ("mS cm⁻¹", "S·m⁻¹"),
        ("mS cm-1", "S m^-1"),
        ("Wh/kg", "J/kg"),
        ("mAh/g", "Ah/kg"),
        ("W/mK", "W m^-1 K^-1"),
    ],
)
def test_equivalent_unit_dimensions(left, right):
    assert unit_dimension(left) == unit_dimension(right)


def test_distinct_and_unknown_unit_dimensions():
    assert unit_dimension("mS") != unit_dimension("mS/cm")
    assert unit_dimension("W/mK") != unit_dimension("W")
    assert unit_dimension("furlongs") is None
    assert unit_dimension("invented-unit") is None


@pytest.mark.parametrize(
    "phrase,unit",
    [
        ("ionic conductivity", "mS/cm"),
        ("electrical conductivity", "S/m"),
        ("thermal conductivity", "W/mK"),
        ("specific energy", "Wh/kg"),
        ("specific capacity", "mAh/g"),
        ("ionic conductance", "mS"),
    ],
)
def test_expected_dimensions_from_quantity_phrases(phrase, unit):
    dimensions, label = expected_dimensions(f"What {phrase} is reported?")
    assert dimensions == {unit_dimension(unit)}
    assert label == phrase


def test_expected_dimensions_from_explicit_units_only():
    dimensions, label = expected_dimensions("What value is reported in W/mK?")
    assert dimensions == {unit_dimension("W/mK")}
    assert label == "thermal conductivity"
    assert expected_dimensions("What value is reported?") == (set(), "")
    assert dimension_name(unit_dimension("mS")) == "conductance"


def test_dimension_errors_flag_conductance_for_conductivity():
    errors = dimension_errors(CONDUCTIVITY_QUESTION, "418.7 mS ionic conductance at 25 °C")
    assert len(errors) == 1
    assert "ionic conductivity" in errors[0]
    assert 'conductance in "418.7 mS"' in errors[0]


@pytest.mark.parametrize(
    "claim",
    ["6.0 mS cm⁻¹ at 25 °C", "4.8 mS cm⁻¹ at room temperature"],
)
def test_dimension_errors_accept_target_and_auxiliary_units(claim):
    assert dimension_errors(CONDUCTIVITY_QUESTION, claim) == []


def test_dimension_errors_are_conservative_for_unknown_or_untargeted_units():
    assert dimension_errors(CONDUCTIVITY_QUESTION, "6.0 furlongs at 25 °C") == []
    assert dimension_errors("What value is reported?", "418.7 mS") == []
    assert dimension_errors("", "418.7 mS", expected_unit="mS/cm")
