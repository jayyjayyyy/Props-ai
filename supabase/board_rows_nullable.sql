-- Dec 20 2026: props_board.rows was NOT NULL, so trim_graded_boards()
-- (which sets rows to null once a game's bets are graded into
-- props_outcomes) failed on every run and graded boards piled up to
-- 111 MB, hitting the 440 MB pause. Applied to the live project.
alter table public.props_board alter column rows drop not null;
