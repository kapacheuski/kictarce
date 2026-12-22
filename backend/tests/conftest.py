import pytest


@pytest.fixture(autouse=True)
def _no_stock_3d_downloads(monkeypatch, tmp_path):
    """Tests never download stock KiCad 3D models unless they opt in."""
    monkeypatch.setenv("KICTARCE_STOCK_3D_URL", "off")
    monkeypatch.setenv("KICTARCE_STOCK_3D_CACHE", str(tmp_path / "stock-3d-cache"))
