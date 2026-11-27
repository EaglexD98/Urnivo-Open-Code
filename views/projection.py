"""Separate public page for the hypothetical council projection."""

from src.dashboard_app import render_dashboard


render_dashboard(public=True, projection=True)
