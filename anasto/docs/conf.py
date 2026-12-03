import os


project = "Anasto"
copyright = "2026, Trino Software Foundation"
author = "Trino Software Foundation"
release = "0.1.0"

extensions = []
templates_path = []
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

html_theme = "sphinx_rtd_theme"
html_title = "Anasto"
html_baseurl = os.environ.get("ANASTO_DOCS_BASE_URL", "https://anasto.io/")
html_static_path = []
html_theme_options = {
    "navigation_depth": 2,
    "collapse_navigation": False,
}
