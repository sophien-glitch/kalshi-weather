# Kalshi weather app (version 1)

Every time it runs, this app reads Kalshi's daily high-temperature markets, pulls
over 100 weather forecasts for the same day, and works out the odds for every
temperature range. When the odds beat Kalshi's price by more than the fee, it
flags a pick with a plain-English reason and logs it as a **practice bet**. The
next morning it checks the official result and grades each practice bet.

It is read-only. It never signs in to Kalshi, has no place for a password or API
key, and has no code that can place a bet. You decide, and you place any real bet
yourself.

## What's inside

| File | What it does |
|---|---|
| `config.yaml` | Your settings: cities, how big a gap counts as a pick, practice stake, email |
| `run.py` | The one command you run |
| `kweather/sources/` | Fetches Kalshi prices, Open-Meteo ensemble forecasts, NWS forecasts and live readings |
| `kweather/model.py` | Turns the forecasts into odds for each temperature range |
| `kweather/flag.py` | Compares the odds with Kalshi's price after fees and picks the good ones |
| `kweather/settle.py` | Grades practice bets from Kalshi's official results |
| `kweather/digest.py` | Writes the phone-sized summary page, and the email when you turn it on |
| `kweather/storage.py` | Saves everything to `data/weather.db` so a better model can be tested on past days |
| `kweather/demo.py` | Made-up data so you can try the app with no internet |
| `tests/` | Checks for the parts that decide picks |

## Set it up (about 10 minutes, once)

You need a Mac with Python 3.10 or newer. Unzip the folder into your home folder
(not Desktop or Documents), so the scheduled runs later don't hit Mac privacy
prompts. Then open **Terminal** and paste these lines one at a time:

```
cd ~/kalshi-weather
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

If `python3` isn't found, install Python from python.org first. If anything here
gives an error, open Claude Code in the folder and paste the error.

## Try it on sample data first

```
python run.py demo --open
```

This runs three made-up days and opens a sample page in your browser. Everything on
it is fake, and it says so at the top. It shows what a normal morning looks like:
picks, the detail for every range, graded practice bets and the tracker.

## Check the live data

```
python run.py check
```

This contacts Kalshi, Open-Meteo and the National Weather Service once and saves
nothing. For each city it should show OK lines for Kalshi, three forecast
ensembles, the NWS forecast and live readings. It also prints:

- each temperature range with the whole degrees that win it, so you can compare
  with what Kalshi's site shows;
- whether the market's rules name the station in `config.yaml`.

Any line starting with `!!` needs a look. Copy the whole output into Claude Code and
ask it to fix that line. Version 1 was built from each service's documentation
and tested on sample data, so this first live check is where any small mismatch
shows up.

## Run it for real

```
python run.py --open
```

It prints a line per city (ranges, forecast highs, readings, picks), then opens
`output/today.html`. Once email is on (below), the same page reaches your phone.

What the page shows:

- **Picks**: city, day, Yes or No on a range, our odds against Kalshi's price, the
  expected gain per contract after fees, and why.
- **Close, but not picks**: the nearest misses and what held each back.
- **Every range**: our odds as a bar and Kalshi's price as a line, per city and day.
- **Practice tracker**: graded practice bets and the running result at your practice
  stake (10 contracts by default), after fees.
- **Do our odds come true?**: once results build up, how often ranges the app gave
  30 to 40% actually happened. When each row lands inside its band over a few
  weeks, the odds are worth trusting.

## Run it every 30 minutes on your Mac

Paste this once in Terminal:

```
(crontab -l 2>/dev/null; echo "*/30 * * * * cd $HOME/kalshi-weather && ./.venv/bin/python run.py >> data/log.txt 2>&1") | crontab -
```

It runs while your Mac is awake and writes a log to `data/log.txt`. To stop it,
run `crontab -e` and delete that line, or ask Claude Code: "Stop the kalshi-weather
schedule."

## Run it in the cloud instead

`.github/workflows/kalshi.yml` runs the app on GitHub every hour from 6 AM to
9 PM Eastern (7 AM to 10 PM in summer, because the schedule is set in UTC) and
publishes the page to Cloudflare Pages at `https://kalshi-weather.pages.dev`.
Add it to your phone's home screen from there and it opens like an app.

- The database lives in GitHub's Actions cache between runs. Once a week (Monday
  morning) a copy is also saved as a download on that run's page, kept 14 days.
- The **Run workflow** button on the Actions tab runs it now, with `check` first.
- It needs two repository secrets, `CLOUDFLARE_API_TOKEN` and
  `CLOUDFLARE_ACCOUNT_ID` (Settings, Secrets and variables, Actions). They are
  never written into any file here.
- Anyone who has the pages.dev address can open the page.
- If the Mac schedule above is also running, turn it off: the Mac and the cloud
  each keep their own database.
- The email isn't set up for the cloud runs yet.

## Turning on the email (later)

1. Make a Gmail app password: Google Account, Security, 2-Step Verification, App
   passwords. Copy the 16-character code.
2. In `config.yaml`, under `email`, set `enabled: true`, and set `to` and `from` to
   your address.
3. Keep the code on your Mac only. Add this line to `~/.zshrc`, then open a new
   Terminal window:
   `export KALSHI_WEATHER_EMAIL_PASSWORD="your-16-character-code"`

The password never goes in `config.yaml`. The app sends one email a day, on the
first run at or after 7 AM Eastern (change `send_at_hour_et` to move it).

## Changing settings

Everything lives in `config.yaml`:

- **Add a city**: set `enabled: true` on Miami, Austin or Denver, then run `check` to
  confirm the station matches the market's rules.
- **Pickier or looser picks**: `min_ev_cents` (default 5¢) and
  `min_contracts_available` (default 20).
- **Practice stake**: `paper_stake` (default 10 contracts).
- **Forecast running warm or cold for a city**: after a few weeks of results, set
  `bias_f` (for example `-1` if forecasts run a degree warm).

## Good to know

- Kalshi weather markets settle on the National Weather Service's daily climate
  report for one station, in local standard time all year. The app uses the same
  day boundaries.
- On the day itself, the app won't give odds to temperatures already beaten by a
  live reading.
- If a range's label and its strike fields ever disagree, the app goes with the
  label (what Kalshi shows people) and lists the mismatch at the bottom of the page.
- If a data source is down, the run carries on with the others and the page lists
  what it couldn't reach.
- Open-Meteo's forecasts are free for personal, non-commercial use.
- `python run.py report` prints the tracker in Terminal. `python run.py test`
  runs the built-in checks.

Nothing here is financial advice. It's a practice tool for finding out whether a
forecast edge is real before any money follows it.
