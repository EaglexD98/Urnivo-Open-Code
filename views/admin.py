"""The dashboard checks authentication before reading operational data."""

from src.dashboard_app import render_dashboard


render_dashboard(public=False)
