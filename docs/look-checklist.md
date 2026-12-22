# Weekly look-and-wording review

Sophie asked for this on Dec 20: a weekly check that the app hasn't drifted into a patchwork.
Two parts run it:

1. **Automatic, every update.** `kweather/look_check.py` (and the older page and words checks in
   `kweather/page_check.py`) read the built page. The update log shows `Page check:`,
   `Words check:` and `Look check:` lines with rule names and short phrases only, never her bets.
   `tests/test_dec20_look_check.py` fails the build on any new finding on the demo page.
2. **By hand, once a week.** The judgment calls below, which a script can't make. The review
   reports findings only. Nothing gets built until she has seen a before/after and typed yes.

## Step 1: read the automatic checks

- Look at the `Page check:`, `Words check:` and `Look check:` lines in the past week's update
  logs. List every finding and the first day it showed.
- Run `python -m pytest -q tests/test_dec20_look_check.py` on main. Any line in `KNOWN` is a
  finding she hasn't decided on yet: say it again, briefly.

## Step 2: what changed this week

List the page changes merged since the last review (`git log` on main, and the release notes
doc). For each change that touches what she sees, check it against every point below, and look
at the whole tab it sits on, not just the new piece.

### One app, not a patchwork
- **Same thing, same words.** Tab and list names: Picks, Game day, My bets, Reflect, Record;
  Bet now, You have, Skipped. Labels: On Bet now, Practice only, Still collecting, Can come
  back, Losing: move to practice?, On pace for a verdict, Ahead, Behind. Money: "after fees",
  vs the price paid. Practice: "1 share each". No second name for any of these.
- **Right place.** New Record rows sit with their siblings (Ideas being tested, Practice, Kinds
  on Bet now). A new practice test says its verdict date. Nothing shows in two places with two
  different numbers.
- **No leftover old wording** after a rename, on any tab.
- **Same look for the same kind of thing.** A new card, row or bar looks like the existing ones.

### Numbers
- Every number says its time span (last night, last 3 weeks, last 6 NFL game weeks, all-time)
  and its unit (¢ a share, $, picks). One window per number. Headings that hold numbers name
  their span.
- Money is after Kalshi's fees and compared with the price paid. A $0 sell price is not a loss.
- Numbers that should agree do agree across tabs (counts, totals, labels and shares).
- Commas in counts of 1,000 or more; −$ for money down; ¢ with at most one decimal.

### Words
- Plain words a non-bettor would follow. No jargon (EV, CLV, vig, ROI, tier, stale) and no short
  forms (pts, reb, ast). "Points", not "pts".
- No guessed gender: "the player's", never "his" or "her".
- No long dashes in sentences, no exclamation marks, no hype.
- Any line that could be misread as money earned (like "+0.2¢ a share last night") says what it
  is.

### Layout (her fold rule and Laws of UX)
- Folds: a plain fold that opens a whole section under a clear heading is fine. Not fine: See
  all, a part-shown list followed by a fold, a fold inside a fold, or a hidden section with no
  stated reason.
- Text sizes 12, 15, 18 and 26 px only. Nothing wider than a 360 px phone; tables 4 columns at
  most.
- Hick's law: no new choices or buttons unless they're needed. Miller's law: long lists are
  grouped. Jakob's law: a new piece works like the rest of the app. Von Restorff: one thing
  stands out per card, not several. Proximity and common region: a number sits next to its
  label and its span. Peak-end: Reflect leads with what changed last night.

### Lists and groups (Dec 21, her flag on the unfilled-orders drawing)
- **No paragraphs on lists.** A list gets a short heading and at most a 2-line note, then one
  short row per item. The look check fails the build on a note over about 90 characters above a
  list (rule `notes`).
- **Groups that need nothing from her sit lower** than groups she has to act on.
- **The reason shown matches the cause.** A row that says why something happened (cancelled,
  expired, dropped off) names the real cause the app can see, not a guess.

### Drawings
- Every before/after drawing gets this whole checklist before it's posted: befores from the live
  page or her screenshots, real picks and prices, sizes 12, 15, 18 and 26, no paragraphs on
  lists, counts that agree with each other and with the headers.

## Step 3: report

Send one short report: first line says how many findings and whether any is urgent. Then one
line per finding: the tab, what's wrong, which rule above, and what you'd suggest. End with one
question: which findings should get a before/after first. Build nothing until she types yes.
