-- Run the Live monitor from the database, like the odds pull and grading.
-- GitHub's own schedule for live-monitor.yml fires rarely (3 runs on Dec 23,
-- none from 17:50 UTC to 02:00 UTC Dec 24), so lock/bust pushes, the late-
-- scratch watch and early grading mostly never ran. Same times as the
-- workflow's schedule: every 10 minutes, 5 PM - 3 AM Eastern, plus weekend
-- afternoons. Uses the existing public.props_run_workflow() helper.
select cron.schedule('props-live-monitor-night', '*/10 22-23,0-7 * * *',
                     $$select public.props_run_workflow('live-monitor.yml')$$);
select cron.schedule('props-live-monitor-weekend', '*/10 17-21 * * 0,6',
                     $$select public.props_run_workflow('live-monitor.yml')$$);
