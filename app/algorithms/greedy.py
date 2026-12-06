from __future__ import annotations

from collections import defaultdict
import time as time_mod

from app.algorithms.common import (
    ScheduleContext,
    Slot,
    build_schedule_context,
    diagnose_unscheduled_reason,
    persist_schedule_result,
    slot_waiting_minutes,
)
from app.algorithms.fitness import evaluate_schedule


def solve_greedy(ctx: ScheduleContext) -> tuple[list[Slot | None], dict]:
    """
    Deterministic Greedy Scheduling Algorithm:
    1. Orders eligible requests by emergency flag, priority score, preferred timestamp, and ID.
    2. Iterates through each request and evaluates all feasible candidate slots
       (department-compatible, inside doctor availability, respecting duration & max daily limit,
       and avoiding any overlap with confirmed or already-allocated slots).
    3. Selects the earliest feasible slot (tie-breaking on preferred doctor, then lowest doctor ID).
    """
    t0 = time_mod.perf_counter()

    # Deterministic priority ordering
    indexed_reqs = sorted(
        enumerate(ctx.requests),
        key=lambda item: (
            not item[1].is_emergency,
            -item[1].priority_score,
            item[1].preferred_date,
            item[1].preferred_time,
            item[1].created_at,
            item[1].id,
        ),
    )

    occupied: dict[tuple[int, object], list[tuple[int, int]]] = defaultdict(list)
    daily_counts: dict[tuple[int, object], int] = dict(ctx.existing_daily_counts)

    for doc_id, day_map in ctx.existing_confirmed.items():
        for d, ranges in day_map.items():
            occupied[(doc_id, d)].extend(ranges)

    chromosome: list[Slot | None] = [None] * len(ctx.requests)

    for orig_idx, req in indexed_reqs:
        candidates = ctx.candidate_slots_by_appt.get(req.id, [])
        feasible: list[tuple[tuple, Slot]] = []

        for slot in candidates:
            key = (slot.doctor_id, slot.slot_date)
            max_daily = ctx.doctors_by_id[slot.doctor_id]["max_daily_appointments"]
            if daily_counts.get(key, 0) >= max_daily:
                continue

            overlaps = any(
                slot.start_minute < ex_end and slot.end_minute > ex_start
                for ex_start, ex_end in occupied[key]
            )
            if overlaps:
                continue

            wait_min = slot_waiting_minutes(req, slot)
            pref_doc_penalty = 0 if (not req.preferred_doctor_id or slot.doctor_id == req.preferred_doctor_id) else 1
            # Greedy chooses earliest feasible slot (min wait), preferring requested doctor, deterministic doctor_id
            score_tuple = (
                wait_min,
                pref_doc_penalty,
                slot.slot_date,
                slot.start_minute,
                slot.doctor_id,
            )
            feasible.append((score_tuple, slot))

        if feasible:
            feasible.sort(key=lambda x: x[0])
            chosen = feasible[0][1]
            chromosome[orig_idx] = chosen
            key = (chosen.doctor_id, chosen.slot_date)
            occupied[key].append((chosen.start_minute, chosen.end_minute))
            daily_counts[key] = daily_counts.get(key, 0) + 1

    elapsed_ms = (time_mod.perf_counter() - t0) * 1000.0
    metrics = evaluate_schedule(chromosome, ctx, execution_time_ms=elapsed_ms)
    return chromosome, metrics


def run_greedy_scheduler(
    triggered_by_user_id: int | None = None,
    commit: bool = True,
    include_unscheduled: bool = True,
    horizon_days: int = 7,
    save_result: bool = True,
) -> dict:
    ctx = build_schedule_context(
        horizon_days=horizon_days,
        include_unscheduled=include_unscheduled,
    )
    chromosome, metrics = solve_greedy(ctx)

    assignments = {req.id: slot for req, slot in zip(ctx.requests, chromosome)}
    unscheduled_details = [
        {
            "reference_code": req.reference_code,
            "priority": req.priority,
            "reason": diagnose_unscheduled_reason(req, ctx),
        }
        for req, slot in zip(ctx.requests, chromosome)
        if slot is None
    ]

    result_row = None
    if save_result:
        result_row = persist_schedule_result(
            ctx=ctx,
            assignments=assignments,
            metrics=metrics,
            algorithm_name="greedy",
            triggered_by_user_id=triggered_by_user_id,
            commit_appointments=commit,
            is_simulation=not commit,
            parameters={"horizon_days": horizon_days, "include_unscheduled": include_unscheduled},
        )

    return {
        "context": ctx,
        "chromosome": chromosome,
        "assignments": assignments,
        "metrics": metrics,
        "unscheduled_details": unscheduled_details,
        "result": result_row,
    }
