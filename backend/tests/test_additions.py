import math  # noqa: E402
from math import isclose  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from migrations.bootstrap import migrate  # noqa: E402
from src.business.additions import AUTO, MANUAL, SKIP, build_plan, choose  # noqa: E402
from src.business.algorithm import analyze  # noqa: E402
from src.business.demo import demo_rows  # noqa: E402
from src.config.settings import Session, engine  # noqa: E402
from src.models.run import Run  # noqa: E402
from src.services import additions as service  # noqa: E402
from src.utils.passwords import hash_password  # noqa: E402
from src.models.account import Account  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def schema():
    migrate(engine)
    with Session.begin() as db:
        for email, role in (("analyst@demo.local", "analyst"), ("viewer@demo.local", "viewer")):
            if db.get(Account, email) is None:
                db.add(Account(email=email, role=role, password_hash=hash_password("pw")))
    yield


@pytest.fixture()
def client():
    from src.main import app
    return TestClient(app)


@pytest.fixture()
def run_id():
    with Session.begin() as db:
        run = Run(dataset_id="seed", label="测试", parameter=210, actor="t")
        db.add(run)
        db.flush()
        run.result = analyze(demo_rows(), 210)
        run.status = "succeeded"
        return run.id


def _plan_for(rows):
    return build_plan(rows, [r for r in demo_rows() if r["cohort"] != "待派"])


def test_crew_split_detects_double_speedup_and_manual():
    rows = demo_rows()
    completed = [r for r in rows if r["cohort"] != "待派"]
    plan = {item["sample_id"]: item for item in build_plan([r for r in rows if r["cohort"] == "待派"], completed)}
    assert plan["QL-P01"]["add_status"] == MANUAL  # single-person comparable cases too few
    assert plan["QL-P03"]["add_status"] == AUTO
    assert plan["QL-P03"]["add_saving"] == plan["QL-P03"]["single_estimate"] - plan["QL-P03"]["double_estimate"]


def test_knapsack_is_optimal_and_respects_capacity():
    items = [
        {"sample_id": "A", "add_status": AUTO, "add_cost": 30, "add_saving": 10},
        {"sample_id": "B", "add_status": AUTO, "add_cost": 20, "add_saving": 9},
        {"sample_id": "C", "add_status": AUTO, "add_cost": 20, "add_saving": 9},
        {"sample_id": "D", "add_status": AUTO, "add_cost": 11, "add_saving": 4},
    ]
    chosen = choose(items, 40)
    assert sum(i["add_cost"] for i in chosen) <= 40
    assert sum(i["add_saving"] for i in chosen) == 18  # B + C beats A + D
    assert choose(items, 0) == []
    # brute force cross-check
    from itertools import combinations
    best = 0
    for size in range(len(items) + 1):
        for combo in combinations(items, size):
            if sum(i["add_cost"] for i in combo) <= 40:
                best = max(best, sum(i["add_saving"] for i in combo))
    assert best == sum(i["add_saving"] for i in chosen)


def test_quota_shared_between_groups_and_idempotent(client, run_id):
    token = client.post("/api/auth/login", json={"email": "analyst@demo.local", "password": "pw"}).json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    overview = client.get(f"/api/runs/{run_id}/additions", headers=auth).json()
    assert overview["quota"] == 0
    eligible = [i for i in overview["plan"] if i["add_status"] == AUTO]
    assert len(eligible) >= 3

    quota = client.put(f"/api/runs/{run_id}/additions/quota", json={"minutes": 60}, headers=auth).json()
    assert quota["leftover_minutes"] == 60

    first = client.post(f"/api/runs/{run_id}/additions", headers=auth, json={
        "group_name": "一组", "idempotency_key": "group-one-key-0001",
        "samples": [i["sample_id"] for i in eligible],
    }).json()
    assert first["confirmed_minutes"] <= 60
    assert first["charged_minutes"] == first["confirmed_minutes"]

    # same key must not charge twice
    replay = client.post(f"/api/runs/{run_id}/additions", headers=auth, json={
        "group_name": "一组", "idempotency_key": "group-one-key-0001",
        "samples": [i["sample_id"] for i in eligible],
    }).json()
    assert replay["idempotent_replay"] is True
    assert replay["charged_minutes"] == first["charged_minutes"]

    # second group sees the reduced leftover and cannot re-charge the same sites
    second = client.post(f"/api/runs/{run_id}/additions", headers=auth, json={
        "group_name": "二组", "idempotency_key": "group-two-key-0002",
        "samples": [i["sample_id"] for i in eligible],
    })
    if second.status_code == 201:
        body = second.json()
        assert body["leftover_minutes"] == 60 - body["charged_minutes"]
        assert body["charged_minutes"] == body["confirmed_minutes"]
        groups = {item["group"] for item in body["confirmed"]}
        assert groups == {"一组", "二组"}
        assert len(body["confirmed"]) == len({item["sample_id"] for item in body["confirmed"]})
    else:
        assert second.status_code == 409


def test_manual_only_selection_is_rejected(client, run_id):
    token = client.post("/api/auth/login", json={"email": "analyst@demo.local", "password": "pw"}).json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    client.put(f"/api/runs/{run_id}/additions/quota", json={"minutes": 90}, headers=auth)
    response = client.post(f"/api/runs/{run_id}/additions", headers=auth, json={
        "group_name": "一组", "idempotency_key": "manual-only-key-0001", "samples": ["QL-P01"],
    })
    assert response.status_code == 422


def test_viewer_cannot_confirm(client, run_id):
    token = client.post("/api/auth/login", json={"email": "viewer@demo.local", "password": "pw"}).json()["token"]
    response = client.post(f"/api/runs/{run_id}/additions", headers={"Authorization": f"Bearer {token}"}, json={
        "group_name": "一组", "idempotency_key": "viewer-key-000001", "samples": ["QL-P03"],
    })
    assert response.status_code == 403


def test_analysis_requires_known_crew_for_completed_orders():
    rows = demo_rows()
    for row in rows:
        if row["cohort"] != "待派":
            row.pop("crew_size")
    with pytest.raises(ValueError):
        analyze(rows, 210)
    for row in rows:
        if row["cohort"] != "待派":
            row["crew_size"] = 3
    with pytest.raises(ValueError):
        analyze(rows, 210)


def test_concurrent_groups_never_overspend_quota(run_id):
    from concurrent.futures import ThreadPoolExecutor
    from src.config.settings import Session
    from src.schemas.requests import AdditionRequest

    with Session.begin() as db:
        run = db.get(Run, run_id)
        eligible = [i["sample_id"] for i in run.result["additions"] if i["add_status"] == AUTO]
    service.set_quota(run_id, 60, "setup")

    def attempt(index):
        try:
            service.confirm(run_id, AdditionRequest(
                group_name=f"组{index}", idempotency_key=f"concurrent-key-{index:04d}",
                samples=eligible), f"actor{index}")
            return "ok"
        except Exception as exc:  # HTTPException on tight quota
            return type(exc).__name__

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(attempt, range(4)))

    overview = service.view(run_id)
    assert overview["charged_minutes"] <= 60
    assert overview["leftover_minutes"] == 60 - overview["charged_minutes"]
    assert len(overview["confirmed"]) == len({c["sample_id"] for c in overview["confirmed"]})


def test_quota_cannot_drop_below_committed(client, run_id):
    token = client.post("/api/auth/login", json={"email": "analyst@demo.local", "password": "pw"}).json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    client.put(f"/api/runs/{run_id}/additions/quota", json={"minutes": 90}, headers=auth)
    plan = client.get(f"/api/runs/{run_id}/additions", headers=auth).json()["plan"]
    eligible = [i["sample_id"] for i in plan if i["add_status"] == "可加派"]
    saved = client.post(f"/api/runs/{run_id}/additions", headers=auth, json={
        "group_name": "一组", "idempotency_key": "drop-key-000001", "samples": eligible,
    }).json()
    committed = saved["charged_minutes"]
    assert committed > 0
    response = client.put(f"/api/runs/{run_id}/additions/quota",
                          json={"minutes": committed - 1}, headers=auth)
    assert response.status_code == 409
    unchanged = client.get(f"/api/runs/{run_id}/additions", headers=auth).json()
    assert unchanged["quota"] == 90
    assert unchanged["charged_minutes"] == committed
