"""Reflect's "This week's changes" (Dec 17, her yes): what went live, newest first, from the
release notes. One short line each, in plain words, with a tag for the kind of change. Add a
line here at each go-live, the same day the release notes get theirs.

Tags: Rule (how picks or kinds are judged), Moved (a kind moved on or off Bet now), Test (a new
practice test), Fix (something that was wrong), Look (how the page shows things), New
(something the app didn't do before).
"""

CHANGES = [
    ("2027-01-01", "Fix", "Small-gain NBA points Yes cards on Bet now say 1 share while that kind isn't Ahead on "
     "Record, the same rule as picks with a bigger gain, and get the Small gain tag. Before, they said 2. Which picks show doesn't change."),
    ("2027-01-01", "Look", "Bet now's line counts again when a card leaves before the next update: its game started or "
     "it moved past its Max price. How this works now says plainly that small-gain picks show 8 at a time."),
    ("2026-12-31", "Look", "Bet now's line under the day names every card: the 8 likeliest small-gain picks, plus every "
     "pick with a bigger gain, which isn't part of the 8. Before, it said Showing the 8 likeliest over 9 cards."),
    ("2026-12-31", "Fix", "When Open-Meteo says its daily limit is used up, the rest of that update stops asking it. "
     "Before, it retried every city, and two updates on Dec 29 took 12 and 15 minutes. Picks don't change."),
    ("2026-12-28", "Fix", "A Watchlist pick that later shows on Bet now counts from then, at Kalshi's price then, like "
     "every other practice pick. Before, it kept its first Watchlist price."),
    ("2026-12-28", "Look", "Picks: Skipped is now Missed and holds only Bet now picks plus orders that didn't fill. Each "
     "card gives the reason the app saved and says Don't buy now. Record says You didn't bet."),
    ("2026-12-28", "Look", "Game day: a Watchlist pick stays until its game ends, with one line on what moved and when, "
     "and a started game with no score yet reads Waiting for score, not Not started."),
    ("2026-12-28", "New", "Bet now is real-money picks only, and each card shows a Max price: the most to pay and still "
     "gain at least 1.1¢ a share after Kalshi's fee (92¢ at most). A card whose price moves past it dims in place."),
    ("2026-12-28", "New", "Game day has a Watchlist / Practice section below your bets for the small picks that left Bet "
     "now, followed live and kept apart from your bets, counts and totals. It stays open once you open it."),
    ("2026-12-28", "New", "Pick rules frozen for 3 weeks, and a practice test on Record: buy now vs post 2¢ lower, "
     "verdict Jan 17."),
    ("2026-12-28", "Fix", "Game times: a game no longer reads Started a day early. Player markets take the start of the "
     "game on their own date, bets on a twin listing use its twin's start, and NBA starts saved on the wrong night were corrected."),
    ("2026-12-27", "Look", "Picks, How this works: one list of the practice-only kinds, a row each with Record's name "
     "and label, then the rules that count somewhere else. Record's 40 to 60¢ row is now Props bet No at 40 to 60¢."),
    ("2026-12-27", "New", "A tab check on every update: if Picks or Reflect say something different from Record about "
     "a practice-only kind, the update isn't published and the last good page stays up."),
    ("2026-12-27", "Look", "Reflect: what went live today and yesterday, open, and the five days before under their own "
     "heading."),
    ("2026-12-27", "Look", "Clearer wording: thin markets say no shares have traded yet, Skipped names Kalshi's fee and "
     "the cost with it, dollar amounts over $1,000 have a comma, and My bets' link reads Every finished bet is on Record."),
    ("2026-12-27", "New", "During live basketball games, each player's minutes and fouls so far are now saved "
     "with the app's in-game numbers, for a later practice test. Nothing on the page or Bet now changes."),
    ("2026-12-27", "Fix", "My bets: NHL bets say how long before or after the start you bought, and the score "
     "then when found. The app had no NHL start times, so it now takes each game's start from ESPN."),
    ("2026-12-27", "Look", "My bets shows the score at the moment you bought, for bets bought during a game, from "
     "ESPN's play list. Bets bought before the start, or with no score found, show no score line."),
    ("2026-12-27", "Fix", "The waiting-order test and hourly weather count evening games and late hours on their "
     "own day. Before, anything after 7 PM Eastern counted on the next day, so the dates ran a day late."),
    ("2026-12-27", "New", "A small locked copy of your results (picks, results, your bets and the tests) is saved "
     "in your GitHub every Monday and kept 90 days, beside the full weekly backup."),
    ("2026-12-27", "Look", "Record: under App picks you bet, two lines split bets bought within 3¢ of the app's price "
     "from those bought further off. The App picks total doesn't change."),
    ("2026-12-27", "Look", "Yes player picks show both of Kalshi's versions, standard and injury-protected, with the "
     "protected price flagged when it's over your pay-up-to limit. No picks stay as they are."),
    ("2026-12-27", "Look", "My bets says when you first bought each bet and how long before or after the game "
     "started."),
    ("2026-12-27", "Fix", "My bets in Chrome: bet names no longer break one letter to a line."),
    ("2026-12-27", "Moved", "Novig is no longer read. Since it was added it never saved a single line, so nothing is lost."),
    ("2026-12-27", "Fix", "Waiting-order test: a waiting order no longer pays a fee Kalshi doesn't charge. Kalshi "
     "charges no fee on a posted order for player props, so the test now counts none there."),
    ("2026-12-26", "Test", "NBA and NFL game spreads and totals at Kalshi's real price, from Dec 28: every game, "
     "1 share on the side the sportsbooks favor, each kind judged on its own, with the picks 5¢ or more "
     "ahead shown apart. NFL is saved the same way but won't reach 100 this season. Bet now doesn't change."),
    ("2026-12-26", "New", "Same-game combos: the app saves each leg and its price when it first checks a combo, so "
     "they can be graded leg by leg after Kalshi stops listing them."),
    ("2026-12-26", "Fix", "Open bets show their sell price again. Since a Dec 26 update the app looked each market "
     "up twice and kept the copy without prices."),
    ("2026-12-26", "Fix", "Bet now shows its cards again when more than 8 picks pass. Since Dec 25 the \"more "
     "passed\" note above the list hid the whole day, so the button said 10 and the list said nothing to bet."),
    ("2026-12-26", "Rule", "An NBA or NFL No pick whose sportsbook odds were read before a key teammate was ruled "
     "out moves to Skipped and practice, with the teammate's name. It comes back after the next odds read if "
     "it still passes."),
    ("2026-12-26", "Fix", "Your 71 oldest bets count again: Kalshi moved their trades to its archive, and the app "
     "now reads the archive too, each trade once."),
    ("2026-12-26", "Look", "A pick priced from recent games now says \"No sportsbook line close to this one yet\" "
     "instead of saying no sportsbook lists the player."),
    ("2026-12-26", "Look", "Practice is described the same way everywhere on Record, its tests and Bet now's kinds: 1 "
     "share at Kalshi's real price, after fees. A check keeps the older wording from coming back."),
    ("2026-12-26", "Fix", "A bet keeps its result once it has settled. On Dec 26 Kalshi's account data stopped "
     "listing the payouts for 22 of your Nov 3 to 4 bets, so they read as open and left your totals. "
     "They count again, graded by how each market ended."),
    ("2026-12-25", "Rule", "Women's college basketball, college football and NHL winners are judged as one kind: "
     "19 picks between them, so a verdict around March instead of 2027. Record's \"Not enough coming in\" "
     "heading now reads \"Not on pace for a verdict\"."),
    ("2026-12-25", "Test", "Kalshi combos at their real price: every combo the app priced, scored at Kalshi's Yes "
     "price when first checked, 1 share after the fee, each game once a day. Verdict Jan 8."),
    ("2026-12-25", "Rule", "Bet now shows the 8 likeliest small-gain picks you can bet, counted after practice "
     "picks and ones you hold drop out, and says how many more passed. Before, practice picks filled most "
     "of the 8."),
    ("2026-12-25", "Rule", "NBA rebounds Yes shows on Bet now only at 86 to 92¢. Under 86¢ it lost: 117 picks, "
     "−$1.23 at 1 share after fees over Dec 5 to 24. Those picks get their own practice row."),
    ("2026-12-25", "Rule", "NBA rebounds Yes goes back on Bet now at 1 share: in practice it won 370 of 424 over the "
     "last 3 weeks, +$5.27 at 1 share after fees. On days whose first NBA game starts before 2 PM, the app also "
     "reads the sportsbook odds at 9 AM, so morning games get fresh odds."),
    ("2026-12-25", "Test", "The Polymarket second opinion runs to Jan 8 and is judged on the check close to "
     "tip-off, the only split that came out ahead by Dec 25."),
    ("2026-12-25", "Fix", "Record names each row's real span: a row whose picks start after its span would begin "
     "says Since and the day, and test cards say which picks they count. A kind more than 6 months from 100 "
     "picks says so instead of a date with no year."),
    ("2026-12-24", "New", "Record shows kinds that no longer take new practice picks under their own heading, Stopped: no new picks, "
     "with the day each stopped. Two new practice tests start, both with a verdict Jan 14: weather where 50+ "
     "shares are on offer, and NBA Yes props with 4+ sportsbooks. Each shows Nov 20 to Dec 23 as what it checks."),
    ("2026-12-24", "Rule", "No props priced 40 to 60¢ stop logging new practice picks: they lost in every split "
     "checked since Nov 20 (−$22.37 on 384 at 1 share after fees). Props whose last games point the other way "
     "stop after their opposite-side test ends Jan 7. New picks also save Kalshi's price to sell, so the gap "
     "between the buy and sell price can be checked for player props."),
    ("2026-12-24", "Fix", "A bet Kalshi paid out at a set price, like a player prop it couldn't grade, says Set "
     "price and what Kalshi paid instead of Won. A test's verdict says No change when both of its sides lost "
     "after fees, and Waits for your word only when something came out ahead."),
    ("2026-12-24", "Rule", "Sportsbook game odds keep to a monthly pace, so the free plan's 500 credits last the "
     "month: when ahead of pace, practice-only game winners and the Pinnacle check wait and the leagues that can "
     "show on Bet now go first. When the credits are used up, the note says so and when they come back, instead "
     "of saying the key was refused."),
    ("2026-12-23", "Fix", "Game day: a bet that has nothing to show yet, like a player's bet before tip-off, opens "
     "to a line saying when its stats or price will show, instead of an empty space."),
    ("2026-12-23", "Rule", "NBA points No picks with the player's team away are practice only: since Nov 20 they won "
     "115 of 164 when the app expected 126, while home games were about even. They keep counting on Record "
     "under their own name."),
    ("2026-12-23", "Fix", "A bet that hasn't settled goes by its game's date, so Reflect no longer counts a bet on "
     "tonight's game as last night's. An NBA No pick shown 12+ hours early stays in that group even when its kind "
     "is practice only, so NBA threes No's practice row counts the same picks its Bet now row did."),
    ("2026-12-23", "Test", "Hourly weather at real prices also splits its hours by the gap between Kalshi's buy and "
     "sell price, 2¢ or less and 3¢ or more, each with its own verdict on Jan 4."),
    ("2026-12-22", "Fix", "Temperature odds labels each city card by its own day, so after midnight Denver's "
     "Monday card no longer also says Today. A test whose verdict date has passed says its verdict, like "
     "Cut picks: stays cut, and Pinnacle check: keeps collecting."),
    ("2026-12-22", "Rule", "NBA threes No moves to practice only: after 103 Bet now picks over 3 weeks it was $0.42 "
     "behind after fees. It keeps counting on Record and can come back once it's ahead and you say so."),
    ("2026-12-21", "Fix", "An order that didn't fill leaves You have when its game starts and shows on Skipped under "
                          "Orders that didn't fill until the end of that game day. A note above a list stays at two "
                          "lines or the build fails."),
    ("2026-12-21", "Rule", "A kind far behind is judged early: from 30 finished picks, once it's 2.5 times its normal "
                           "swing behind the prices it paid. NBA points Yes picks close to the player's average are "
                           "practice only from today, and keep counting on their own Record card."),
    ("2026-12-21", "Rule", "NFL receptions No and passing yards No join NFL yards No as one kind, NFL yards and catches "
                           "No, for the verdict; they stay at 1 share. NFL rushing, receiving and passing yards Yes count "
                           "as one kind, NFL yards Yes, which stays practice only."),
    ("2026-12-21", "Test", "Hourly weather at real prices gets its verdict at 2 weeks, Jan 4. The card for picks kept "
                           "after the game starts leads with dollars like the other test cards."),
    ("2026-12-21", "Look", "Record leads with dollars: each kind and test shows its total at 1 share after the fee, with "
                           "cents a share small under it, and How it went lately adds cents a share under each total. "
                           "Group headings are one short line, and the 93¢+ kind sits under On pace for a verdict."),
    ("2026-12-21", "Test", "Hourly weather shows its real-price rows first, with the older rows kept below them, and its "
                           "verdict moves to Jan 11. A new card compares player picks shown 3+ hours before the game with "
                           "ones shown in the last 3 hours."),
    ("2026-12-21", "Rule", "No more waiting on early player picks: a pick shown hours before its game is a normal Bet "
                           "now pick. Since Nov 30, 79% of waited picks were gone by the suggested time, and betting "
                           "them at first sight did better than picks first shown in the last 3 hours."),
    ("2026-12-21", "Test", "Hourly weather now also logs each hour once at Kalshi's real price to buy, within the "
                           "hour before it closes, so the test shows what you could actually have paid. The older "
                           "rows, priced from past trades, stay as they were."),
    ("2026-12-21", "Fix", "An opened card with no edge left says \"no edge at this price\" instead of a zero with a minus sign; "
                          "a comma on the safer-line count (1,013); a data source that hits its daily limit says so "
                          "in plain words."),
    ("2026-12-20", "Look", "Pick cards lead with what a win makes after the fee and the app's chance (\"Wins 11¢ a "
                           "share · 90% chance\"), with the average a share under it. Opened cards show both and how "
                           "they add up."),
    ("2026-12-20", "Look", "Commas on four more Record counts, like 3,448 finished picks."),
    ("2026-12-20", "Fix", "A pick that leaves Bet now for a practice-only reason (old odds, 93¢+, a No at 40 to 60¢, "
                          "latest games against it) stays in Skipped with the reason until its game starts."),
    ("2026-12-20", "Rule", "A practice pick that later shows on Bet now counts as a Bet now pick from then, at that "
                           "price. NFL yards No turns Ahead (2 shares); NFL props before game day goes Behind."),
    ("2026-12-20", "Look", "Reflect's overnight lines say what moved: \"17 more picks from last night's games\" and "
                           "\"Average after fees up 0.2¢ a share\"."),
    ("2026-12-20", "Look", "Commas on My bets' top card. Temperature odds by city has its own heading on Record, "
                           "out of the Experiments fold."),
    ("2026-12-20", "Fix", "The Record row for Bet now picks kept after the game starts also counts kept picks you "
                          "already hold, which show under You have."),
    ("2026-12-20", "Look", "Game day: a player bet's Looking good, Close call or Looking bad follows Kalshi's price to "
                           "buy your side, and its pace and practice chance use the player's last 10 games."),
    ("2026-12-20", "Fix", "A pick whose sportsbook odds pass 3 hours old moves to Skipped with the reason and the next "
                          "odds read, instead of disappearing. Skipped cards label their price as Kalshi's price now."),
    ("2026-12-19", "Fix", "NBA odds are read at noon, 3, 6 and 9 PM, so noon picks no longer leave Bet now for an "
                          "hour before the next read."),
    ("2026-12-19", "Look", "Big counts on Record get commas, like 1,483."),
    ("2026-12-19", "Test", "Basketball second halves when ESPN's chance beats Kalshi's price by 5+ points after the "
                           "fee: every live game, 1 share. Verdict Jan 9."),
    ("2026-12-19", "Test", "College basketball teams in better recent form (last 10 games' average margin 5+ points "
                           "better than the opponent's), 1 share from game-day mornings. Verdict Jan 9."),
    ("2026-12-19", "Test", "Record tracks NBA points No with the player's team at home vs away, every pick since "
                           "Nov 20, 1 share. Judged at 100 each."),
    ("2026-12-19", "Rule", "NBA points Yes picks where the player's last 10 games average under 1.3 times the line "
                           "get 1 share and a Close to average flag. Their own row on Record."),
    ("2026-12-19", "Fix", "Thin-day and likely picks stay after the start under the same 30-minute, 3¢ rule, and "
                          "count on its Record row."),
    ("2026-12-19", "Fix", "In-game practice saves Kalshi's price for your player bets on Kalshi's twin listing."),
    ("2026-12-19", "Test", "Five sure things ended at its verdict date: 6 finished, 4 won, −$0.93 at 1 share."),
    ("2026-12-18", "Rule", "A Bet now pick stays on Bet now for the first 30 minutes of its game while Kalshi's "
                           "price is within 3¢ of its last price before the game. Its own row on Record."),
    ("2026-12-18", "Fix", "In-game practice now saves app player picks and Kalshi's price for player stats. "
                          "Its grade moves to about Jan 8."),
    ("2026-12-18", "Fix", "A phone alert counts as sent only once ntfy takes it, so a missed alert tries again "
                          "next update."),
    ("2026-12-18", "Test", "NBA threes Yes on the 1+ line only, counted fresh from the Dec 18 games, 1 share. "
                           "Verdict Jan 8."),
    ("2026-12-18", "Look", "Picks explains how many shares an Ahead kind gets: points Yes 2, No props 3 "
                           "(NFL yards No 2), others 1."),
    ("2026-12-18", "Look", "Plainer labels on every tab: On Bet now, Practice only, Still collecting, Can come "
                           "back, and Losing: move to practice?"),
    ("2026-12-18", "Test", "NBA rebounds Yes at 86 to 93¢, counted fresh from the Dec 18 games, 1 share. "
                           "Verdict Jan 8."),
    ("2026-12-18", "New", "Phone alert through the ntfy app for each new Bet now pick, once the topic is set up."),
    ("2026-12-17", "Look", "Record's group for kinds nearing a verdict is now called On pace for a verdict, "
                           "the same name Reflect's flag uses."),
    ("2026-12-17", "Rule", "Thin-day picks count under their own kind, so the two thin-day rows are gone."),
    ("2026-12-17", "Rule", "Small kinds merged: NFL yards No, NBA rebounds and assists No, Basketball game "
                           "winners. A few rare kinds count their last 6 weeks or every pick; each row says which."),
    ("2026-12-17", "Test", "Basketball favorites during the game at 86 to 93¢: every live game, 1 share. "
                           "Verdict Jan 8."),
    ("2026-12-17", "Look", "Reflect tab: what last night's games changed. Record's Last 7 days counts by game day."),
    ("2026-12-17", "Fix", "Practice picks Kalshi settled at a set price (player didn't play, game cancelled) "
                          "are settled and left out of won/lost records."),
    ("2026-12-16", "Rule", "Football kinds judged on their last 6 NFL game weeks."),
    ("2026-12-16", "Test", "4 tests for practice-only kinds started: NFL weather, team favored, the other side, "
                           "Polymarket on 93¢+. Verdict Jan 7."),
    ("2026-12-16", "Look", "Every kind on Record has two bars (picks and days) and a pace line."),
    ("2026-12-15", "Rule", "Every kind on Bet now gets 1 share until it's Ahead. NBA points Yes keeps 2."),
    ("2026-12-15", "Moved", "To practice only: college and NBA game winners, NBA threes Yes 75¢+, NBA threes No."),
    ("2026-12-15", "Test", "5 new sources noted beside each pick. Verdict Jan 5."),
    ("2026-12-14", "Moved", "NFL receptions No at 70¢ and up moved to practice only."),
    ("2026-12-14", "Test", "In-game chances saved during live games. Grading about Dec 28."),
    ("2026-12-13", "Moved", "Picks at 93¢+ with the fee, NBA assists No, and props whose recent games disagree "
                            "kept off Bet now."),
    ("2026-12-11", "Test", "Polymarket's price beside NBA prop picks. Verdict Dec 25."),
]


def this_week(today, days=7):
    """The changes from the last `days` days, today included, newest first."""
    from datetime import date, timedelta
    start = (today - timedelta(days=days - 1)).isoformat()
    return [(date.fromisoformat(d), tag, txt) for d, tag, txt in CHANGES if d >= start]
