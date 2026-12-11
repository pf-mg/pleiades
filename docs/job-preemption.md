# Job interruption and resume

Requirement 14. A job of a person inside the quota does not wait behind jobs of people over the quota. The gateway
interrupts one of those jobs, runs the waiting job, and resumes the interrupted job later from what it already wrote.

## How it works

1. `JobBroker.preempt_once` runs next to the dispatcher (every 0.5 s or when a job arrives). It reads the queued jobs
   with priority below `LOW_PRIORITY` (inside the quota) and the load of every connected worker.
2. `server.scheduler.preemption.plan_preemptions` returns the victims. A victim is a `running` job with priority
   `LOW_PRIORITY` or higher on a worker that serves the waiting job's model, where freeing its slot lets the waiting
   job run (worker capacity and per-model concurrency). Among the candidates, the job that started last is taken,
   because it has the least output to redo. One victim per waiting job, and slots already being freed are counted.
3. The server sends `preempt` to the worker. The worker stops the generation and answers `preempted` with the last
   `seq` it sent. If it does not answer within 30 s the job may be asked again.
4. The broker stores the output as a checkpoint (`job_checkpoints`) and puts the job back in the queue
   (`state = queued`, same priority, no failure counted, `error_code = preempted`). The waiting job is claimed first
   because of its priority.
5. When a slot is free the job is assigned again with a `resume` object:
   `{"text", "reasoning", "next_seq", "chunks"}`. The worker continues the answer and numbers its chunks from
   `next_seq`. The broker discards any chunk whose `seq` it already accepted.
6. The client keeps its connection. While the job is interrupted the gateway sends `: ping` SSE comments every 15 s
   (`keepalive_seconds` of the `pleiades/*` router entries). The client sees only the new text after the resumed one.
7. When the request ends, the checkpoints of the job are deleted. The answer is not kept.

The same resume path serves a worker that fails after sending output (`error`, lost connection, expired lease): the
job goes back to the queue under the retry schedule (10, 30 and 90 s) and resumes from the checkpoint. Before this
task such a job was cancelled and the request failed.

Checkpoints are written about once a second and always before the job leaves a worker. The request keeps the full
text in memory, so a resume does not depend on the last write.

## Retries belong to the queue

The `pleiades/*` entries pushed to the router have `num_retries: 0`. The router no longer repeats a request that
failed, for example a request over the quota that waited with `PLEIADES_OVER_QUOTA_MODE=wait` and timed out. Each
request creates one job. Retrying is done by the queue, with the schedule above.

## Differences in a resumed answer

* The resumed text may differ from what an uninterrupted run would produce. The model continues from a prefix, not
  from its internal state, and sampling is not replayed.
* The context cache of the runtime is lost. The prompt and the prefix are processed again. Usage is reported as the
  whole answer: the earlier output counts as completion tokens (estimated by chunk count, one chunk per generated
  piece) and is taken out of the prompt tokens of the resumed run.
* `max_tokens` is reduced by the chunks already sent, so the whole answer keeps the requested limit.
* A job that had sent only reasoning (no answer text yet) restarts the answer. A reasoning model may think again, so
  the client can receive reasoning text twice.
* A job interrupted by the worker restarting loses nothing that reached the server. Text still in the runtime and
  not yet sent is generated again.

## Result by runtime

| Runtime | Resume method | Result |
| --- | --- | --- |
| Ollama | The prefix is sent as the last `assistant` message of `/api/chat`. | Checked against a local Ollama with `qwen2.5-coder:7b` (2026-12-11): the model continued the counting from the prefix (`1, 2, ..., 6,` continued with `7, 8, ...`). |
| vLLM | The prefix is the last `assistant` message, with `continue_final_message: true` and `add_generation_prompt: false`. | Request body checked by unit test. Not run against a real vLLM server, because none is installed on the test machine. |

The end-to-end check `scripts/e2e-preemption.py` uses a fake worker and covers the protocol, the queue and the SSE
comments through the gateway.
