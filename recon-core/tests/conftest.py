import pytest

from recon_core.sources.revenue import EMSIS, OBR
from recon_core.testing.synthetic import Row, write_report


@pytest.fixture
def make_pair(tmp_path):
    """Write an OBR and an EMSIS file from Row lists and return their paths."""

    def _make(obr_rows: list[Row], emsis_rows: list[Row], **kwargs):
        obr = write_report(tmp_path / "obr.xlsx", OBR, obr_rows, **kwargs)
        emsis = write_report(tmp_path / "emsis.xlsx", EMSIS, emsis_rows, **kwargs)
        return obr, emsis

    return _make
