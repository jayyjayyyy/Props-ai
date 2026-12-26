# Nightly check

`judge.py`, run by `jobs/grade.py` after the 9 AM and noon grading. The result is saved in `props_settings` as
`judge_report_v1` and shown at the top of the Record tab's training report. New warnings go to your phone.

## What can go wrong, and what catches it

| Risk | Already in the app | Added here |
|---|---|---|
| A bad slate looks like a bad model | Books' chance saved on every line | App and books scored on the same lines, then against the week before |
| Many lines from one game count as many votes | Game-level error margins | Same margins, plus a retest without the worst game |
| One learning step quietly hurts | Each step must win on held-out games before it turns on | Each step scored on live results after it turns on |
| A step passes its test by luck (many markets, refit after every grading) | Two error margins needed | 2.6 needed, on games after the fit |
| Learning trains on its own output | Every step learns from the number before it | A paused group is judged on the number it would have shown |
| A sudden Over or Under lean | Never more than a set distance from the books | Flagged the next morning, before results prove it |
| Closing odds stop being saved | Alert when pulls fail | Flagged when 2+ games and a quarter of the night have none |
| The app keeps losing with no PLAYs to judge | The PLAY check needs graded PLAYs | The switch reads every graded line |

## Safety switch

Works per league, player props and team props apart.

- **Pause (slow):** 14 days, 12+ games, app behind the books by 2.6 error margins.
- **Pause (fast):** 3 days, 8+ games, behind by 3.5.
- Both must still hold at 2.0 without the worst game.
- **Resume:** 12+ games since the pause with the app's own number under 1.0.
- **Resume by hand:** delete `safety_switch_v1` from `props_settings`.

Only the code moves the switch. The judge cannot.

## How the limits were tested (Dec 13-25 2026, 46,454 lines)

- As graded: no pauses, and two lean warnings (NHL team Dec 17, NBA team Dec 20).
- A 5-point lean planted in NBA player props on Dec 20: warned the first morning.
- An 8-point lean: warned the first morning, paused on results from Dec 23.
- A looser pause rule (7 days, 1.5 margins, per group) was tried and dropped: the groups it paused beat the
  books the next day.
- Simulated even matches: about 3% of 13-day runs had a false pause. An 8-point lean in NBA player props was
  paused in 60% of simulated runs, after about 10 days. Results are noisy, so expect the lean warning first.

Thirteen days is a short record. Check the limits again once there are 60 or more.

## The judge

Gemini gets the finished numbers, `SYSTEM_PROMPT` and `RUBRIC` (both in `judge.py`), and returns JSON: four
scores from 1 to 5, findings, a summary and one next check. The code then

- fills in every quoted number itself from the path the judge gives, and drops findings with a bad path,
- puts back any flag the judge missed,
- lowers scores that are kinder than a flag allows, and drops a summary written that way,
- works out the 0-100 total.

It needs a `GEMINI_API_KEY` repository secret. Without one, everything else still runs.
