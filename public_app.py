"""One deployment: public results at / and authenticated administration at /admin."""

import streamlit as st


st.set_page_config(page_title="Urnivo", page_icon="🗳️", layout="wide")
page = st.navigation([
    st.Page("views/results.py", title="Urnivo · Resultados", default=True),
    st.Page("views/projection.py", title="Urnivo · Concejales", url_path="proyeccion"),
    st.Page("views/admin.py", title="Urnivo · Administración", url_path="admin"),
], position="hidden")
page.run()
