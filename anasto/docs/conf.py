import os


project = "Anasto"
copyright = "2026, Anasto contributors"
author = "Anasto contributors"
release = "484-0.0.0"

extensions = ["myst_parser"]
templates_path = ["_templates"]
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store", "AGENTS.md"]

html_theme = "pydata_sphinx_theme"
html_title = "Anasto"
html_logo = "_static/images/jumbo.png"
html_favicon = "_static/images/favicon.png"
# CI may set ANASTO_DOCS_BASE_URL to the configured GitHub Pages URL.
# For local builds, use the repository's active project Pages URL.
html_baseurl = os.environ.get(
    "ANASTO_DOCS_BASE_URL", "https://anasto-io.github.io/anasto/"
)
html_static_path = ["_static"]
html_css_files = ["anasto.css"]
# Hide the generated view-source link without disabling any repository edit links.
html_show_sourcelink = False
html_theme_options = {
    "logo": {"text": "Anasto"},
    "show_nav_level": 2,
    "navigation_depth": 2,
    "collapse_navigation": False,
    "navbar_align": "left",
    "navbar_end": ["theme-switcher", "navbar-icon-links"],
    "navbar_persistent": ["search-button"],
    "icon_links": [
        {
            "name": "GitHub",
            "url": "https://github.com/anasto-io/anasto",
            "icon": "fa-brands fa-github",
        }
    ],
}
html_sidebars = {
    "documentation": ["documentation-nav.html"],
    "**": [],
}
html_context = {
    "default_mode": "auto",
}
