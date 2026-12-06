from tests.conftest import login_as
from app.algorithms.comparison import compare_algorithms
from app.models import Department


def test_comparison_module_fair_snapshot_and_metrics(app):
    comp = compare_algorithms(
        commit_winner=False,
        save_results=True,
        horizon_days=7,
        population_size=24,
        generations=25,
        seed=42,
    )
    g = comp["greedy"]["metrics"]
    ga = comp["genetic"]["metrics"]

    assert g["total_appointments"] == ga["total_appointments"]
    assert g["conflicts_count"] == 0
    assert ga["conflicts_count"] == 0
    # Because GA seeds with Greedy + elitism, GA fitness is guaranteed >= Greedy fitness
    assert ga["fitness_score"] >= g["fitness_score"]


def test_all_portal_pages_and_api_render_cleanly(app, client):
    # Public routes
    assert client.get("/").status_code == 200
    assert client.get("/health").get_json() == {"status": "ok"}

    dept = Department.query.first()
    api_resp = client.get(f"/api/departments/{dept.id}/doctors")
    assert api_resp.status_code == 200
    assert len(api_resp.get_json()) >= 1

    # Auth pages
    for url in (
        "/auth/patient/login",
        "/auth/patient/register",
        "/auth/doctor/login",
        "/auth/admin/login",
    ):
        assert client.get(url).status_code == 200

    # Patient pages
    login_as(client, "patient", "rahul.sen", "PatientPassword123!")
    for url in (
        "/patient/dashboard",
        "/patient/book",
        "/patient/appointments",
        "/patient/profile",
        "/patient/notifications",
    ):
        assert client.get(url).status_code == 200

    # Doctor pages
    client.get("/auth/logout")
    login_as(client, "doctor", "dr.sharma", "DoctorPassword123!")
    for url in (
        "/doctor/dashboard",
        "/doctor/schedule",
        "/doctor/schedule?view=daily",
        "/doctor/availability",
        "/doctor/profile",
        "/doctor/notifications",
    ):
        assert client.get(url).status_code == 200

    # Admin pages + POST algorithm runs
    client.get("/auth/logout")
    login_as(client, "admin", "admin", "AdminPassword123!")
    for url in (
        "/admin/dashboard",
        "/admin/patients",
        "/admin/doctors",
        "/admin/departments",
        "/admin/appointments",
        "/admin/scheduling",
        "/admin/scheduling/greedy",
        "/admin/scheduling/genetic",
        "/admin/scheduling/comparison",
        "/admin/scheduling/unscheduled",
        "/admin/reports",
        "/admin/notifications",
    ):
        assert client.get(url).status_code == 200

    assert (
        client.post(
            "/admin/scheduling/comparison",
            data={"population_size": 16, "generations": 15, "horizon_days": 7},
            follow_redirects=True,
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/admin/scheduling/genetic",
            data={
                "mode": "commit",
                "population_size": 16,
                "generations": 15,
                "horizon_days": 7,
                "include_unscheduled": "on",
            },
            follow_redirects=True,
        ).status_code
        == 200
    )
