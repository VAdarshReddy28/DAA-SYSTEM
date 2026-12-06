from __future__ import annotations

from collections import defaultdict
import math

from app.algorithms.common import AppointmentRequest, ScheduleContext, Slot, slot_waiting_minutes


def check_hard_constraints(
    chromosome: list[Slot | None],
    ctx: ScheduleContext,
) -> tuple[bool, int, list[str]]:
    """
    Validate all hard constraints on a chromosome:
    1. No overlapping doctor appointments (including existing confirmed appointments).
    2. No appointment outside doctor availability.
    3. No incompatible doctor department assignment.
    4. No duplicate appointment allocation (enforced by 1 gene per request).
    5. Respect doctor max daily appointments.
    6. No loss of emergency priority (unscheduled emergency when non-emergency holds a feasible slot).
    """
    violations = 0
    details: list[str] = []

    doctor_day_slots: dict[tuple[int, object], list[tuple[int, int]]] = defaultdict(list)
    for doc_id, day_map in ctx.existing_confirmed.items():
        for d, ranges in day_map.items():
            doctor_day_slots[(doc_id, d)].extend(ranges)

    unscheduled_emergencies: list[AppointmentRequest] = []
    scheduled_non_emergencies_by_dept: dict[int, list[tuple[AppointmentRequest, Slot]]] = defaultdict(list)

    for req, slot in zip(ctx.requests, chromosome):
        if slot is None:
            if req.is_emergency:
                unscheduled_emergencies.append(req)
            continue

        # 3. Department compatibility
        doc_info = ctx.doctors_by_id.get(slot.doctor_id)
        if not doc_info or doc_info["department_id"] != req.department_id:
            violations += 1
            details.append(f"Incompatible department for {req.reference_code}.")

        # 2. Availability bounds
        avail_blocks = ctx.availability_blocks.get((slot.doctor_id, slot.day_of_week), [])
        in_avail = any(
            slot.start_minute >= b_start and slot.end_minute <= b_end
            for b_start, b_end in avail_blocks
        )
        if not in_avail:
            violations += 1
            details.append(f"Slot outside doctor availability for {req.reference_code}.")

        # 1. Overlap check
        key = (slot.doctor_id, slot.slot_date)
        for ex_start, ex_end in doctor_day_slots[key]:
            if slot.start_minute < ex_end and slot.end_minute > ex_start:
                violations += 1
                details.append(f"Overlapping booking for doctor {slot.doctor_id} on {slot.slot_date}.")
                break
        doctor_day_slots[key].append((slot.start_minute, slot.end_minute))

        if not req.is_emergency:
            scheduled_non_emergencies_by_dept[req.department_id].append((req, slot))

    # 5. Max daily appointments
    for (doc_id, d), intervals in doctor_day_slots.items():
        max_daily = ctx.doctors_by_id.get(doc_id, {}).get("max_daily_appointments", 14)
        if len(intervals) > max_daily:
            violations += len(intervals) - max_daily
            details.append(f"Doctor {doc_id} exceeded max daily limit on {d}.")

    # 6. Emergency priority check: if an emergency has candidate slots and a non-emergency took one
    for em in unscheduled_emergencies:
        em_candidates = ctx.candidate_slots_by_appt.get(em.id, [])
        if not em_candidates:
            continue
        em_slot_keys = {(s.doctor_id, s.slot_date, s.start_minute) for s in em_candidates}
        for _, non_em_slot in scheduled_non_emergencies_by_dept.get(em.department_id, []):
            if (non_em_slot.doctor_id, non_em_slot.slot_date, non_em_slot.start_minute) in em_slot_keys:
                violations += 1
                details.append(f"Emergency {em.reference_code} displaced by lower-priority appointment.")
                break

    return violations == 0, violations, details


def evaluate_schedule(
    chromosome: list[Slot | None],
    ctx: ScheduleContext,
    execution_time_ms: float = 0.0,
) -> dict:
    """
    Compute comprehensive fitness score and scheduling metrics.
    Higher fitness_score is strictly better.
    """
    is_valid, violations, _ = check_hard_constraints(chromosome, ctx)

    total = len(ctx.requests)
    scheduled_count = 0
    unscheduled_count = 0
    emergency_total = 0
    emergency_scheduled = 0
    wait_times: list[int] = []

    # Track total workload per active doctor (existing confirmed + newly assigned)
    workload: dict[str, int] = {
        info["name"]: 0 for info in ctx.doctors_by_id.values()
    }
    doc_id_to_name = {doc_id: info["name"] for doc_id, info in ctx.doctors_by_id.items()}
    for doc_id, day_map in ctx.existing_confirmed.items():
        name = doc_id_to_name.get(doc_id)
        if name:
            workload[name] += sum(len(v) for v in day_map.values())

    fitness = 0.0

    for req, slot in zip(ctx.requests, chromosome):
        if req.is_emergency:
            emergency_total += 1

        prio_factor = req.priority_score / 25.0  # normal=1.0, high=2.0, urgent=3.0, emergency=4.0, low=0.4

        if slot is None:
            unscheduled_count += 1
            # Penalty for leaving request unscheduled (heaviest for emergencies)
            fitness -= 220.0 * prio_factor
            continue

        scheduled_count += 1
        if req.is_emergency:
            emergency_scheduled += 1
            fitness += 520.0
        else:
            fitness += 140.0 * prio_factor

        wait_min = slot_waiting_minutes(req, slot)
        wait_times.append(wait_min)

        # Waiting time penalty (scaled in 15-min units, weighted by priority)
        wait_units = wait_min / 15.0
        if req.is_emergency:
            fitness -= wait_units * 3.5
        else:
            fitness -= wait_units * (0.9 * prio_factor)

        # Preferred time & date alignment bonus
        if slot.slot_date == req.preferred_date:
            fitness += 18.0
            pref_min = req.preferred_time.hour * 60 + req.preferred_time.minute
            if abs(slot.start_minute - pref_min) <= 30:
                fitness += 22.0

        # Preferred doctor bonus / switch penalty
        if req.preferred_doctor_id:
            if slot.doctor_id == req.preferred_doctor_id:
                fitness += 28.0
            else:
                fitness -= 10.0

        dname = doc_id_to_name.get(slot.doctor_id)
        if dname:
            workload[dname] = workload.get(dname, 0) + 1

    # Workload balance across doctors
    loads = list(workload.values())
    if len(loads) > 1:
        mean_load = sum(loads) / len(loads)
        variance = sum((x - mean_load) ** 2 for x in loads) / len(loads)
        std_dev = math.sqrt(variance)
    else:
        std_dev = 0.0

    # Reward balanced doctor utilization
    fitness -= std_dev * 24.0

    # Hard constraint penalty (must always be 0 for repaired chromosomes)
    if not is_valid:
        fitness -= violations * 10000.0

    avg_wait = round(sum(wait_times) / len(wait_times), 2) if wait_times else 0.0
    max_wait = max(wait_times) if wait_times else 0

    return {
        "total_appointments": total,
        "scheduled_count": scheduled_count,
        "unscheduled_count": unscheduled_count,
        "emergency_total_count": emergency_total,
        "emergency_scheduled_count": emergency_scheduled,
        "avg_waiting_time_minutes": avg_wait,
        "max_waiting_time_minutes": max_wait,
        "workload_std_dev": round(std_dev, 3),
        "workload_distribution": workload,
        "execution_time_ms": round(execution_time_ms, 3),
        "conflicts_count": violations,
        "fitness_score": round(fitness, 2),
    }
