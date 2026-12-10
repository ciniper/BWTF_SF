# iconsmr-t9wind3h-osplit-lt2more-bflags against the served icon-t9wind3h-osplit-lt2more-bflags: the public number, zone by zone

Zone-days both sets scored (stage OUT, nothing excluded, outcome known): 20,537. One day ahead is scored where an archived forecast exists (2024-01-20 →); rain known from 2016-10-08. Risk levels at the page's edges (protocol §5): Low < 0.205, Medium ≥ 0.205, High ≥ 0.505, Extreme ≥ 0.805.

## Protocol §9, as the stages build states it

1. **not met** — Each changed component passes its own-stage primary (§8) on T2, nested for new choices.
2. **met** — OUT is non-inferior at the +5% margin on T1 post ∪ T0, for rain known and for lead 1. Any bias in these windows favours the incumbent.
3. **met** — Pooled MCB is not worse beyond its CI.
4. **not yet computable** — The owner has seen the per-zone shadow-run Δ report (P11).
5. **not yet computable** — The owner approves.

2 of 5 met; criteria 4 and 5 are the owner's.

## 1. Per zone and window: the score, and what moved on the page

Δ Brier ×1000 is candidate − served with the build's 90% interval (negative = better); a level move is a day whose risk level would have read differently. Toward = the move was in the outcome's direction.

### One day ahead

| entry | window | zone | days | discharge days | Δ Brier ×1000 | 90% CI | verdict | level moves | toward | down on a quiet day | up on a quiet day | down on a discharge day | up on a discharge day |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| one day ahead | nine seasons | all zones | 1977 | 77 | -0.55 | [-0.90, -0.21] | better | 13 | 6 | 6 | 4 | 3 | 0 |
| one day ahead | nine seasons | Ocean Beach | 506 | 15 | -0.94 | [-2.10, +0.22] | no clear difference | 10 | 5 | 5 | 3 | 2 | 0 |
| one day ahead | nine seasons | Baker & China | 503 | 9 | -0.51 | [-0.88, -0.16] | better | 0 | 0 | 0 | 0 | 0 | 0 |
| one day ahead | nine seasons | North | 487 | 12 | -0.19 | [-0.57, +0.05] | no clear difference | 3 | 1 | 1 | 1 | 1 | 0 |
| one day ahead | nine seasons | East | 481 | 41 | -0.54 | [-0.98, -0.16] | better | 0 | 0 | 0 | 0 | 0 | 0 |
| one day ahead | holdout | all zones | 2463 | 85 | -0.60 | [-1.01, -0.23] | better | 17 | 10 | 10 | 1 | 6 | 0 |
| one day ahead | holdout | Ocean Beach | 629 | 15 | -1.33 | [-2.51, -0.36] | better | 11 | 7 | 7 | 0 | 4 | 0 |
| one day ahead | holdout | Baker & China | 622 | 12 | -0.66 | [-1.11, -0.22] | better | 3 | 2 | 2 | 0 | 1 | 0 |
| one day ahead | holdout | North | 610 | 12 | -0.14 | [-0.36, +0.00] | no clear difference | 1 | 0 | 0 | 1 | 0 | 0 |
| one day ahead | holdout | East | 602 | 46 | -0.23 | [-0.60, +0.10] | no clear difference | 2 | 1 | 1 | 0 | 1 | 0 |
| one day ahead | post-training | all zones | 984 | 41 | +0.06 | [-0.20, +0.31] | no clear difference | 4 | 4 | 3 | 0 | 0 | 1 |
| one day ahead | post-training | Ocean Beach | 248 | 9 | -0.22 | [-0.70, +0.29] | no clear difference | 1 | 1 | 1 | 0 | 0 | 0 |
| one day ahead | post-training | Baker & China | 234 | 14 | +0.16 | [-0.38, +0.79] | no clear difference | 2 | 2 | 1 | 0 | 0 | 1 |
| one day ahead | post-training | North | 252 | 3 | -0.03 | [-0.11, +0.02] | no clear difference | 0 | 0 | 0 | 0 | 0 | 0 |
| one day ahead | post-training | East | 250 | 15 | +0.34 | [+0.06, +0.67] | worse | 1 | 1 | 1 | 0 | 0 | 0 | 

### Rain known

| entry | window | zone | days | discharge days | Δ Brier ×1000 | 90% CI | verdict | level moves | toward | down on a quiet day | up on a quiet day | down on a discharge day | up on a discharge day |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| rain known | nine seasons | all zones | 10935 | 455 | -0.22 | [-0.45, -0.02] | better | 46 | 30 | 25 | 8 | 8 | 5 |
| rain known | nine seasons | Ocean Beach | 2569 | 64 | -0.60 | [-1.13, -0.09] | better | 19 | 14 | 13 | 3 | 2 | 1 |
| rain known | nine seasons | Baker & China | 2544 | 55 | -0.30 | [-0.52, -0.10] | better | 10 | 8 | 4 | 1 | 1 | 4 |
| rain known | nine seasons | North | 2933 | 71 | -0.02 | [-0.08, +0.04] | no clear difference | 3 | 2 | 2 | 1 | 0 | 0 |
| rain known | nine seasons | East | 2889 | 265 | -0.02 | [-0.43, +0.29] | no clear difference | 14 | 6 | 6 | 3 | 5 | 0 |
| rain known | holdout | all zones | 3174 | 120 | -0.46 | [-1.11, +0.05] | no clear difference | 20 | 14 | 14 | 1 | 5 | 0 |
| rain known | holdout | Ocean Beach | 800 | 20 | -0.85 | [-1.71, -0.14] | better | 11 | 8 | 8 | 0 | 3 | 0 |
| rain known | holdout | Baker & China | 788 | 16 | -0.54 | [-1.15, -0.04] | better | 1 | 1 | 1 | 0 | 0 | 0 |
| rain known | holdout | North | 787 | 15 | -0.04 | [-0.13, +0.03] | no clear difference | 1 | 0 | 0 | 1 | 0 | 0 |
| rain known | holdout | East | 799 | 69 | -0.41 | [-1.62, +0.52] | no clear difference | 7 | 5 | 5 | 0 | 2 | 0 |
| rain known | post-training | all zones | 1004 | 46 | +0.08 | [-0.13, +0.35] | no clear difference | 7 | 4 | 3 | 0 | 3 | 1 |
| rain known | post-training | Ocean Beach | 253 | 9 | -0.30 | [-0.82, +0.23] | no clear difference | 3 | 1 | 1 | 0 | 2 | 0 |
| rain known | post-training | Baker & China | 239 | 16 | +0.51 | [-0.00, +1.14] | no clear difference | 3 | 2 | 1 | 0 | 1 | 1 |
| rain known | post-training | North | 257 | 3 | +0.04 | [-0.05, +0.13] | no clear difference | 0 | 0 | 0 | 0 | 0 | 0 |
| rain known | post-training | East | 255 | 18 | +0.11 | [-0.00, +0.24] | no clear difference | 1 | 1 | 1 | 0 | 0 | 0 | 

## 2. Where the score moves: quiet days and discharge days

Each window's Δ split by outcome (the two parts sum to the total). Mean p is the average probability the page would have shown.

| entry | window | zone | Δ total | from quiet days | from discharge days | quiet days lowered | quiet days raised | mean p, discharge days (served → candidate) |
|---|---|---|---|---|---|---|---|---|
| one day ahead | nine seasons | all zones | -0.55 | -0.64 | +0.09 | 97 | 35 | 0.681 → 0.675 |
| one day ahead | nine seasons | Ocean Beach | -0.94 | -1.13 | +0.19 | 42 | 4 | 0.661 → 0.645 |
| one day ahead | holdout | all zones | -0.60 | -0.87 | +0.27 | 124 | 36 | 0.651 → 0.641 |
| one day ahead | holdout | Ocean Beach | -1.33 | -2.22 | +0.89 | 53 | 5 | 0.690 → 0.642 |
| one day ahead | post-training | all zones | +0.06 | -0.11 | +0.17 | 33 | 11 | 0.541 → 0.538 |
| one day ahead | post-training | Ocean Beach | -0.22 | -0.45 | +0.23 | 21 | 1 | 0.496 → 0.491 |
| rain known | nine seasons | all zones | -0.22 | -0.28 | +0.06 | 326 | 147 | 0.596 → 0.593 |
| rain known | nine seasons | Ocean Beach | -0.60 | -0.65 | +0.06 | 152 | 32 | 0.576 → 0.576 |
| rain known | holdout | all zones | -0.46 | -0.73 | +0.26 | 126 | 53 | 0.662 → 0.651 |
| rain known | holdout | Ocean Beach | -0.85 | -1.57 | +0.72 | 53 | 6 | 0.657 → 0.616 |
| rain known | post-training | all zones | +0.08 | -0.23 | +0.32 | 35 | 7 | 0.576 → 0.568 |
| rain known | post-training | Ocean Beach | -0.30 | -0.52 | +0.22 | 21 | 1 | 0.534 → 0.525 | 

## 3. Discharge days whose level would have moved, one day ahead

| day | zone | window | served | candidate | level |
|---|---|---|---|---|---|
| 2024-01-31 | Baker & China | holdout | 0.81 | 0.77 | Extreme → High |
| 2024-01-31 | Ocean Beach | holdout | 0.94 | 0.75 | Extreme → High |
| 2024-02-01 | Ocean Beach | holdout | 0.63 | 0.39 | High → Medium |
| 2024-02-01 | Ocean Beach | nine seasons | 0.55 | 0.45 | High → Medium |
| 2024-02-02 | Ocean Beach | holdout | 0.51 | 0.43 | High → Medium |
| 2024-02-02 | Ocean Beach | nine seasons | 0.56 | 0.50 | High → Medium |
| 2024-02-05 | Ocean Beach | holdout | 0.53 | 0.47 | High → Medium |
| 2024-02-26 | East | holdout | 0.21 | 0.20 | Medium → Low |
| 2024-11-23 | North | nine seasons | 0.51 | 0.49 | High → Medium |
| 2026-02-17 | Baker & China | post-training | 0.49 | 0.51 | Medium → High | 

## 4. The Oceanside dead-run discharge days (OSP_FILL.md §3), as scored

The candidate was scored with the gauge's own reading on these days; the served set with Downtown standing in (gauge_outage_v1), which is close. What differs is the weights each learned.

| day | zone | entry | window | discharge | served | candidate |
|---|---|---|---|---|---|---|
| 2018-01-24 | Baker & China | rain known | nine seasons | 1 | 0.06 | 0.03 |
| 2018-01-24 | Ocean Beach | rain known | nine seasons | 0 | 0.04 | 0.02 |
| 2018-03-01 | Baker & China | rain known | nine seasons | 1 | 0.41 | 0.44 |
| 2018-03-01 | Ocean Beach | rain known | nine seasons | 0 | 0.35 | 0.41 |
| 2019-01-06 | Baker & China | rain known | nine seasons | 0 | 0.75 | 0.77 |
| 2019-01-06 | Ocean Beach | rain known | nine seasons | 1 | 0.75 | 0.82 |
| 2019-01-16 | Baker & China | rain known | nine seasons | 1 | 0.80 | 0.79 |
| 2019-01-16 | Ocean Beach | rain known | nine seasons | 1 | 0.85 | 0.82 |
| 2019-01-17 | Baker & China | rain known | nine seasons | 1 | 0.50 | 0.55 |
| 2019-01-17 | Ocean Beach | rain known | nine seasons | 1 | 0.68 | 0.68 |
| 2020-01-16 | Baker & China | rain known | nine seasons | 1 | 0.63 | 0.65 |
| 2020-01-16 | Ocean Beach | rain known | nine seasons | 1 | 0.69 | 0.73 |
| 2023-11-18 | Baker & China | rain known | holdout | 1 | 0.37 | 0.42 |
| 2023-11-18 | Baker & China | rain known | nine seasons | 1 | 0.37 | 0.43 |
| 2023-11-18 | Ocean Beach | rain known | holdout | 1 | 0.24 | 0.28 |
| 2023-11-18 | Ocean Beach | rain known | nine seasons | 1 | 0.25 | 0.31 |
| 2026-02-16 | Baker & China | one day ahead | post-training | 1 | 0.60 | 0.61 |
| 2026-02-16 | Baker & China | rain known | post-training | 1 | 0.48 | 0.51 |
| 2026-02-16 | Ocean Beach | one day ahead | post-training | 1 | 0.62 | 0.62 |
| 2026-02-16 | Ocean Beach | rain known | post-training | 1 | 0.42 | 0.46 |
| 2026-02-17 | Baker & China | one day ahead | post-training | 1 | 0.49 | 0.51 |
| 2026-02-17 | Baker & China | rain known | post-training | 1 | 0.48 | 0.45 |
| 2026-02-17 | Ocean Beach | one day ahead | post-training | 1 | 0.41 | 0.42 |
| 2026-02-17 | Ocean Beach | rain known | post-training | 1 | 0.44 | 0.44 |
| 2026-02-19 | Ocean Beach | one day ahead | post-training | 1 | 0.25 | 0.26 |
| 2026-02-19 | Ocean Beach | rain known | post-training | 1 | 0.42 | 0.42 | 

## 5. The largest moves one day ahead

**Lowered most**

| day | zone | window | discharge | served | candidate |
|---|---|---|---|---|---|
| 2024-01-22 | Ocean Beach | holdout | 0 | 0.71 | 0.42 |
| 2024-02-01 | Ocean Beach | holdout | 1 | 0.63 | 0.39 |
| 2024-12-13 | Ocean Beach | holdout | 0 | 0.52 | 0.31 |
| 2024-01-22 | Ocean Beach | nine seasons | 0 | 0.69 | 0.49 |
| 2024-01-31 | Ocean Beach | holdout | 1 | 0.94 | 0.75 |
| 2024-03-29 | Ocean Beach | holdout | 0 | 0.57 | 0.41 |
| 2025-02-05 | Ocean Beach | holdout | 1 | 0.49 | 0.35 |
| 2024-05-04 | Ocean Beach | nine seasons | 0 | 0.62 | 0.48 |
| 2024-12-24 | Ocean Beach | holdout | 0 | 0.43 | 0.30 |
| 2024-03-29 | Ocean Beach | nine seasons | 0 | 0.50 | 0.38 | 

**Raised most**

| day | zone | window | discharge | served | candidate |
|---|---|---|---|---|---|
| 2024-11-21 | Ocean Beach | nine seasons | 0 | 0.72 | 0.86 |
| 2024-02-05 | Ocean Beach | nine seasons | 1 | 0.40 | 0.47 |
| 2024-12-16 | Ocean Beach | nine seasons | 0 | 0.22 | 0.28 |
| 2024-11-24 | North | holdout | 0 | 0.50 | 0.55 |
| 2024-11-23 | North | holdout | 1 | 0.52 | 0.57 |
| 2024-01-25 | Baker & China | holdout | 0 | 0.06 | 0.11 |
| 2024-11-24 | Ocean Beach | nine seasons | 1 | 0.42 | 0.47 |
| 2024-02-06 | Ocean Beach | nine seasons | 0 | 0.19 | 0.23 |
| 2024-04-06 | East | nine seasons | 0 | 0.04 | 0.07 |
| 2024-04-06 | East | holdout | 0 | 0.04 | 0.07 | 

## 6. East, post-training, one day ahead: the days behind +0.34

250 days; Δ +0.34, of which the five days below contribute +0.30.

| day | discharge | served | candidate |
|---|---|---|---|
| 2025-11-06 | 0 | 0.68 | 0.70 |
| 2025-12-21 | 0 | 0.61 | 0.63 |
| 2025-11-05 | 0 | 0.32 | 0.34 |
| 2025-12-19 | 0 | 0.40 | 0.41 |
| 2025-11-15 | 1 | 0.76 | 0.74 | 

## 7. Ocean Beach through the Feb 2026 dead run (post-training)

| day | entry | discharge | served | candidate |
|---|---|---|---|---|
| 2026-02-13 | one day ahead | 0 | 0.01 | 0.01 |
| 2026-02-13 | rain known | 0 | 0.01 | 0.01 |
| 2026-02-14 | one day ahead | 0 | 0.01 | 0.01 |
| 2026-02-14 | rain known | 0 | 0.01 | 0.01 |
| 2026-02-15 | one day ahead | 0 | 0.61 | 0.58 |
| 2026-02-15 | rain known | 0 | 0.03 | 0.03 |
| 2026-02-16 | one day ahead | 1 | 0.62 | 0.62 |
| 2026-02-16 | rain known | 1 | 0.42 | 0.46 |
| 2026-02-17 | one day ahead | 1 | 0.41 | 0.42 |
| 2026-02-17 | rain known | 1 | 0.44 | 0.44 |
| 2026-02-19 | one day ahead | 1 | 0.25 | 0.26 |
| 2026-02-19 | rain known | 1 | 0.42 | 0.42 |
| 2026-02-20 | one day ahead | 1 | 0.13 | 0.12 |
| 2026-02-20 | rain known | 1 | 0.24 | 0.23 |
| 2026-02-21 | one day ahead | 0 | 0.13 | 0.12 |
| 2026-02-21 | rain known | 0 | 0.12 | 0.12 | 

