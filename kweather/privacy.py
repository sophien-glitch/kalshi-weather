"""Keeps Sophie's own Kalshi bets out of logs that other people can read.

The repo's GitHub Actions logs are public once the repo is public, so on GitHub the
update and the scorecard leave out anything from her account (counts, money, series,
tickers). The page, which sits behind sign-in, still shows all of it. Running on your
own computer prints everything as before; SHOW_MY_BETS_IN_LOG=1 prints it on GitHub too.
"""
import os

HIDDEN_LINE = "Your bets: on the page (kept out of the run log, which is public)"


def hide_my_bets():
    return (os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("SHOW_MY_BETS_IN_LOG") != "1")
