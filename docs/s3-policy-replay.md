# Chronological S3 policy replay

This experiment compares object placement in S3 Standard and S3 Glacier Flexible Retrieval in `us-east-1`. Each method starts with the same inventory in Standard and receives the same time-ordered read and deletion events. It uses the same dated [AWS price snapshot and verification rules](aws-s3-benchmark-rates.md) throughout. The namespace forecasting experiment has its own data, commands, and results.

## Decisions and workloads

Decisions occur at UTC midnight, including the start of the replay. At a minute shared by a decision and workload events, the decision runs first. Events with the same timestamp retain their input order. Each policy can see the starting inventory, the time, and reads and deletions observed strictly before the decision. All methods use the adapter's size, retrieval-delay, and minimum-retention eligibility checks. Holds prevent moves. The remaining retention guarantee starts at the beginning of the replay and counts down with time. S3 Lifecycle moves are one-way in this comparison. Input deletions are processed even if they breach a supplied hold or retention guarantee.

| Method | When it requests an archive transition |
| --- | --- |
| Always Standard | Never. |
| Fixed object age | Once an object's creation age reaches 30 days. |
| Fixed inactivity | After 30 days without an observed read. For an object with no observed reads, count from replay start. |
| Cost-aware | After 30 days of observation, replay the previous 30 days of demand against a simulated restore cache. Repeat the estimated monthly demand for the archive class's 90-day minimum and add one transition fee. Move if that estimate is cheaper than Standard over the same period. |

The 10-day hand workload contains four 1 GiB objects. Fixed age moves two into Glacier at the start. One has three reads with waits of 300, 240, and 0 minutes, sharing one restore. It is deleted on day 2, leaving 88 days of payload minimum to charge. The other archive object survives to the end with 80 days remaining. A hold and a 30-minute retrieval limit keep the other two objects in Standard.

The seeded generated workload covers 150 days and 60 objects. It crosses 64 KiB, 1 GiB, and 100 GiB objects with daily reads, weekly bursts, a seasonal burst, reads every 21 days, and sparse reads. Within each combination it varies initial age, retention, delay limits, holds, and whether a deletion occurs. The exported input records the seed, exact event stream, and starting inventory.

## Outcomes and accounting

The engine uses Standard restores with a deterministic 300-minute wait and a temporary copy that lasts two days from availability. The first read after expiration starts a new restore. Reads arriving during the wait share the pending restore. Reads during the copy's availability reuse it immediately. A deletion before readiness cancels waiting reads, counts them as missed targets, and reverses their GET charges. The dispatched restore and retrieval charges remain. A completed read misses its target when the modeled wait exceeds the object's limit. With a deterministic wait equal to the eligibility threshold, eligible moves generally meet that threshold. This experiment has no restore latency distribution.

Recurring payload and metadata storage accrue by minute using a 30-day month. Charges for GETs, restore requests, retrieved bytes, and transitions use the shared adapter rates. Restores retrieve the full object. Temporary copy storage accrues at the Standard rate for minutes the copy is available, with no extra storage charged while the restore is pending. The replay accrues successful GET charges for demand submitted within the window, including a read whose scheduled response is beyond replay end. Replay metrics include the scheduled wait for such reads. There are no new reads or decisions after replay end.

A deletion from Glacier before the 90-day minimum adds a prorated early-exit **payload** charge. An object still in Glacier at the end has an outstanding payload commitment from the cutoff through its minimum billing date. Any already dispatched restore also carries the remaining temporary storage obligation beyond the cutoff. The report shows **accrued cost** and **cost including outstanding commitments** separately. A terminal commitment is a modeled continuation, with no assumed mass deletion at the cutoff. Storage beyond billing minima, future restores, delivery charges, discounts, and additional early-exit metadata charges are outside this model.

## Outputs

| File | Contents |
| --- | --- |
| `summary.csv` | One row per workload and method with component costs, accrued and commitment-inclusive totals, transitions, restores, copy hits, waits, missed retrieval targets, cancellations, separate breach counts, and blocked attempts and objects by reason. |
| `events.json` | Per-method transition, restore, read, deletion, blocked-attempt, and violation details with minute offsets. |
| `workloads.json` | Both workload inputs, seed, run settings, and the exact pricing snapshot. |
| `violations.csv` | One row per breach or violation, with the method, object, UTC timestamp, triggering source, rule, initial class, and class and provenance at the time of the event. |

## Counter audit

The previous `policy_violations` column counted each hold or retention rule breached by an input deletion. The new `workload_retention_breaches` and `workload_hold_breaches` columns count those input-driven breaches separately. `policy_action_violations` counts failed constraint checks on executed policy actions. A blocked attempt has no executed move.

For seed 42, the hand workload has one workload retention breach per method. The input deletes `early-exit` at minute 2,880, December 13, 2026 at 00:00 UTC, before the initial 180-day retention guarantee. Fixed age moved it into Glacier. The other methods still had it in its initial Standard class when the deletion arrived.

The generated workload has 15 workload retention breaches per method, all at minute 136,800, March 16, 2027 at 00:00 UTC. These are replica 0 of each combination of size and access pattern, all with an initial 180-day retention guarantee and a deletion on day 95. At deletion, 0, 10, 4, and 6 of those objects were in policy-caused Glacier under always-Standard, fixed age, fixed inactivity, and cost-aware, respectively. Both workloads have zero workload hold breaches and zero policy-action violations. The explicit per-object traces are in `violations.csv`.

The previous `blocked_transitions` counted attempts. The new `blocked_transition_attempts` preserves those counts and `distinct_blocked_objects` counts unique objects across all reasons. Each attempt is assigned its first failing check in order of hold, retrieval delay, minimum size, then remaining retention. The summary also reports attempts and distinct objects for each reason. An object can count under more than one reason if its first failing check changes over time.

For generated fixed age, 10 of 60 objects moved. Another 50 encountered 6,855 blocked daily attempts across the run. The attempts were 2,250 on hold, 2,250 over the retrieval-delay limit, 1,005 below the size threshold, and 1,350 with insufficient remaining retention. The distinct-object counts for those reasons were 15, 15, 10, and 10.

In the hand fixed-age trace, the read at minute 1,440 starts the restore, which becomes available at 1,740. The read at 1,500 shares the pending restore. The read at 1,800 reuses the ready copy before the deletion at 2,880. Those reads wait 300, 240, and 0 minutes, for 540 minutes total, one restore, and one restored-copy hit.
