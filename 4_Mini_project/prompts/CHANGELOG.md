# Prompt changes

## schedule_prompt_v1.txt -> schedule_prompt_v2.txt  (the ONE prompt change)

Added a single rule to the schedule prompt:

> The schedule must contain exactly vehicle_count entries: one per vehicle, no duplicates.
> Before answering, check that your list has vehicle_count entries and the same vehicle_ids as the input.

Nothing else changed (same payload, same model, same temperature).
Hypothesis: the model will skip or duplicate fewer vehicles, so fewer schedules are rejected by the
vehicle_id match check. Results of re-testing are recorded in `test-log.md` and the README.
