project = ".condo"
copyright = ""
extensions = ["myst_parser"]
exclude_patterns = ["_build", ".venv", "locales"]

html_theme = "furo"
html_title = ".condo"

html_static_path = ["_static"]
html_css_files = ["custom.css"]
templates_path = ["_templates"]

# ── i18n ─────────────────────────────────────────────────────────
language = "en"
locale_dirs = ["locales"]
gettext_compact = False
gettext_uuid = False

html_theme_options = {
    "light_css_variables": {
        "color-brand-primary": "#5b21b6",
        "color-brand-content": "#6d28d9",
        "color-admonition-background": "#f5f3ff",
        "color-background-primary": "#fafafa",
        "color-background-secondary": "#f0f0f0",
        "font-stack": "Noto Sans, Arial, sans-serif",
        "font-stack--monospace": "Noto Sans Mono, Consolas, monospace",
        "color-foreground-primary": "#1e1e1e",
        "color-foreground-secondary": "#5c5c5c",
        "color-sidebar-background": "#f0eef5",
        "color-sidebar-brand-text": "#5b21b6",
    },
    "dark_css_variables": {
        "color-brand-primary": "#a78bfa",
        "color-brand-content": "#c4b5fd",
        "color-admonition-background": "#1e1b2e",
        "color-background-primary": "#181820",
        "color-background-secondary": "#1e1e2a",
        "font-stack": "Noto Sans, Arial, sans-serif",
        "font-stack--monospace": "Noto Sans Mono, Consolas, monospace",
        "color-foreground-primary": "#d0d0d0",
        "color-foreground-secondary": "#a0a0a0",
        "color-sidebar-background": "#16161e",
        "color-sidebar-brand-text": "#a78bfa",
    },
    "sidebar_hide_name": False,
    "navigation_with_keys": True,
}

myst_enable_extensions = [
    "colon_fence",
    "deflist",
]

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}

html_sidebars = {
    "**": [
        "sidebar/brand.html",
        "sidebar/lang.html",
        "sidebar/search.html",
        "sidebar/scroll-start.html",
        "sidebar/navigation.html",
        "sidebar/scroll-end.html",
    ],
}
