# Step 3: the client settings use the Product Definition's words

The Captain approved this plan on 2026-12-27. It was first set to follow Monday's first A&P requests; he asked why the
same day, no reason held, and it started then. A change to the plan itself goes back to him.

What each Operator is allowed to do stays exactly the same. Only names change, in `customer.yaml` and the programs that
read it.

| In the settings today                          | In the file from step 3                           |
| ---------------------------------------------- | ------------------------------------------------- |
| `personas[].entitlements`                      | `personas[].permissions`                          |
| `entitlements.exposure`                        | `permissions.set`: what the client allows         |
| `entitlements.exposure_ceiling`                | `permissions.limit`: the most it can be raised to |
| `autonomous` / `confirm` / `draft_for_review`  | `handles_it` / `asks_first` / `prepares_it`       |
| `users[].role: principal`                      | `administrator`                                   |
| `people[].channel`                             | `people[].communication_channel`                  |
| `memory.user_profile_enabled`                  | `memory.relationships_enabled`                    |
| `personas[].skills[].settings.per_job_cap_usd` | `per_task_cap_usd`                                |
| `machine.lane_memory_mb`                       | `machine.work_memory_mb`                          |
| `seat.product: hosted-agent`                   | `operator`                                        |

Dollar limits keep their amounts. `refused` stays. "Surfaces it" waits until the product can enforce it.

## Order

1. **Teach the programs both sets of names.** One translation where the file is read, so every program sees what it sees
   today. The settings files do not change.
2. **Prove nothing moved.** For all eight Operators, compare what the old and new files allow, with and without a change
   the client saved (`exposure_override`). Any difference stops the work.
3. **Change the files, one Operator at a time:** `ap-staging`, then `ashton-price`, only with no task running. A merge
   publishes a file at once, and the publish is refused unless that seat runs a release that knows the new names. So a
   paused Operator, and `ashton-price-marketing` while it has no machine of its own, changes when it is brought up on a
   current release. The rewrite was run on copies of all eight files on 2026-12-27: no setting changes in any.
4. **Files accept only the new names,** once every Operator reads them. Stored client changes keep their meaning. The
   translation and the names inside the programs go with the code names, the last step in `alignment.md`.

## Must never happen

- An Operator gains or loses a permission.
- A client's request is held up or lost.
- An Operator cannot start because it does not know a name.

The way back is the old file first, then the older release. An older release on a new file reads every permission as
refused, so the release path refuses that order.

## Limits

- A&P's own Operator changes only while it has no task running.
- The Product session agrees each change: the files sit under `operator/`, which it is changing (#4914, #4921).

Not in this step: the console's database, the Record, and the ops workspace's own settings (`alignment.md`, later steps).
