"""Standalone administration entry point: ``streamlit run app.py``.

The routed deployment (``streamlit run public_app.py``) renders the same
dashboard through ``views/``. Authentication is checked before any data loads.
"""

from src.dashboard_app import render_dashboard


render_dashboard(public=False, standalone=True)
