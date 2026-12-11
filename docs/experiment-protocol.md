# Namespace access forecasting experiment protocol

Predict whether a namespace will receive at least one access in the next four weeks using its access counts from the previous four completed weeks. Run the same experiment separately for Pop1 and Pop2. The prediction unit is one namespace at one weekly decision time.

## Prediction windows

At the end of week index `t`, use the four ordered access counts from `t−3` through `t`. Set the binary target to 1 if any access count from `t+1` through `t+4` is positive, and to 0 otherwise. Derive this target from the next four access counts. The source target matrix records same-week activity, as described in the [data audit](data-audit.md).

Assign each prediction by its full target window. For a split covering inclusive week indices `[a, b]`, keep decision indices from `max(3, a−1)` through `b−4`, inclusive. Every retained decision therefore has four observed history weeks and satisfies `a ≤ t+1 ≤ t+4 ≤ b`. History may extend into a preceding split because those counts are already observable at decision time. Exclude decisions whose target windows straddle a boundary.

## Chronological splits

All ranges are inclusive. The numbers in brackets are zero-based indices in each population. Week labels are preserved from the source, including week 00 where it occurs.

| Population | Split | Assigned weeks | Decision weeks | Weeks covered by retained targets | Decisions per namespace |
| --- | --- | --- | --- | --- | ---: |
| Pop1 | Training | 39_2013 to 01_2014 [0–15] | 42_2013 to 50_2013 [3–11] | 43_2013 to 01_2014 [4–15] | 9 |
| Pop1 | Validation | 02_2014 to 09_2014 [16–23] | 01_2014 to 05_2014 [15–19] | 02_2014 to 09_2014 [16–23] | 5 |
| Pop1 | Final test | 10_2014 to 17_2014 [24–31] | 09_2014 to 13_2014 [23–27] | 10_2014 to 17_2014 [24–31] | 5 |
| Pop2 | Training | 27_2013 to 50_2013 [0–23] | 30_2013 to 46_2013 [3–19] | 31_2013 to 50_2013 [4–23] | 17 |
| Pop2 | Validation | 51_2013 to 09_2014 [24–35] | 50_2013 to 05_2014 [23–31] | 51_2013 to 09_2014 [24–35] | 9 |
| Pop2 | Final test | 10_2014 to 21_2014 [36–47] | 09_2014 to 17_2014 [35–43] | 10_2014 to 21_2014 [36–47] | 9 |

For example, Pop1's first final-test decision uses history indices 20–23 and predicts activity over 24–27. Its last final-test decision uses history indices 24–27 and predicts activity over 28–31. Both targets fit entirely within the assigned final-test block of 24–31. The first four training weeks in each population supply the initial history.

## Comparison and scoring

- **Historical access frequency.** Compute `f` as the fraction of the four history weeks with a positive count. Use `1 − (1 − f)^4` as the four-week probability estimate. This fixed baseline projects the observed frequency forward under a constant, independent weekly activity assumption.
- **Logistic regression.** Use L2-regularized logistic regression on the four ordered `log1p(access_count)` values. Standardize each lag using training rows only. Fit candidates with inverse regularization strength `C` in `{0.01, 0.1, 1, 10}` on training rows. Choose the highest validation PR-AUC, break ties by lower validation Brier score, then by smaller `C`. Freeze the selected training fit and its preprocessing before scoring the final test.
- **Metrics.** Use identical namespace-decision rows for both methods. Report PR-AUC using average precision, alongside the positive target rate as its reference level. Report Brier score as the mean squared difference between predicted probabilities and binary targets. Higher PR-AUC and lower Brier score are better. Report both metrics separately by population for validation and final test.

Later predictions may use counts newly observed by their decision week, with model parameters fixed. Namespaces can recur across splits because this experiment measures forecasting future activity for observed namespaces. Adjacent targets overlap and observations repeat within a namespace. Interpret the scores as descriptive results over the available periods, especially for Pop1's five final-test decision weeks.

## Downloaded data check

Verified the normalized `output/motta-weekly.csv` against the downloaded reference checkout at commit `3785df5e16dc2d6ac3be6e859626b8dc9bf9f075`. Pop1 contains 12,759 namespaces with 32 indexed weeks each. Pop2 contains 4,954 namespaces with 48 indexed weeks each. Each namespace has one row per week index and agrees with its population's source labels. Checked the history and target bounds for every retained decision index. Each split has both positive and negative targets.

| Population | Training rows | Validation rows | Final-test rows |
| --- | ---: | ---: | ---: |
| Pop1 | 114,831 | 63,795 | 63,795 |
| Pop2 | 84,218 | 44,586 | 44,586 |

## Object-level evaluation

Pop1 and Pop2 measure weekly namespace activity. The available metadata does not establish a one-to-one mapping from namespaces to S3 objects and supplies neither object creation times nor legal holds. Use synthetic object catalogs and access logs to evaluate object-level costs and policy decisions under controlled sizes, access patterns, holds, and retrieval-delay limits. Use AWS sandbox objects to evaluate tier transitions, restore behavior, and the charges observed in those tests. Report those results separately from namespace forecast scores.
