# Kalshi picks app: weather, sports and combos

Every time it runs, this app reads Kalshi's daily high-temperature markets, pulls
over 100 weather forecasts for the same day, and works out the odds for every
temperature range. When the odds beat Kalshi's price by more than the fee, it
flags a pick with a plain-English reason and logs it as a **practice bet**. The
next morning it checks the official result and grades each practice bet.

It is read-only. It has no code that can place, change or cancel a bet. You decide,
and you place any real bet yourself. It can grade the bets you place, either from a
file you add a line to, or (optional) from your Kalshi account using a **view-only**
API key that only reads your fills, settlements and waiting orders.

## What's inside

| File | What it does |
|---|---|
| `config.yaml` | Your settings: cities, how big a gap counts as a pick, practice stake, email |
| `run.py` | The one command you run |
| `kweather/sources/` | Fetches Kalshi prices, Open-Meteo ensemble forecasts, NOAA's NBM and HRRR, NWS forecasts (daily and hourly) and live readings |
| `kweather/model.py` | Turns the forecasts into odds for each temperature range |
| `kweather/flag.py` | Compares the odds with Kalshi's price after fees and picks the good ones |
| `kweather/settle.py` | Grades practice bets from Kalshi's official results |
| `bets.csv` | Your real bets, one line each (see "Logging your bets") |
| `kweather/bets.py` | Grades your real bets from Kalshi's results, after fees |
| `kweather/sources/kalshi_account.py` | Optional: reads your own fills, settlements and waiting orders with a view-only key |
| `kweather/kinds.py` | Sorts any market into weather, sports, combo or other |
| `kweather/sports.py` | Single games: Kalshi's price next to the sportsbooks' no-cut odds |
| `kweather/sources/odds.py` | Optional: sportsbook odds from the-odds-api.com |
| `kweather/props.py` | Player props: Kalshi's "N+ points" style markets next to the sportsbooks' lines |
| `kweather/sources/sgo.py` | Optional: player prop odds from sportsgameodds.com |
| `kweather/combos.py` | Combos: what the legs say a combo is worth, next to Kalshi's price |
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
- **Your open bets** and **Your finished bets**: every bet in your account, split by
  whether it's still running or already won, lost or sold. Each says in words what
  market it's on (the market's own question, or "Chicago high temperature"), what you
  bet, what you paid and when; the ones that matched an app pick are tagged.
- **App's record**: graded practice bets and the running result at your practice
  stake (10 contracts by default), after fees; which of them you bet with real money;
  and the picks still waiting, with how Kalshi's price has moved since each was logged
  and when each should be decided (read from Kalshi every run, `kweather/marks.py`).
- **Almost picks**: the nearest misses and what held each back, in plain words.
- **Temperature odds**: our odds as a bar and Kalshi's price as a line, per city and
  day, with the most likely range on the folded line and ✓ on any range you hold.
- **Do our odds come true?**: once results build up, how often ranges the app gave
  30 to 40% actually happened. When each row lands inside its band over a few
  weeks, the odds are worth trusting.

## Logging your bets

The page's **My bets** tab has **Open bets** (grouped by day) and **Finished bets**: each real bet,
won or lost, profit after fees, a running total, and how bets that followed the
app's picks did against your own calls. There are two ways to feed it. With a
view-only Kalshi key set, it reads your account and you type nothing. Without one,
it reads `bets.csv`.

### Reading bets from your Kalshi account (view-only key)

Set two secrets. In the cloud they're GitHub repository secrets (repo, **Settings**,
**Secrets and variables**, **Actions**, **New repository secret**), and the workflow
passes them to the app:

- `KALSHI_API_KEY_ID`: the key ID Kalshi shows for the key.
- `KALSHI_PRIVATE_KEY`: the whole private key file Kalshi gave you, from the
  `-----BEGIN` line to the `-----END` line.

On a Mac, add `export KALSHI_API_KEY_ID="..."` and
`export KALSHI_PRIVATE_KEY_FILE="$HOME/path/to/your-key.pem"` to `~/.zshrc`
instead. Never put either one in `config.yaml`, `bets.csv` or any file in the repo.

What the app does with the key:

- It only sends GET requests to `/portfolio/fills`, `/portfolio/settlements` and
  `/portfolio/orders` (your orders that haven't filled yet, read as a list),
  signed the way Kalshi's docs describe. Any other address is refused before a
  request is made. There is no code that places, changes or cancels an order; a
  built-in test fails if any appears.
- It never prints, logs or shows the key. If the key doesn't work, the page says
  so in plain words and the app falls back to `bets.csv`.
- It goes back `account_days` (120 by default, in `config.yaml`). Settled markets
  are graded from Kalshi's settlement record (payout minus cost minus fees);
  markets not settled yet show as waiting, from your fills.
- Orders that haven't filled yet show under "Orders waiting to fill": buy
  orders first, with what they'd cost if they fill and how far they are from
  today's price, and copies of the same order flagged. Sell orders on bets you
  hold are folded underneath. Change or cancel them in Kalshi.
- Kalshi moves older history to separate "historical" endpoints the app doesn't
  read yet, so very old bets may not appear.

### Logging bets by hand in bets.csv

After you place a bet, add one line to `bets.csv`. From your phone: open the repo
on github.com in your browser, tap `bets.csv`, tap the pencil, add the line, tap
**Commit changes**. The next run grades it. Set `edit_url` under `bets` in
`config.yaml` and the page gets a **Log a bet** button that opens the editor
directly.

```
day,city,range,side,price,contracts,fees,sold_price,ticker,note
11/20,New York,56-57,yes,31,10,,,,followed the app
11/20,Chicago,45 or above,no,72,5,0,,,limit order
11/19,NYC,48-49,yes,22,8,,35,,sold early
```

- **day**: the day the high temperature is for: `11/20` or `2026-11-20`.
- **city**: `New York` or `Chicago` (`NYC`, `NY`, `Chi` work too).
- **range**: as Kalshi shows it, typed simply: `56-57`, `57 or above`, `48 or below`.
- **side**: `yes` or `no`. **price**: cents you paid per contract (`31` = 31¢).
  **contracts**: how many.
- **fees** (optional): what Kalshi charged, in dollars. Blank means the app uses
  Kalshi's taker fee. Put `0` for a resting limit order that paid no fee.
- **sold_price** (optional): cents per contract if you sold the whole line before
  the result. It then counts as sold, not won or lost.
- **ticker** (optional): a market ticker like `KXHIGHNY-26NOV20-B56.5`, instead of
  day, city and range. It works for any Kalshi market, not only weather.
- **note** (optional): anything; it shows under the bet.

Several fills at different prices are separate lines. Lines starting with `#` are
ignored. A line the app can't read shows under **Couldn't read** on the page with
its line number and what to fix. `python run.py bets` grades the file right away
and prints it.

Optional: instead of typing, you can drop a CSV of your Kalshi history into the
folder and map its columns under `bets: kalshi_export` in `config.yaml`. The app
never guesses columns; until the names match the file's first line, it shows
what's missing and reads nothing.

### Does the bet history survive between cloud runs?

The bet results do, whichever way you use. `bets.csv` (or your account) is the
record, and every run re-grades everything from it, so nothing depends on the
saved database. The practice log and calibration history live in
`data/weather.db`, which the cloud keeps in GitHub's Actions cache. GitHub drops a
cache that isn't used for 7 days, so it lasts as long as the hourly runs keep
going; the weekly backup copy (kept 14 days) is the safety net.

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
1 AM Eastern, and every half hour from 7 to 11 PM when most games are on (an hour
later in summer, because the schedule is set in UTC). That's about 25 runs a day,
roughly 1,500 of a private repo's 2,000 free Actions minutes a month. It
publishes the page to Cloudflare Pages at `https://kalshi-weather.pages.dev`.
Add it to your phone's home screen from there and it opens like an app.

- **Live prices between runs.** While the page is open it asks
  `/api/prices` for Kalshi's current prices every minute and updates each pick's
  price and expected gain, and what each open bet would sell for. That route is
  `functions/api/prices.js`, a Cloudflare Pages Function published with the page.
  It reads Kalshi's public market data only: it sends no key, so it can't see your
  account or place a bet. Picks themselves still change only when a full run
  happens, because each full run uses GitHub Actions minutes on a private repo.
- **Live bets between runs.** While the page is open it also asks `/api/mybets`
  every minute for bets you placed since the last run, and shows them at the top
  of Open bets ("Placed since the last update"), with a "You bet this (just now)"
  mark on the matching pick. That route is `functions/api/mybets.js`. It signs
  GET requests to two read-only Kalshi routes (your fills and waiting orders) with
  the same view-only key, which each run copies into Cloudflare as an encrypted
  Pages secret (`python run.py pagesecrets`). It answers only visits Cloudflare
  Access has signed in: it checks Access's signed token against your Access team
  and app, which the run looks up with the Cloudflare token. If the token can't
  read Access settings, add the `CF_ACCESS_TEAM_DOMAIN` and `CF_ACCESS_AUD`
  repository secrets instead. Until one of those works, the key isn't copied and
  the page shows bets as of the last run, as before.
- **Nearby lines.** Kalshi gives every line its own market, so if you bet No on a
  player's 25+ and the app picks No on 20+, that pick says "You bet NO on 25+ for
  this player" instead of "You bet this".
  If the route can't reach Kalshi, the page says "Prices from" the last run.
- **New** marks picks you haven't seen on that phone yet (kept in the phone's
  browser for two weeks). Picks and open bets are grouped by the day they're about,
  today first. Game and player-prop bets take their day from the ticker
  (KXNBA3PT-26NOV21... is Nov 21), and a combo goes under its last leg's day.
- Tap any section, sub-heading or day to fold it away, and tap again to open it.
  The phone remembers what you folded. "Fold all days" folds every day in that
  section, and a tab or link always opens what it points to.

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

## Sports and combos

Both are read-only and practice-tracked, the same as weather.

**Be clear about the limits.** The app has no sports model of its own. For single
games it compares Kalshi's price with what the big sportsbooks' odds say, once
their cut is taken out. Those books are about the best public guess there is, so
a gap is only worth a look when it's bigger than Kalshi's fee, and gaps that big
are rare and close fast. Expect few sports picks, and treat the practice tracker
as the judge: if they don't win money on paper over a few weeks, there's no edge.

Combos usually cost more than their legs say they're worth. The page shows that
markup (for example "Kalshi charges about 1.3× what the legs say"). Combos with
legs from the same game are shown but never made picks, because those legs move
together. If you log a combo you bought, the page shows what its legs say it's
worth now.

**Sportsbook odds need a free key** (sports picks are off without one; Kalshi's
game prices are still saved):

1. Sign up for the free plan at the-odds-api.com. The key comes by email.
2. On GitHub, open the repository, then **Settings → Secrets and variables →
   Actions → New repository secret**. Name it `ODDS_API_KEY` and paste the key.

Four leagues are on by default: NFL, NBA, college football and college
basketball. Each pick names both teams and the start time, so the game is easy
to find on Kalshi.

The free plan gives 500 credits a month, one per league fetch. The app asks
for NFL and NBA odds at most every 6 hours and for the college leagues every 12,
and only when Kalshi has games coming up: at most about 360 credits a month for
all four. Adding a league or asking more often can run past the free plan (a
check in the tests catches that). Turn leagues on or off under `sports:` in
`config.yaml`. The key goes in a request header, never in a web address, and is
never printed or saved.

## Player props

Kalshi also sells player markets, like "Marcus Hale: 25+ points" or "250+
passing yards". The app compares them the same way as single games: no player
model of its own, just Kalshi's price next to what the sportsbooks' over/under
odds say once their cut is taken out. It covers NBA points, rebounds, assists
and threes, and NFL passing, rushing and receiving yards and receptions.

Each prop names the player's team and the game, for example "Marcus Hale (New
York) 25+ points, Atlanta at New York, Sat 7:20 PM ET". On Kalshi it's listed as
"Marcus Hale: 25+" under that game.

When a sportsbook offers the exact same line (Kalshi's "25+" is an over/under at
24.5), the app uses it directly. For nearby rungs ("20+" or "30+" when the books
only offer 24.5) it stretches the books' line into an estimate, and the pick
says so. Estimates are rougher, so they need a bigger gap (8¢, under `props:` in
`config.yaml`) and only reach rungs close to the books' line. The app only uses
lines that at least two real sportsbooks list (the odds site's own consensus line
can be a placeholder), never stretches from lines under 2.5 (a bench player's
0.5 assists is too lumpy to guess from), and drops any estimate more than 25
points away from Kalshi's price. Kalshi has no
college player props, so those are NBA and NFL only. Sportsbook prop lines also move fast
on injury and minutes news, which the app now checks itself (below). Picks are
practice bets, tracked like the others; nothing is ever bought.

### Recent games and injury news (free, no key)

Each prop is also checked against how the player has actually played:

- **Recent games.** Box scores come from ESPN's public data (NBA.com's own feeds
  refuse GitHub's computers). Each finished game is saved once, so after the
  first few runs fill in the past weeks (40 box scores a run), the app only adds
  last night's games. A prop like "2+ assists" is checked against the player's
  last 12 games: how often they got there, smoothed with a simple count model so
  one odd night doesn't swing it. The pick says it, e.g. "Last 12 games: 2+ in 3
  of 12, averaging 1.1 in 17 minutes."
- **How it's blended.** When the books have Kalshi's exact line, they still count
  most (85%, recent games 15%). When a nearby book line is stretched, it's half
  and half. When no sportsbook lists the player at all (common for bench
  players), recent games are blended with Kalshi's own price (60/40), never priced
  more than 25 points away from Kalshi, and need the bigger 8¢ gap. NBA players
  averaging under 12 minutes are skipped there.
- **Injuries.** NBA: the league's official injury report (a new PDF every 15
  minutes on game days), plus ESPN's list for minutes-limit notes. NFL: ESPN's
  injury list (Out, Doubtful, Questionable, IR). Players listed Out or Doubtful
  are skipped. Questionable, on a minutes limit, or just back from missing 2 of
  the team's last 3 games: the pick needs 4¢ more and says why.
- **Key teammates out.** A teammate who plays big minutes (NBA), or a receiver or
  back with a real share of targets or carries (NFL), being out can mean more
  chances for everyone else. When the app has enough games without that
  teammate (3 NBA, 2 NFL), it measures how the player did without them; with
  fewer, an NBA player gets a share of the teammate's usual numbers. If neither
  works, it's named on the pick and an "under" needs 3¢ more, as before.

### Tonight's game (free, no key)

Recent games say what a player usually does. These say what's different tonight
(`kweather/context.py`):

- **Blowout risk.** ESPN's point spread. NBA starters (28+ minutes) on either
  side lose up to 8% when one team is favored by 10 or more. NFL: a 7+ point
  underdog throws more and runs less, the favorite the other way round.
- **Game total.** ESPN's over/under against the team's recent scoring (NBA):
  a high-scoring game lifts points and threes most, rebounds least. At most 8%.
- **Rest.** Second night of back-to-back games: about 5% off points and assists
  for players over 30 minutes, 2% for 24 to 30.
- **NFL weather.** Open-Meteo at the stadium for outdoor games: 10+ mph wind,
  rain, snow and sub-30°F cold cut passing and catches; snow and strong wind
  help rushing a little.
- **Middle game, not average.** Recent-games curves for points and yards are
  centered on the typical game, since a few huge nights lift the average and
  would tilt picks toward overs.

The app's own estimates use these directly. Sportsbook lines already include
them, so a pick based on a sportsbook line gets a note, and a bet the factors
work against needs 2¢ more. A teammate ruled out after the sportsbook odds were
read is the exception: that moves the books' chance too, by at most 8 points.

### Closing price check

On the "Is the app working?" tab, player props are graded by kind (sportsbook
line, stretched line, recent games only): how often Kalshi's price moved toward
the pick between when it was picked and the app's last look before the game
started. It needs a few dozen picks of a kind, far fewer than wins and losses.
The app checks hourly, so its last look can be up to an hour before the start.

All settings are under `props: stats:` in `config.yaml`; `enabled: false` turns
it off. The run log prints a line per league with games saved, players listed
and how many props were skipped or flagged.

**Player props need a free key from SportsGameOdds** (props are off without
one):

1. Sign up for the free plan at sportsgameodds.com. Their sign-up asks for a
   card, but the free plan isn't charged. The key comes by email.
2. On GitHub, open the repository, then **Settings → Secrets and variables →
   Actions → New repository secret**. Name it `SPORTSGAMEODDS_API_KEY` and paste
   the key.

The free plan counts one "object" per game fetched, 2,500 a month. The app asks
at most every 8 hours per league, only for games in the next 30 hours, and only
when Kalshi has games coming up: about 900 a month for NBA and a few hundred for
NFL. Turn leagues on or off under `props:` in `config.yaml`. The key goes in a
request header, never in a web address, and is never printed or saved.

## How picks are laid out

A pick you already hold shows a green "✓ You bet this" with how many contracts
and what you paid. One you've sold or that has settled says so in grey, and if
you bet the opposite side it says "You bet the other side". These come from
your Kalshi account (or bets.csv), which the app reads once an hour, so a bet
placed a minute ago shows up on the next run.


Picks the app gives at least a 50% chance come first, under "Better than
even", most likely first. Picks under 50% are listed apart, under "Long shots":
they lose more often than they win, but cost less than their chance, so they
should come out ahead over many bets. Expect losing streaks with those. The cut
is `picks: long_shot_below` in `config.yaml`.

Under the picks, "How the app's picks have done" is the app's own record on its
practice bets: overall, by kind, and by the chance it gave (under 30%, 30 to
49%, 50 to 79%, 80% or more). Weather picks settle the morning after, games once
they end. Give it a few weeks before trusting any row.

## Likely, small-gain bets

Below the picks, the page lists bets the app gives at least an 80% chance that
still come out ahead after Kalshi's fee, just by less than a pick. The table
shows the chance, the price and the expected gain on $10. They pay little, and
one loss can wipe out several wins, so keep them small. The app never trusts its
own odds above 97% for these, since a "sure thing" at 98¢ leaves no room for a
surprise. They're tracked as practice bets in their own row of the tracker, so
you can see whether they actually pay. Settings are under `picks: likely:`.

## Open bets: sell or hold

The "Your open bets" table lists each bet you still hold, what you paid, what
Kalshi would pay you to sell it now (after the fee), and the gain or loss if you
sold. When the app can price that bet itself (weather, single NBA or NFL games,
and player props), it adds a call:

- **Hold**: the bet is worth more than Kalshi pays to sell it. Anything Kalshi's
  buyers already pay 85¢ or more for says Hold (`bets: near_sure`), because
  holding to the end pays the rest of the dollar and the app's own number is
  usually a pre-game or morning one that hasn't seen the score.
- **Sell**: Kalshi pays at least 3¢ a contract more than the app thinks the bet
  is worth (`bets: sell_margin_cents`), and the app is within 20 points of
  Kalshi (`bets: max_gap`). A bigger gap usually means the app is missing live
  news, so it says Either way and goes by Kalshi instead.
- **Either way**: no real difference.
- **Take profit**: you're up at least 40% after the fee, Kalshi's buyers pay
  between 30¢ and 85¢ (it could still swing), and the app sees no real reason
  to hold (`bets: take_profit`). Selling then locks in most of the gain for the
  small cost of the fee and the buyer's discount.

Each open bet also shows a **break-even** price: the lowest price you can sell
at and still come out ahead once Kalshi's fees on the buy and the sell are paid.
It uses the fee you actually paid when your account shows it (a limit order
that rested is often free). Selling a penny above what you paid usually loses
money.

## Thin markets

A pick gets a "Thin market" warning when nobody is buying that side right now,
when the buy and sell prices are more than 5¢ apart, or when fewer than 100
contracts have traded (`picks: thin`). You could buy it, but you might not be
able to sell it early at a fair price. Use a limit order at your own price, or
skip it.

## Tennis comeback test (practice only)

When a tennis player who was priced at 60% or more before the match loses the
first set, the app logs a pretend bet on them at that moment and grades it when
Kalshi settles the match (`tennis` in config.yaml). These never show as picks
and stay out of the main record; they have their own small table under the
App's record. Live set scores come from ESPN's public scoreboard. The app looks
about once an hour (every half hour in the evening) and a set often takes 30 to
60 minutes, so it catches only some of these moments.

## Long-shot No test and tennis ratings check (practice only)

Two more pretend-bet tests, each with its own small table under "Is the app
working?". Neither ever shows as a pick, counts in the main record, or bets.

- **Long-shot No** (`long_shot_no`): from 4 to 8 PM local the day before, when a
  temperature range for the next day costs 1 to 4¢ Yes, log a 10-contract No.
  Traders report these win about 99 times in 100 for about 1¢ each; others found
  single losses wiping out weeks of gains. This shows which is true here.
- **Tennis ratings** (`tennis.elo`): Tennis Abstract's free player ratings (half
  overall, half the court's surface), read once a day. Before a match, when they
  give a player at least 15 points more than Kalshi's price, log a pretend bet.
  The ratings miss injuries and news, so a gap is something to look into.

## Second opinions on games

These never change a game's chance (the sportsbooks' line). They only ask for a
bigger edge before backing a team, and say why on the pick. Smaller bets have to
clear the same extra edge.

- **NHL back-to-backs** (`rest` under NHL): a team that played last night, against
  one that didn't, needs 2¢ more edge (3¢ if last night was in another city).
  Since 2005 those teams have won about 45% of games against 51% after a day off.
  Schedule from NHL.com, free.
- **College games** (`espn` under each college league): when ESPN's own model
  (FPI/BPI) gives the team at least 10 points less than the books do, the pick
  needs 3¢ more edge. ESPN's model alone hasn't beaten the books, so it's only a
  check. ESPN sometimes leaves a game's prediction blank; then nothing changes.
- **Combos you build:** 2-leg combos across different games are listed first, and
  3-leg ones need 12¢ of edge instead of 8¢ (`combos.build.bar_cents_by_legs`): a
  study of Kalshi's own trades found combos marked up more the more legs they have.
- **Game closing price check:** once the closing price check for player props is
  in the app too, game picks get the same check (did Kalshi's price move toward
  the pick before the start?).

## Is it beating Kalshi?

The App's record section compares every practice pick with Kalshi's price when
it was picked (did it win more often than that price said?) and with Kalshi's
price the last time the app looked before the close (did the price move toward
the pick?). A type of pick (weather, games, props) that is losing on both counts
is marked "Not beating Kalshi", and its picks are tucked away under each day
(`picks: hide_weak_types`). `python run.py review` prints the same check.

Picks under 10¢ are skipped (`picks: min_price_cents`): a study of over 300,000
Kalshi contracts found ones that cheap lose most of their stake on average.

Combos and markets the app doesn't cover say "Can't judge". Below that, "Closed:
sold or settled" shows profit today and over the last 7 days, and each closed
bet's result. The app only reads your account; selling is always yours to do on
Kalshi.

## How the weather chance is worked out (v2, v3, v4)

The first week showed the app ran 3-4°F too cold and far too sure of itself,
while Kalshi's own prices were much closer. So since v2:

1. **The middle** of the forecast is a weighted average of NOAA's National Blend
   of Models (NBM), the official NWS forecast, the HRRR and the big ensembles
   (`forecast.anchor.weights`). The ensembles keep their shape but are slid to
   that middle.
2. **On the day**, the final high is whichever is warmer: the best reading so far
   (plus half a degree) or the warmest these forecasts still expect.
3. **Never too sure:** the spread is at least `forecast.min_spread_f` (wider the
   day before, narrower late in the day), and 15% of the chance sits in wide
   tails, because 4°F misses happen.
4. **Blended with Kalshi:** the chance used for picks is 30% the forecast's and
   70% Kalshi's own price (`blend.app_weight`). A weather pick therefore only
   shows when the forecast disagrees with Kalshi by a lot, and the card says
   both numbers. Expect far fewer weather picks.

### Since v3 (Nov 26)

5. **Official high vs hourly readings** (`forecast.official_high`): the official
   high comes from the station's continuous readings, so on the day it usually
   lands about 1°F above the best hourly reading (same 39% of the time, +1°F 52%,
   +2°F 7% in one 204-day backtest), and never below the 6-hour maximum in the
   hourly reports' remarks. That replaces the flat half-degree bump.
6. **Each city's lean** (`forecast.learn_bias`): the average of the last 30 days'
   misses (official high minus the forecast the evening before), pulled toward 0
   with few days, at most 4°F, off until 3 settled days (7 before v4). Shown under "Weather checks".
7. **Same-day ceiling** (`forecast.ceiling`): from past days, how far above the
   best reading so far each city's high ended up at this hour. Mixed in once 15
   past days back it, with at most half the say.
8. **Rules check:** every run reads Kalshi's rules for each city and warns on the
   page if they name a source other than the NWS climate report, don't name the
   station the app reads, or changed in the last 3 days. Two backtests say Kalshi
   moved daily highs to The Weather Company in August 2026; Kalshi's help page
   still says NWS. This check will show which.

### Since v4 (Nov 28)

A study of every settled weather market so far (210 markets, 5 cities) found
Kalshi's price closer to the truth than the app at every size of disagreement,
and the app's day-before picks losing money. Three reasons, three fixes:

9. **Readings vs official high, per station** (`forecast.official_high.learn`):
   the +1°F gap in 5 is for stations that report once an hour (New York). Chicago,
   Miami, Austin and Denver report about every 5 minutes, and there the official
   high matched the best reading or came in 1°F under it, never above. Each station
   now learns its own gap from its last 60 settled days, starting from the default
   for its kind (`vs_hourly` or `vs_five_minute`).
10. **Each city's typical miss** (`forecast.learn_spread`): the day-before spread
    was 2.8°F for every city; the app's own misses ran 1.4-2.0°F. Too wide made
    cheap long shots look like bargains (they won 8%). Each city's day-before
    width is now learned from those misses, pulled toward 2°F with few days, never
    under 1.2°F.
11. **No weather bets under 20¢** (`picks.weather_min_price_cents`).

Replayed on the saved prices (first time each market would have been a pick,
10 contracts each): the old rules made 65 picks, won 35%, -$16.40; the v4 rules
make 47, won 47%, +$24.59. That's 7 days of data, so it's a direction, not proof.
The same-day 5-minute fix couldn't be replayed and isn't in those numbers.
`tools/weather_backtest.py` reruns it on the saved database.

`python run.py review` (or a manual run with "scorecard only" ticked) prints how
each source has done, and which blend of app and Kalshi would have been most
accurate. Change `blend.app_weight` once a few weeks of results say so.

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
- `python run.py report` prints the practice tracker and your bets in Terminal. `python run.py test`
  runs the built-in checks.

Nothing here is financial advice. It's a practice tool for finding out whether a
forecast edge is real before any money follows it.
