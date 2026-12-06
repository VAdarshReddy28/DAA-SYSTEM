from app.algorithms.fitness import check_hard_constraints
from app.algorithms.genetic import run_genetic_scheduler
from app.models import Appointment, SchedulingResult


def test_genetic_algorithm_converges_and_enforces_hard_constraints(app):
    output = run_genetic_scheduler(
        commit=True,
        include_unscheduled=True,
        horizon_days=7,
        population_size=24,
        generations=25,
        seed=42,
    )
    ctx = output["context"]
    chrom = output["chromosome"]
    metrics = output["metrics"]
    history = output["fitness_history"]

    is_valid, violations, details = check_hard_constraints(chrom, ctx)
    assert is_valid, f"GA violated hard constraints: {details}"
    assert violations == 0
    assert metrics["conflicts_count"] == 0
    assert metrics["emergency_scheduled_count"] == metrics["emergency_total_count"]

    # Best fitness across generations must be monotonically non-decreasing (due to elitism)
    assert len(history) == 26
    for idx in range(1, len(history)):
        assert history[idx]["best_fitness"] >= history[idx - 1]["best_fitness"]

    latest_ga = SchedulingResult.query.filter_by(algorithm_name="genetic").order_by(
        SchedulingResult.id.desc()
    ).first()
    assert latest_ga is not None
    assert latest_ga.generations_run == 25
    assert len(latest_ga.fitness_history) == 26
    assert Appointment.query.filter_by(scheduling_algorithm_used="genetic", status="confirmed").count() > 0
