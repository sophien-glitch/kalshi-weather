"""Kalshi weather app: forecasts in, practice picks out. Read-only by design."""

VERSION = "0.1.0"
# Saved with every pick so a future model can be compared on the same days.
MODEL_VERSION = "anchored-blend-v3"  # v3 (Nov 26): official-high gap, learned city bias, same-day ceiling
