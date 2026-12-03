import pytest

from verifylit.verifier import number_errors


@pytest.mark.parametrize(
    "claim,source",
    [
        ("4.8 mS/cm", "4.8 mS cm⁻¹"),
        ("6.0 °C", "6.0 °C"),
        ("−2.1 mV", "−2.1 mV"),
        ("3.5 ± 0.1 mS/cm", "3.5 ± 0.1 mS/cm"),
        ("1.2–1.8 Hz", "1.2–1.8 Hz"),
        ("1.2 × 10⁻³ S/cm", "1.2 × 10⁻³ S cm⁻¹"),
        ("≥7 mS/cm", "≥ 7 mS cm⁻¹"),
        ("up to 11 mS/cm", "up to 11 mS cm⁻¹"),
    ],
)
def test_traced(claim, source):
    assert not number_errors(claim, source)


@pytest.mark.parametrize(
    "claim,source",
    [
        ("4.8 S/cm", "4.8 mS/cm"),
        ("4.8 mS/cm", "4.81 mS/cm"),
        ("-2.1 mV", "2.1 mV"),
        ("2.1 mV", "-2.1 mV"),
        ("1.2e3 V", "1.2e-3 V"),
        ("3.5 ± 0.2 mS/cm", "3.5 ± 0.1 mS/cm"),
        ("1.2–1.8 Hz", "1.2 Hz and 1.8 Hz"),
        ("7 mS/cm", "≥ 7 mS/cm"),
        ("5 V", "25 V"),
        ("4.8 mS/cm", "4.8 mS at 25 °C"),
        ("2 mol/L", "2 cd"),
        ("4.8 W/mK", "4.8 W"),
        ("2 kPa", "2 MPa"),
        ("18 furlongs", "18 leagues"),
        ("0.5 μg/kg", "0.5 μg/mL"),
    ],
)
def test_flags_changed_quantity(claim, source):
    assert number_errors(claim, source)


def test_thousands_separator_and_upper_bound():
    assert number_errors("200 mS/cm", "2,200 mS/cm")
    assert number_errors("3 Hz", "at most 3 Hz")
