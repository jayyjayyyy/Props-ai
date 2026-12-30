# Settings tuner

Last run 2026-12-30. Looks for better stats-model settings; the app only changes if you merge a pull request from here.

## NBA

On trial since 2026-12-31: **results spread x1.08 (now 1)**. 0 of 150 new games. Scored once, when they are all in.

Search on 2026-12-30. Error saved per 1,000 lines; above 0 is better.

| Setting | All | Error margins | 2024 | 2025 | 2026 | now | Good enough |
|---|---|---|---|---|---|---|---|
| results spread x1.08 (now 1) | +0.40 | +17.3 | +0.36 | +0.34 | +0.36 | +0.56 | yes |
| projection reads his last 60 games (now 20) | +0.33 | +2.1 | +0.35 | +0.28 | +0.21 | +0.48 | no |
| projection reads his last 35 games (now 20) | +0.29 | +2.3 | +0.43 | +0.17 | +0.27 | +0.30 | no |
| a past game counts half after 72 days (now 45); projection reads his last 35 games (now 20) | +0.21 | +1.2 | +0.06 | -0.04 | -0.04 | +0.88 | no |
| short slices pulled x0.5 (now 1) | +0.05 | +3.2 | +0.06 | +0.14 | +0.08 | -0.08 | no |
| pull back to normal x2 (now 1) | +0.04 | +0.7 | -0.09 | +0.02 | +0.10 | +0.14 | no |
| a past game counts half after 22.5 days (now 45) | +0.01 | +0.1 | +0.32 | +0.25 | +0.01 | -0.55 | no |
| a past game counts half after 72 days (now 45) | -0.07 | -1.5 | -0.25 | -0.14 | -0.16 | +0.28 | no |
| short slices pulled x2.5 (now 1) | -0.12 | -4.8 | -0.11 | -0.25 | -0.20 | +0.10 | no |
| a past game counts half after 135 days (now 45) | -0.21 | -2.2 | -0.51 | -0.30 | -0.45 | +0.40 | no |
| a past game counts half after 135 days (now 45); projection reads his last 60 games (now 20) | -0.21 | -0.7 | -0.68 | -0.28 | -1.10 | +1.22 | no |
| pull back to normal x0 (now 1) | -0.27 | -4.7 | -0.13 | -0.23 | -0.30 | -0.41 | no |
| results spread x0.92 (now 1) | -0.51 | -19.7 | -0.45 | -0.43 | -0.47 | -0.69 | no |
| projection reads his last 12 games (now 20) | -1.26 | -6.0 | -0.67 | -1.37 | -1.53 | -1.43 | no |

## NHL

On trial since 2026-12-31: **a past game counts half after 360 days (now 120); projection reads his last 60 games (now 20)**. 0 of 150 new games. Scored once, when they are all in.

Search on 2026-12-30. Error saved per 1,000 lines; above 0 is better.

| Setting | All | Error margins | 2024 | 2025 | 2026 | now | Good enough |
|---|---|---|---|---|---|---|---|
| a past game counts half after 360 days (now 120); projection reads his last 60 games (now 20) | +2.77 | +13.2 | +1.23 | +2.24 | +2.94 | +4.36 | yes |
| projection reads his last 60 games (now 20) | +2.43 | +14.6 | +1.24 | +2.06 | +2.55 | +3.62 | yes |
| a past game counts half after 192 days (now 120); projection reads his last 35 games (now 20) | +1.86 | +12.5 | +1.06 | +1.30 | +2.06 | +2.81 | yes |
| projection reads his last 35 games (now 20) | +1.70 | +13.0 | +1.05 | +1.23 | +1.91 | +2.46 | yes |
| pull back to normal x2 (now 1) | +0.13 | +5.7 | +0.13 | +0.11 | +0.06 | +0.19 | no |
| a past game counts half after 360 days (now 120) | +0.05 | +1.7 | +0.01 | +0.06 | +0.08 | +0.06 | no |
| results spread x0.92 (now 1) | +0.05 | +2.3 | +0.02 | +0.06 | -0.02 | +0.11 | no |
| a past game counts half after 192 days (now 120) | +0.04 | +2.6 | +0.01 | +0.04 | +0.05 | +0.06 | no |
| short slices pulled x0.5 (now 1) | +0.04 | +4.5 | +0.05 | +0.06 | +0.09 | -0.03 | no |
| results spread x1.08 (now 1) | -0.08 | -3.7 | -0.04 | -0.08 | -0.01 | -0.16 | no |
| short slices pulled x2.5 (now 1) | -0.11 | -9.3 | -0.12 | -0.15 | -0.19 | -0.01 | no |
| a past game counts half after 60 days (now 120) | -0.20 | -5.9 | -0.06 | -0.20 | -0.21 | -0.32 | no |
| pull back to normal x0 (now 1) | -0.21 | -9.5 | -0.22 | -0.20 | -0.16 | -0.25 | no |
| projection reads his last 12 games (now 20) | -2.68 | -14.7 | -1.99 | -2.76 | -2.97 | -2.94 | no |

## NFL

On trial since 2026-12-31: **results spread x1.08 (now 1)**. 0 of 64 new games. Scored once, when they are all in.

Search on 2026-12-30. Error saved per 1,000 lines; above 0 is better.

| Setting | All | Error margins | 2023 | 2024 | 2025 | now | Good enough |
|---|---|---|---|---|---|---|---|
| results spread x1.08 (now 1) | +0.50 | +10.2 | +0.42 | +0.30 | +0.46 | +0.81 | yes |
| short slices pulled x2.5 (now 1) | +0.39 | +5.2 | +0.48 | +0.30 | +0.61 | +0.18 | yes |
| a past game counts half after 192 days (now 120) | +0.12 | +0.8 | -0.06 | -0.10 | -0.48 | +1.09 | no |
| a past game counts half after 192 days (now 120); projection reads his last 35 games (now 20) | +0.09 | +0.5 | -0.06 | -0.21 | -0.65 | +1.26 | no |
| projection reads his last 35 games (now 20) | +0.04 | +1.1 | +0.00 | +0.01 | -0.05 | +0.19 | no |
| projection reads his last 60 games (now 20) | +0.04 | +1.1 | +0.00 | +0.01 | -0.05 | +0.19 | no |
| pull back to normal x2 (now 1) | -0.10 | -0.8 | -0.38 | -0.34 | -0.06 | +0.30 | no |
| a past game counts half after 360 days (now 120) | -0.26 | -1.0 | -0.14 | -0.78 | -1.33 | +1.29 | no |
| a past game counts half after 360 days (now 120); projection reads his last 60 games (now 20) | -0.40 | -1.4 | -0.14 | -1.07 | -1.64 | +1.37 | no |
| short slices pulled x0.5 (now 1) | -0.44 | -7.9 | -0.50 | -0.37 | -0.57 | -0.35 | no |
| projection reads his last 12 games (now 20) | -0.68 | -6.0 | -0.03 | -0.70 | -0.74 | -1.10 | no |
| results spread x0.92 (now 1) | -0.69 | -13.0 | -0.57 | -0.46 | -0.64 | -1.08 | no |
| pull back to normal x0 (now 1) | -0.70 | -4.6 | -0.41 | -0.40 | -0.62 | -1.32 | no |
| a past game counts half after 60 days (now 120) | -1.96 | -6.7 | +0.04 | -2.02 | -0.76 | -4.64 | no |
