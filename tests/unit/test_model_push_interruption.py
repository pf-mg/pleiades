"""Interruption, resend and rollback to ``failed`` of a model push (spec worker-model-push-and-panel, Requirements
4.5-4.11), with the in-memory stores and a fake clock.
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from test_model_push_service import ADMIN, Env, run

from server.workers import protocol as proto

WINDOW_MINUTES = 30


@pytest.fixture()
def env() -> Env:
    return Env()


def start(env: Env):
    return run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN)).operation


def current(env: Env, op):
    return run(env.ops.get(op.id))


def pushes(env: Env) -> list:
    return [t for t in env.transport.sent if t[0] == "push"]


def test_a_disconnect_interrupts_an_active_push_and_a_reconnect_sends_it_again(env):
    op = start(env)
    run(env.service.on_progress("w1", proto.ModelPushProgress("qwen3:8b", 10, 100)))
    run(env.service.on_worker_disconnected("w1"))
    interrupted = current(env, op)
    assert interrupted.state == "interrupted" and interrupted.interrupted_at == env.clock.now
    assert interrupted.bytes_done == 10  # the figures stay for the Panel
    env.clock.advance(minutes=5)
    run(env.service.on_worker_connected("w1"))
    again = current(env, op)
    assert again.state == "requested" and again.retries == 1 and again.interrupted_at is None
    assert again.progress_at == env.clock.now  # the stall clock restarts at the resend
    assert len(pushes(env)) == 2 and pushes(env)[1] == ("push", "w1", "qwen3:8b", None)
    # The same push goes on after the resend: progress and completion work as before.
    run(env.service.on_progress("w1", proto.ModelPushProgress("qwen3:8b", 50, 100)))
    run(env.service.on_push_result("w1", proto.ModelPushResult("qwen3:8b", "completed")))
    assert current(env, op).state == "completed"


def test_a_push_is_sent_again_at_most_three_times_and_then_fails_as_worker_lost(env):
    op = start(env)
    for expected in (1, 2, 3):
        run(env.service.on_worker_disconnected("w1"))
        run(env.service.on_worker_connected("w1"))
        assert (current(env, op).state, current(env, op).retries) == ("requested", expected)
    assert len(pushes(env)) == 4  # the first send and three resends
    run(env.service.on_worker_disconnected("w1"))
    run(env.service.on_worker_connected("w1"))
    failed = current(env, op)
    assert (failed.state, failed.result_code) == ("failed", "worker_lost")
    assert len(pushes(env)) == 4
    event = [e for e in env.audit.events if e.action == "worker.model_push_failed"][0]
    assert event.actor == "system" and event.details["code"] == "worker_lost"


def test_a_reconnect_after_the_window_fails_the_push_and_sends_nothing(env):
    op = start(env)
    run(env.service.on_worker_disconnected("w1"))
    env.clock.advance(minutes=WINDOW_MINUTES, seconds=1)
    run(env.service.on_worker_connected("w1"))
    assert (current(env, op).state, current(env, op).result_code) == ("failed", "worker_lost")
    assert len(pushes(env)) == 1


def test_a_reconnect_at_the_edge_of_the_window_still_resends(env):
    op = start(env)
    run(env.service.on_worker_disconnected("w1"))
    env.clock.advance(minutes=WINDOW_MINUTES)
    run(env.service.on_worker_connected("w1"))
    assert current(env, op).state == "requested"


def test_the_sweep_fails_an_interrupted_push_only_after_the_window(env):
    op = start(env)
    run(env.service.on_worker_disconnected("w1"))
    env.clock.advance(minutes=WINDOW_MINUTES)
    run(env.service.sweep(env.clock.now))
    assert current(env, op).state == "interrupted"
    env.clock.advance(seconds=1)
    run(env.service.sweep(env.clock.now))
    assert (current(env, op).state, current(env, op).result_code) == ("failed", "worker_lost")


def test_a_gateway_restart_interrupts_every_active_push_and_keeps_the_original_interruption_time(env):
    env.workers.add("w2")
    env.transport.connected.add("w2")
    first, second = start(env), run(env.service.push("w2", "qwen3:8b", [], actor=ADMIN)).operation
    run(env.service.on_progress("w2", proto.ModelPushProgress("qwen3:8b", 1, 2)))
    run(env.service.on_worker_disconnected("w1"))
    stamp = current(env, first).interrupted_at
    env.clock.advance(minutes=10)
    run(env.service.on_boot())
    assert current(env, first).state == "interrupted" and current(env, first).interrupted_at == stamp
    assert current(env, second).state == "interrupted" and current(env, second).interrupted_at == env.clock.now
    # They are sent again when the workers come back, within the window counted from each interruption.
    env.clock.advance(minutes=21)  # 31 minutes after the first one, 21 after the second
    run(env.service.on_worker_connected("w1"))
    run(env.service.on_worker_connected("w2"))
    assert current(env, first).state == "failed" and current(env, second).state == "requested"


def test_a_removal_that_was_sent_fails_as_worker_lost_on_disconnect_and_on_restart(env):
    env.transport.installed = frozenset({"a:1", "b:1"})
    one = run(env.service.remove("w1", "a:1", actor=ADMIN)).operation
    run(env.service.on_worker_disconnected("w1"))
    assert (current(env, one).state, current(env, one).result_code) == ("failed", "worker_lost")
    two = run(env.service.remove("w1", "b:1", actor=ADMIN)).operation
    run(env.service.on_boot())
    assert (current(env, two).state, current(env, two).result_code) == ("failed", "worker_lost")


def test_an_unanswered_removal_fails_by_timeout(env):
    env.transport.installed = frozenset({"a:1"})
    op = run(env.service.remove("w1", "a:1", actor=ADMIN)).operation
    env.clock.advance(minutes=4)
    run(env.service.sweep(env.clock.now))
    assert current(env, op).state == "requested"
    env.clock.advance(minutes=1)
    run(env.service.sweep(env.clock.now))
    assert (current(env, op).state, current(env, op).result_code) == ("failed", "timeout")


def test_the_gateway_fails_a_push_that_stalls_for_five_minutes_and_tells_the_worker_to_stop(env):
    op = start(env)
    run(env.service.on_progress("w1", proto.ModelPushProgress("qwen3:8b", 1, 100)))
    env.clock.advance(minutes=4, seconds=59)
    run(env.service.sweep(env.clock.now))
    assert current(env, op).state == "downloading"
    env.clock.advance(seconds=1)
    run(env.service.sweep(env.clock.now))
    stalled = current(env, op)
    assert (stalled.state, stalled.result_code) == ("failed", "stalled")
    assert ("cancel", "w1", "qwen3:8b") in env.transport.sent
    assert [e.actor for e in env.audit.events if e.action == "worker.model_push_failed"] == ["system"]


def test_a_push_older_than_four_hours_fails_by_timeout_even_with_recent_progress(env):
    op = start(env)
    for _ in range(49):  # progress every 5 minutes minus a second keeps the stall rule quiet
        env.clock.advance(minutes=4, seconds=59)
        run(env.service.on_progress("w1", proto.ModelPushProgress("qwen3:8b", 1, 100)))
        run(env.service.sweep(env.clock.now))
    assert current(env, op).state == "failed" and current(env, op).result_code == "timeout"


def test_a_healthy_push_is_left_alone_by_the_sweep(env):
    op = start(env)
    run(env.service.on_progress("w1", proto.ModelPushProgress("qwen3:8b", 1, 100)))
    before = current(env, op)
    env.clock.advance(minutes=2)
    run(env.service.sweep(env.clock.now))
    assert current(env, op) == before


def test_cancel_of_an_interrupted_push_ends_it_without_a_message_to_the_absent_worker(env):
    op = start(env)
    run(env.service.on_worker_disconnected("w1"))
    run(env.service.cancel("w1", op.id, actor=ADMIN))
    assert current(env, op).state == "cancelled"
    assert not [t for t in env.transport.sent if t[0] == "cancel"]
    run(env.service.on_worker_connected("w1"))  # nothing is sent for a cancelled push
    assert len(pushes(env)) == 1


def test_a_resend_that_cannot_be_delivered_leaves_the_push_interrupted_for_the_next_reconnect(env):
    op = start(env)
    run(env.service.on_worker_disconnected("w1"))
    env.transport.accept = False
    run(env.service.on_worker_connected("w1"))
    stuck = current(env, op)
    assert stuck.state == "interrupted" and stuck.retries == 1
    env.transport.accept = True
    run(env.service.on_worker_connected("w1"))
    assert current(env, op).state == "requested" and current(env, op).retries == 2


def test_a_store_never_rewrites_a_finished_operation(env):
    op = start(env)
    run(env.service.on_push_result("w1", proto.ModelPushResult("qwen3:8b", "completed")))
    done = current(env, op)
    assert run(env.ops.save(replace(done, state="failed", result_code="late"))) is None
    assert current(env, op).state == "completed"
