from __future__ import annotations

from collections import defaultdict
import random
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
from app.algorithms.greedy import solve_greedy


def repair_chromosome(chromosome: list[Slot | None], ctx: ScheduleContext) -> list[Slot | None]:
    """
    Enforce all hard constraints on a chromosome:
    - Department compatibility & availability bounds
    - Zero overlaps with existing confirmed or peer genes
    - Respect max_daily_appointments
    - Preserve emergency priority (process emergencies first, and attempt recovery if unscheduled)
    """
    n = len(ctx.requests)
    repaired: list[Slot | None] = [None] * n

    occupied: dict[tuple[int, object], list[tuple[int, int]]] = defaultdict(list)
    daily_counts: dict[tuple[int, object], int] = dict(ctx.existing_daily_counts)

    for doc_id, day_map in ctx.existing_confirmed.items():
        for d, ranges in day_map.items():
            occupied[(doc_id, d)].extend(ranges)

    # Process emergencies first, then higher priority scores
    order = sorted(
        range(n),
        key=lambda i: (
            not ctx.requests[i].is_emergency,
            -ctx.requests[i].priority_score,
            ctx.requests[i].preferred_date,
            ctx.requests[i].preferred_time,
            i,
        ),
    )

    def _can_place(req_idx: int, slot: Slot) -> bool:
        req = ctx.requests[req_idx]
        doc_info = ctx.doctors_by_id.get(slot.doctor_id)
        if not doc_info or doc_info["department_id"] != req.department_id:
            return False
        avail_blocks = ctx.availability_blocks.get((slot.doctor_id, slot.day_of_week), [])
        if not any(slot.start_minute >= b_s and slot.end_minute <= b_e for b_s, b_e in avail_blocks):
            return False
        key = (slot.doctor_id, slot.slot_date)
        if daily_counts.get(key, 0) >= doc_info["max_daily_appointments"]:
            return False
        for ex_s, ex_e in occupied[key]:
            if slot.start_minute < ex_e and slot.end_minute > ex_s:
                return False
        return True

    for i in order:
        req = ctx.requests[i]
        gene = chromosome[i]
        if gene is not None and _can_place(i, gene):
            repaired[i] = gene
            key = (gene.doctor_id, gene.slot_date)
            occupied[key].append((gene.start_minute, gene.end_minute))
            daily_counts[key] = daily_counts.get(key, 0) + 1
            continue

        # If gene conflicted or emergency was None, recover using earliest feasible candidate
        candidates = ctx.candidate_slots_by_appt.get(req.id, [])
        if req.is_emergency or gene is not None:
            for cand in candidates:
                if _can_place(i, cand):
                    repaired[i] = cand
                    key = (cand.doctor_id, cand.slot_date)
                    occupied[key].append((cand.start_minute, cand.end_minute))
                    daily_counts[key] = daily_counts.get(key, 0) + 1
                    break

    return repaired


def _create_random_individual(ctx: ScheduleContext, rng: random.Random) -> list[Slot | None]:
    n = len(ctx.requests)
    indiv: list[Slot | None] = [None] * n

    # Emergencies always processed first, remaining shuffled for diversity
    emergencies = [i for i, r in enumerate(ctx.requests) if r.is_emergency]
    others = [i for i, r in enumerate(ctx.requests) if not r.is_emergency]
    rng.shuffle(others)
    order = emergencies + others

    for idx in order:
        req = ctx.requests[idx]
        cands = ctx.candidate_slots_by_appt.get(req.id, [])
        if not cands:
            continue
        # Sample from top candidate window biased toward reasonable waiting times
        top_k = min(len(cands), 18)
        ranked = sorted(cands, key=lambda s: slot_waiting_minutes(req, s))[:top_k]
        indiv[idx] = rng.choice(ranked)

    return repair_chromosome(indiv, ctx)


def _tournament_select(
    population: list[list[Slot | None]],
    fitnesses: list[float],
    rng: random.Random,
    k: int = 3,
) -> list[Slot | None]:
    indices = rng.sample(range(len(population)), min(k, len(population)))
    best_idx = max(indices, key=lambda idx: fitnesses[idx])
    return population[best_idx]


def _crossover(
    parent1: list[Slot | None],
    parent2: list[Slot | None],
    rng: random.Random,
) -> tuple[list[Slot | None], list[Slot | None]]:
    n = len(parent1)
    if n <= 1:
        return list(parent1), list(parent2)
    c1, c2 = [], []
    for g1, g2 in zip(parent1, parent2):
        if rng.random() < 0.5:
            c1.append(g1)
            c2.append(g2)
        else:
            c1.append(g2)
            c2.append(g1)
    return c1, c2


def _mutate(
    chromosome: list[Slot | None],
    ctx: ScheduleContext,
    rng: random.Random,
    mutation_rate: float,
) -> list[Slot | None]:
    mutated = list(chromosome)
    for i, req in enumerate(ctx.requests):
        if rng.random() < mutation_rate:
            cands = ctx.candidate_slots_by_appt.get(req.id, [])
            if cands:
                top_k = min(len(cands), 20)
                ranked = sorted(cands, key=lambda s: slot_waiting_minutes(req, s))[:top_k]
                mutated[i] = rng.choice(ranked)
    return mutated


def solve_genetic(
    ctx: ScheduleContext,
    population_size: int = 40,
    generations: int = 50,
    crossover_rate: float = 0.80,
    mutation_rate: float = 0.18,
    elite_size: int = 3,
    seed: int = 42,
) -> tuple[list[Slot | None], dict, list[dict]]:
    """
    Genetic Algorithm Optimization Engine:
    - Chromosome: list[Slot | None] aligned with ctx.requests
    - Initial population: Greedy seed + diverse randomized repaired individuals
    - Selection: Tournament selection
    - Crossover: Uniform gene crossover + hard-constraint repair
    - Mutation: Slot reassignment within feasible window + hard-constraint repair
    - Elitism: Preserves top elite_size individuals each generation
    """
    t0 = time_mod.perf_counter()
    rng = random.Random(seed)

    if not ctx.requests:
        elapsed_ms = (time_mod.perf_counter() - t0) * 1000.0
        empty_metrics = evaluate_schedule([], ctx, execution_time_ms=elapsed_ms)
        return [], empty_metrics, []

    pop_size = max(6, population_size)
    gens = max(5, generations)
    elites = max(1, min(elite_size, pop_size // 3))

    greedy_seed, _ = solve_greedy(ctx)
    population: list[list[Slot | None]] = [repair_chromosome(greedy_seed, ctx)]
    while len(population) < pop_size:
        population.append(_create_random_individual(ctx, rng))

    eval_cache = [evaluate_schedule(ind, ctx) for ind in population]
    fitnesses = [m["fitness_score"] for m in eval_cache]

    best_idx = max(range(len(population)), key=lambda idx: fitnesses[idx])
    best_chromosome = list(population[best_idx])
    best_fitness = fitnesses[best_idx]

    fitness_history: list[dict] = [
        {
            "generation": 0,
            "best_fitness": round(best_fitness, 2),
            "avg_fitness": round(sum(fitnesses) / len(fitnesses), 2),
        }
    ]

    for gen in range(1, gens + 1):
        ranked_indices = sorted(range(len(population)), key=lambda idx: fitnesses[idx], reverse=True)
        next_pop: list[list[Slot | None]] = [list(population[i]) for i in ranked_indices[:elites]]

        while len(next_pop) < pop_size:
            p1 = _tournament_select(population, fitnesses, rng)
            p2 = _tournament_select(population, fitnesses, rng)

            if rng.random() < crossover_rate:
                child1, child2 = _crossover(p1, p2, rng)
            else:
                child1, child2 = list(p1), list(p2)

            child1 = repair_chromosome(_mutate(child1, ctx, rng, mutation_rate), ctx)
            next_pop.append(child1)
            if len(next_pop) < pop_size:
                child2 = repair_chromosome(_mutate(child2, ctx, rng, mutation_rate), ctx)
                next_pop.append(child2)

        population = next_pop
        eval_cache = [evaluate_schedule(ind, ctx) for ind in population]
        fitnesses = [m["fitness_score"] for m in eval_cache]

        gen_best_idx = max(range(len(population)), key=lambda idx: fitnesses[idx])
        if fitnesses[gen_best_idx] > best_fitness:
            best_fitness = fitnesses[gen_best_idx]
            best_chromosome = list(population[gen_best_idx])

        fitness_history.append(
            {
                "generation": gen,
                "best_fitness": round(best_fitness, 2),
                "avg_fitness": round(sum(fitnesses) / len(fitnesses), 2),
            }
        )

    elapsed_ms = (time_mod.perf_counter() - t0) * 1000.0
    best_metrics = evaluate_schedule(best_chromosome, ctx, execution_time_ms=elapsed_ms)
    return best_chromosome, best_metrics, fitness_history


def run_genetic_scheduler(
    triggered_by_user_id: int | None = None,
    commit: bool = True,
    include_unscheduled: bool = True,
    horizon_days: int = 7,
    population_size: int = 40,
    generations: int = 50,
    crossover_rate: float = 0.80,
    mutation_rate: float = 0.18,
    elite_size: int = 3,
    seed: int = 42,
    save_result: bool = True,
) -> dict:
    ctx = build_schedule_context(
        horizon_days=horizon_days,
        include_unscheduled=include_unscheduled,
    )
    chromosome, metrics, fitness_history = solve_genetic(
        ctx=ctx,
        population_size=population_size,
        generations=generations,
        crossover_rate=crossover_rate,
        mutation_rate=mutation_rate,
        elite_size=elite_size,
        seed=seed,
    )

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
            algorithm_name="genetic",
            triggered_by_user_id=triggered_by_user_id,
            commit_appointments=commit,
            is_simulation=not commit,
            generations_run=generations,
            population_size=population_size,
            fitness_history=fitness_history,
            parameters={
                "horizon_days": horizon_days,
                "include_unscheduled": include_unscheduled,
                "crossover_rate": crossover_rate,
                "mutation_rate": mutation_rate,
                "elite_size": elite_size,
                "seed": seed,
            },
        )

    return {
        "context": ctx,
        "chromosome": chromosome,
        "assignments": assignments,
        "metrics": metrics,
        "fitness_history": fitness_history,
        "unscheduled_details": unscheduled_details,
        "result": result_row,
    }
