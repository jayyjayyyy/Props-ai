"""Daily grading (run by .github/workflows/grade-bets.yml each morning).

Grades yesterday's finished picks, the bets you placed and your saved tickets (including parlays saved
with 📝 Place bet) from ESPN box scores, and saves every finished game's board for learning. It uses no
odds-API credits. The 30-minute odds pull grades too; this run makes sure it happens every morning even
when GitHub skips scheduled pulls. Boards graded over a week ago then have their bet rows cleared
(core.trim_graded_boards); their bets are already saved in props_outcomes for learning.
Last comes the nightly check (judge.py): last night against the week before, the safety switch, and
the judge's report. The judge needs GEMINI_API_KEY; without it the numbers are still saved.

Then finals_audit.py makes sure every finished game this season is saved with its box score.

Needs the same repo secrets as the odds pull: SUPABASE_URL, SUPABASE_KEY.
"""
import os
os.environ.setdefault("PROPS_JOB", "1")  # scheduled job: learners may do their heavy refits here
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402


def main():
    if not core.SB_ON:
        print("Supabase isn't set up (SUPABASE_URL / SUPABASE_KEY), so there is nothing to grade.")
        return
    picks = core.grade_pending(500) + core.grade_pending(1000, oldest_first=True)  # newest, then the backlog
    print("graded picks:", picks, "graded bets:", core.grade_bets(),
          "graded tickets:", core.grade_tickets())
    g, n = core.grade_boards(40)
    print("graded boards:", g, "games,", n, "bets saved for learning")
    print("rechecked for stat corrections:", "%d games, %d grades changed" % core.recheck_grades())
    print("old graded boards trimmed:", core.trim_graded_boards())
    try:
        import sim_cal
        sim_cal.refit_from_core(core)
    except Exception as e:
        print("sim CAL refit failed (will retry):", e)
    nightly_check()
    # Last, so a slow ESPN can't hold up the grading above: every final score and box score this season.
    try:
        import finals_audit
        finals_audit.run(core)
    except Exception as e:
        print("finals check failed (next run will retry):", core.redact(e))


def nightly_check(tries=2, wait_s=90):
    """judge.run, asked again once: the database cancels slow reads when another job is busy
    (Dec 29 2026), and a missed check also skips the safety switch."""
    for left in range(tries - 1, -1, -1):
        try:
            import judge
            report = judge.run(core)
            print("nightly check:", report and {k: report[k] for k in ("night", "verdict", "flags", "switch", "judge")})
            return True
        except Exception as e:
            print("nightly check failed" + (f", trying again in {wait_s}s:" if left else " (next run will retry):"), core.redact(e))
            if left:
                time.sleep(wait_s)
    print("::warning::The nightly accuracy check did not finish, so the safety switch was not updated.")
    return False


if __name__ == "__main__":
    main()
