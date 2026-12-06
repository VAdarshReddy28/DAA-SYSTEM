from __future__ import annotations

from app.algorithms.common import build_schedule_context, persist_schedule_result
from app.algorithms.genetic import solve_genetic
from app.algorithms.greedy import solve_greedy


def compare_algorithms(
    triggered_by_user_id: int | None = None,
    commit_winner: bool = False,
    save_results: bool = True,
    include_unscheduled: bool = True,
    horizon_days: int = 7,
    population_size: int = 40,
    generations: int = 50,
    crossover_rate: float = 0.80,
    mutation_rate: float = 0.18,
    elite_size: int = 3,
    seed: int = 42,
) -> dict:
    """
    Execute both Greedy and Genetic Algorithm on the exact same ScheduleContext snapshot
    so every metric (scheduled count, wait time, workload balance, conflicts, fitness, runtime)
    is strictly comparable on identical input data.
    """
    ctx = build_schedule_context(
        horizon_days=horizon_days,
        include_unscheduled=include_unscheduled,
    )

    greedy_chrom, greedy_metrics = solve_greedy(ctx)
    ga_chrom, ga_metrics, fitness_history = solve_genetic(
        ctx=ctx,
        population_size=population_size,
        generations=generations,
        crossover_rate=crossover_rate,
        mutation_rate=mutation_rate,
        elite_size=elite_size,
        seed=seed,
    )

    winner = "genetic" if ga_metrics["fitness_score"] >= greedy_metrics["fitness_score"] else "greedy"
    commit_greedy = commit_winner and winner == "greedy"
    commit_ga = commit_winner and winner == "genetic"

    greedy_result = None
    ga_result = None

    if save_results:
        greedy_result = persist_schedule_result(
            ctx=ctx,
            assignments={req.id: slot for req, slot in zip(ctx.requests, greedy_chrom)},
            metrics=greedy_metrics,
            algorithm_name="greedy",
            triggered_by_user_id=triggered_by_user_id,
            commit_appointments=commit_greedy,
            is_simulation=not commit_greedy,
            parameters={"horizon_days": horizon_days, "comparison_run": True},
        )
        ga_result = persist_schedule_result(
            ctx=ctx,
            assignments={req.id: slot for req, slot in zip(ctx.requests, ga_chrom)},
            metrics=ga_metrics,
            algorithm_name="genetic",
            triggered_by_user_id=triggered_by_user_id,
            commit_appointments=commit_ga,
            is_simulation=not commit_ga,
            generations_run=generations,
            population_size=population_size,
            fitness_history=fitness_history,
            parameters={
                "horizon_days": horizon_days,
                "crossover_rate": crossover_rate,
                "mutation_rate": mutation_rate,
                "elite_size": elite_size,
                "seed": seed,
                "comparison_run": True,
            },
        )

    fitness_improvement = round(
        ga_metrics["fitness_score"] - greedy_metrics["fitness_score"], 2
    )
    wait_diff = round(
        greedy_metrics["avg_waiting_time_minutes"] - ga_metrics["avg_waiting_time_minutes"], 2
    )
    workload_improvement = round(
        greedy_metrics["workload_std_dev"] - ga_metrics["workload_std_dev"], 3
    )

    return {
        "winner": winner,
        "greedy": {
            "metrics": greedy_metrics,
            "result": greedy_result,
            "assignments": [
                {"req": req, "slot": slot} for req, slot in zip(ctx.requests, greedy_chrom)
            ],
        },
        "genetic": {
            "metrics": ga_metrics,
            "result": ga_result,
            "fitness_history": fitness_history,
            "assignments": [
                {"req": req, "slot": slot} for req, slot in zip(ctx.requests, ga_chrom)
            ],
        },
        "deltas": {
            "fitness_improvement": fitness_improvement,
            "waiting_time_saved_minutes": wait_diff,
            "workload_std_dev_reduction": workload_improvement,
            "scheduled_diff": ga_metrics["scheduled_count"] - greedy_metrics["scheduled_count"],
        },
    }
