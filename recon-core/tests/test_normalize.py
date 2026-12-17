import pytest

from recon_core.normalize import ValueProblem, id_text, rupees, to_hundredths, to_int_id


@pytest.mark.parametrize("text, expected", [("5171", 5171), ("5171.0", 5171), (" 42 ", 42),
                                            ("", 0), (None, 0), ("nan", 0)])
def test_int_id(text, expected):
    assert to_int_id(text) == expected


def test_int_id_rejects_decimals_and_text():
    with pytest.raises(ValueProblem):
        to_int_id("12.5")
    with pytest.raises(ValueProblem):
        to_int_id("RO-12")


@pytest.mark.parametrize("text, expected", [("760227.12", 76022712), ("6750", 675000),
                                            ("-1200.5", -120050), ("1,00,000.00", 10000000),
                                            ("0.005", 1), ("1.2345E+3", 123450), ("", 0)])
def test_hundredths(text, expected):
    assert to_hundredths(text) == expected


def test_id_text_keeps_clean_digits():
    assert id_text("24000601.0") == "24000601"
    assert id_text(None) == ""


def test_rupees_display():
    assert rupees(28513949628) == "285,139,496.28"
    assert rupees(-29407) == "-294.07"
