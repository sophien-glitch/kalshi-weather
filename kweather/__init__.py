"""Kalshi weather app: forecasts in, practice picks out. Read-only by design."""

VERSION = "0.1.0"
# Saved with every pick so a future model can be compared on the same days.
MODEL_VERSION = "anchored-blend-v4"  # v4 (Nov 28): per-station reading gap, learned day-before width, no weather bets under 20c
