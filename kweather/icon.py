"""Home-screen icon and web app manifest, written next to the page so it can be
added to a phone's home screen like an app. Pure Python, no image library."""
import json
import os
import struct
import zlib

APP_NAME = "Kalshi weather"
THEME = "#1d4e89"
SKY = (29, 78, 137)
SUN = (255, 196, 61)
SIZES = (180, 192, 512)  # iPhone home screen, Android, Android splash


def icon_png(size):
    """A yellow sun on a blue square, as PNG bytes."""
    cx = cy = size / 2
    r_sun, r_ray_in, r_ray_out = size * 0.2, size * 0.27, size * 0.36
    rows = []
    for y in range(size):
        row = bytearray([0])  # PNG filter: none
        for x in range(size):
            dx, dy = x + 0.5 - cx, y + 0.5 - cy
            d2 = dx * dx + dy * dy
            color = SKY
            if d2 <= r_sun * r_sun:
                color = SUN
            elif r_ray_in ** 2 <= d2 <= r_ray_out ** 2:
                # eight rays: inside a narrow wedge around each 45 degree line
                ax, ay = abs(dx), abs(dy)
                w = size * 0.035
                if ax <= w or ay <= w or abs(ax - ay) <= w * 1.41:
                    color = SUN
            row += bytes(color)
        rows.append(bytes(row))

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
            + chunk(b"IEND", b""))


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
            "<link rel='icon' type='image/png' sizes='192x192' href='icon-192.png'>"
            "<link rel='manifest' href='manifest.webmanifest'>")


def write_icons(folder):
    """Writes the icons (once) and the manifest into folder."""
    for s in SIZES:
        path = os.path.join(folder, f"icon-{s}.png")
        if not os.path.exists(path):
            with open(path, "wb") as f:
                f.write(icon_png(s))
    with open(os.path.join(folder, "manifest.webmanifest"), "w") as f:
        json.dump(manifest(), f, indent=2)
