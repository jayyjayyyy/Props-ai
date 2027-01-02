---
name: ui-ux
description: Improve Better Bets AI's mobile-first navigation, player prop cards, visual hierarchy, charts, controls, and accessibility.
---
# UI/UX Design

Use when changing Streamlit pages, PWA screens, player prop cards, research views, navigation, charts, or responsive styles.

## Workflow
1. Inspect `app.py`, `ui_board.py`, `ui_panels.py`, `ui_propsmadness.py`, `app_style.py`, and `pwa/` for the target surface.
2. Prioritize mobile thumb reach, clear hierarchy, readable type, quick scanning, and low-friction navigation.
3. Use rounded tactile controls, restrained glow, and consistent semantic colors; do not let decoration obscure the pick or price.
4. Show L5/L10 results, sample sizes, line markers, matchup context, and teammate splits with honest source labels.
5. Provide empty/loading/error states and keyboard/focus visibility; honor reduced-motion preferences.
6. Keep card expansion progressive: key decision info first, deeper analysis one tap away.

## Guardrails
- Never use color alone to communicate hit/miss or status.
- Never hide a weak pick merely to make the board look cleaner.
- Do not invent or overstate player trends when samples are small.
