# Job retries

Requirements 7.11 and 7.12. The rule lives in `server/scheduler/retry.py` and is applied by every path
that takes a job away from a worker.

## Schedule

`jobs.attempt` counts the failures a job already had. The job runs once and is retried at most three
times, after 10, 30 and 90 seconds. Each retry sets `not_before` to the failure time plus the delay,
clears `worker_id` and the lease, and the next claim may go to any eligible worker (the worker is chosen
again on every attempt). The failure that follows the third retry ends the job as `max_retries_exceeded`
(HTTP 502 for the client). The job keeps the id of the last worker and the last `error_code`.

| Failure number | `attempt` before | Result |
| --- | --- | --- |
| 1 | 0 | queued again after 10 s |
| 2 | 1 | queued again after 30 s |
| 3 | 2 | queued again after 90 s |
| 4 | 3 | `max_retries_exceeded` |

## Paths

* A worker `error` message: `PostgresJobQueue.fail`. The code decides, see below.
* A lease that expired: `PostgresJobQueue.requeue_expired`, with the code `lease_expired`.
* A worker that disconnected or missed three heartbeats: `WorkerHub` stores, with the code `worker_lost`.

## Errors that are retried

`runtime_unavailable`, `worker_lost`, `lease_expired` and `timeout`.

## Errors that are never retried

The job ends as `failed` on the first occurrence, even when the worker reports the error as retryable:

* `invalid_request`
* `model_not_found`
* `context_length_exceeded`
* `content_policy`

A code in neither list follows the `retryable` flag of the worker `error` message (default: not retried).
