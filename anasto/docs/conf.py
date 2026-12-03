import os


project = "Anasto"
copyright = "2026, Anasto contributors"
author = "Anasto contributors"
release = "0.1.0"

extensions = []
templates_path = []
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

html_theme = "sphinx_rtd_theme"
html_title = "Anasto"
# CI may set ANASTO_DOCS_BASE_URL to the configured GitHub Pages URL.
# For local builds, use the repository's active project Pages URL.
html_baseurl = os.environ.get(
    "ANASTO_DOCS_BASE_URL", "https://anasto-io.github.io/anasto/"
)
html_static_path = []
html_theme_options = {
    "navigation_depth": 2,
    "collapse_navigation": False,
}
