"""Render untrusted field/catalog values as literal text inside Streamlit Markdown."""

import re

import pandas as pd


# CommonMark treats a backslash before any ASCII punctuation as a literal
# character. Escape everything that can start links, images, emphasis, code,
# headings, lists, tables, HTML/entities, LaTeX ($) or Streamlit directives (:).
_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~$:&=\"'^%@])")
_LINE_BREAKS = re.compile(r"[\r\n  ]+")


def md_text(value: object) -> str:
    """Return ``value`` escaped so that st.markdown/st.write/st.caption show it verbatim."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    text = _LINE_BREAKS.sub(" ", str(value))
    return _SPECIAL.sub(r"\\\1", text)
