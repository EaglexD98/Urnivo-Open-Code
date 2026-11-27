"""Every test uses its own administrative store; never touch shared election state."""
import pytest


@pytest.fixture(autouse=True)
def isolated_admin_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("URNIVO_ADMIN_STORE_PATH", str(tmp_path / "isolated-admin-state.json"))


@pytest.fixture(autouse=True)
def isolated_kobo_fallback():
    """The last good Kobo download is shared process-wide; keep tests independent."""
    from src.dashboard_data import clear_retained_kobo_results

    clear_retained_kobo_results()
    yield
    clear_retained_kobo_results()
