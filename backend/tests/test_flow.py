import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from migrations.bootstrap import migrate  # noqa: E402
from src.business.demo import demo_rows  # noqa: E402
from src.business.profile import PROFILE  # noqa: E402
from src.config.settings import Session, engine  # noqa: E402
from src.models.account import Account  # noqa: E402
from src.services.executor import claim, execute  # noqa: E402
from src.utils.csv_data import render_csv  # noqa: E402
from src.utils.passwords import hash_password  # noqa: E402


@pytest.fixture(scope="module")
def client():
    migrate(engine)
    with Session.begin() as db:
        if db.get(Account, "analyst@demo.local") is None:
            db.add(Account(email="analyst@demo.local", role="analyst", password_hash=hash_password("pw")))
    from src.main import app
    return TestClient(app)


@pytest.fixture(scope="module")
def auth(client):
    token = client.post("/api/auth/login", json={"email": "analyst@demo.local", "password": "pw"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _csv():
    keys = [column["key"] for column in PROFILE["columns"]]
    return render_csv(demo_rows(), keys)


def test_full_flow_import_run_confirm(client, auth):
    uploaded = client.post("/api/datasets", headers=auth, json={"name": "演示", "csv": _csv()}).json()
    assert uploaded["created"] is True
    submitted = client.post("/api/runs", headers=auth, json={
        "dataset_id": uploaded["id"], "label": "本班", "parameter": 210,
    }).json()

    job = claim()
    assert job and job[0] == submitted["id"]
    execute(job)
    detail = client.get(f"/api/runs/{submitted['id']}", headers=auth).json()
    assert detail["status"] == "succeeded", detail.get("error")
    assert detail["result"]["additions"]
    assert any(item["add_status"] == "可加派" for item in detail["result"]["additions"])
    assert any(item["add_status"] == "交领班判断" for item in detail["result"]["additions"])

    overview = client.get(f"/api/runs/{submitted['id']}/additions", headers=auth).json()
    eligible = [item["sample_id"] for item in overview["plan"] if item["add_status"] == "可加派"]
    client.put(f"/api/runs/{submitted['id']}/additions/quota", headers=auth, json={"minutes": 100})
    saved = client.post(f"/api/runs/{submitted['id']}/additions", headers=auth, json={
        "group_name": "一组", "idempotency_key": "flow-key-000001", "samples": eligible,
    }).json()
    assert saved["confirmed_minutes"] <= 100
    assert saved["confirmed_savings"] > 0
    assert saved["charged_minutes"] == saved["confirmed_minutes"]
    assert saved["leftover_minutes"] == 100 - saved["charged_minutes"]

    summaries = client.get("/api/additions", headers=auth).json()
    assert summaries[submitted["id"]]["confirmed_savings"] == saved["confirmed_savings"]

    # A fresh run of the same input is stable: same estimate numbers regardless of analysis order.
    repeat = client.post("/api/runs", headers=auth, json={
        "dataset_id": uploaded["id"], "label": "复算", "parameter": 210,
    }).json()
    execute(claim())
    again = client.get(f"/api/runs/{repeat['id']}", headers=auth).json()
    assert again["result"]["additions"] == detail["result"]["additions"]
