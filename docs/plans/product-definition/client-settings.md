# Step 3: the client settings use the Product Definition's words

The Captain approved this plan on 2026-12-27. It was first set to follow Monday's first A&P requests; he asked why the
same day, no reason held, and it started then. A change to the plan itself goes back to him.

What each Operator is allowed to do stays exactly the same. Only names change, in `customer.yaml` and the programs that
read it.

| In the settings today                         | Becomes                                                  |
| --------------------------------------------- | -------------------------------------------------------- |
| `entitlements`, `exposure`                    | Permissions                                              |
| `exposure_ceiling`                            | Permission limit: the most a permission can be raised to |
| `autonomous` / `confirm` / `draft_for_review` | Handles it / Asks first / Prepares it                    |
| `users[].role: principal`                     | Administrator                                            |
| `seat.product`: `operator` and `hosted-agent` | One product, Operator                                    |
| `channel`, for people                         | Communication channel                                    |
| `memory.user_profile_enabled`                 | Relationships                                            |
| `per_job_cap_usd`, `machine.lane_memory_mb`   | Cap per task, memory per kind of work                    |

Dollar limits keep their amounts. `refused` stays. "Surfaces it" waits until the product can enforce it.

## Order

1. **Teach the programs both sets of names.** The settings files do not change.
2. **Prove nothing moved.** For all eight Operators, compare what the old and new files allow. Any difference stops the
   work.
3. **Change the files, one Operator at a time:** `ap-staging`, then `ashton-price-marketing`, then `ashton-price`, only
   with no task running. The five paused Operators change on file and read the new names when brought back.
4. **Remove the old names** once every Operator reads the new ones.

## Must never happen

- An Operator gains or loses a permission.
- A client's request is held up or lost.
- An Operator cannot start because it does not know a name.

The way back is the old file, which the programs read until the last step.

## Limits

- A&P's own Operator changes only while it has no task running.
- The Product session agrees each change: the files sit under `operator/`, which it is changing (#4914, #4921).

Not in this step: the console's database, the Record, and the ops workspace's own settings (`alignment.md`, later steps).
