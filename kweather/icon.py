"""Home-screen icon and web app manifest, written next to the page so it can be
added to a phone's home screen like an app."""
import json
import os

APP_NAME = "Edge Piece"
APP_TAGLINE = "Your Kalshi picks"
THEME = "#f6f5f2"
SIZES = (180, 192, 512)  # iPhone home screen, Android, Android splash
ASSETS = os.path.join(os.path.dirname(__file__), "assets")

# Dec 15 (her pick, "I like the pink"): Edge Piece, a mint jigsaw piece with a white arrow
# going up, on a pastel pink tile. The PNG icons are drawn once and kept in kweather/assets;
# the same drawing as SVG is used in the page header and as the browser tab icon.
_PIECE = ("M15 30H37A9 9 0 1 1 53 30H75V52A9 9 0 1 1 75 68V90H15V68A9 9 0 1 0 15 52Z")
LOGO_SVG = ("<svg viewBox='0 0 100 100' xmlns='http://www.w3.org/2000/svg' role='img' aria-label='Edge Piece'>"
            "<rect width='100' height='100' rx='22' fill='#F4C0D1'/>"
            "<g transform='translate(13.34 8.27) scale(.78)'>"
            f"<path d='{_PIECE}' fill='#5DCAA5'/>"
            "<polyline points='24,79 37,65 47,71 63,51' fill='none' stroke='#fff' stroke-width='6' "
            "stroke-linecap='round' stroke-linejoin='round'/>"
            "<polygon points='68,45 54,49 64,59' fill='#fff'/></g></svg>")


def icon_png(size):
    """The Edge Piece icon as PNG bytes (sizes in SIZES, and 32 for the browser tab)."""
    with open(os.path.join(ASSETS, f"icon-{size}.png"), "rb") as f:
        return f.read()


def manifest(start_url="./"):
    return {
        "name": APP_NAME,
        "short_name": APP_NAME,
        "start_url": start_url,
        "display": "standalone",
        "background_color": "#f6f5f2",
        "theme_color": THEME,
        "icons": [{"src": f"icon-{s}.png", "sizes": f"{s}x{s}", "type": "image/png"}
                  for s in SIZES],
    }


def head_tags():
    return ("<meta name='apple-mobile-web-app-capable' content='yes'>"
            "<meta name='mobile-web-app-capable' content='yes'>"
            f"<meta name='apple-mobile-web-app-title' content='{APP_NAME}'>"
            "<meta name='apple-mobile-web-app-status-bar-style' content='default'>"
            f"<meta name='application-name' content='{APP_NAME}'>"
            f"<meta name='theme-color' content='{THEME}'>"
            "<link rel='apple-touch-icon' sizes='180x180' href='icon-180.png'>"
            "<link rel='icon' type='image/svg+xml' href='icon.svg'>"
            "<link rel='icon' type='image/png' sizes='32x32' href='icon-32.png'>"
            "<link rel='icon' type='image/png' sizes='192x192' href='icon-192.png'>"
            "<link rel='manifest' href='manifest.webmanifest'>")


def write_icons(folder):
    """Writes the icons and the manifest into folder."""
    for s in SIZES + (32,):
        with open(os.path.join(folder, f"icon-{s}.png"), "wb") as f:
            f.write(icon_png(s))
    with open(os.path.join(folder, "icon.svg"), "w") as f:
        f.write(LOGO_SVG)
    with open(os.path.join(folder, "manifest.webmanifest"), "w") as f:
        json.dump(manifest(), f, indent=2)
