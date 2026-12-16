# T-149 training runtime controls

`TrainingRunManager` provides a cooperative lifecycle for future trainers:
queued/running/cancelled/completed/failed states, cancel requests checked at
each step, metric and log events, and immutable checkpoint metadata. Checkpoint
bytes are written through a temporary file, fsynced, hashed and atomically
renamed. Failure cleanup removes only the run's validated checkpoint keys.

The implementation does not execute a model, measure quality or retain real
weights in this node; tests use synthetic bytes and temporary directories.
