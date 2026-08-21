from datetime import datetime, timedelta

import pytest
import requests
from fastapi import HTTPException

import CornerStoneAPI.main as main
from conftest import FakeResponse


@pytest.fixture
def token(monkeypatch):
    async def fake_token():
        return "token-123"

    monkeypatch.setattr(main, "get_access_token", fake_token)
    return "token-123"


class TestGetAccessToken:
    async def test_returns_token_on_success(self, monkeypatch):
        monkeypatch.setattr(
            main.requests, "post", lambda *a, **kw: FakeResponse(json_data={"access_token": "abc"})
        )
        assert await main.get_access_token() == "abc"

    async def test_auth_rejection_surfaces_as_500(self, monkeypatch):
        # The blanket `except Exception` re-wraps the 401 HTTPException as a 500.
        monkeypatch.setattr(
            main.requests, "post", lambda *a, **kw: FakeResponse(status_code=401, text="bad creds")
        )
        with pytest.raises(HTTPException) as exc:
            await main.get_access_token()
        assert exc.value.status_code == 500
        assert "Authentication failed: bad creds" in exc.value.detail

    async def test_wraps_transport_errors_as_500(self, monkeypatch):
        def boom(*args, **kwargs):
            raise requests.ConnectionError("no route to host")

        monkeypatch.setattr(main.requests, "post", boom)
        with pytest.raises(HTTPException) as exc:
            await main.get_access_token()
        assert exc.value.status_code == 500
        assert "Failed to get access token" in exc.value.detail


class TestCreateCustomer:
    def test_sends_normalized_payload_and_returns_ids(self, client, token, customer_payload, monkeypatch):
        captured = {}

        def fake_post(url, headers=None, json=None, **kwargs):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return FakeResponse(json_data={"id": "42", "locations": [{"id": "99"}]})

        monkeypatch.setattr(main.requests, "post", fake_post)

        response = client.post("/create-customer/", json=customer_payload)

        assert response.status_code == 200
        assert response.json() == ["42", "99"]
        assert str(main.TENANT_ID) in captured["url"]
        assert captured["headers"]["Authorization"] == token
        assert captured["headers"]["ST-App-Key"] == main.APP_ID
        payload = captured["json"]
        assert isinstance(payload["locations"], list)
        assert payload["locations"][0]["name"] == "Home"
        assert payload["locations"][0]["address"]["state"] == "NH"
        assert payload["locations"][0]["address"]["country"] == "USA"
        assert payload["address"] == payload["locations"][0]["address"]

    def test_propagates_upstream_failure(self, client, token, customer_payload, monkeypatch):
        monkeypatch.setattr(
            main.requests, "post", lambda *a, **kw: FakeResponse(status_code=422, text="duplicate")
        )
        response = client.post("/create-customer/", json=customer_payload)
        assert response.status_code == 422
        assert "Failed to create customer" in response.json()["detail"]

    def test_request_exception_becomes_500(self, client, token, customer_payload, monkeypatch):
        def boom(*args, **kwargs):
            raise requests.Timeout("timed out")

        monkeypatch.setattr(main.requests, "post", boom)
        response = client.post("/create-customer/", json=customer_payload)
        assert response.status_code == 500
        assert "Request error" in response.json()["detail"]

    def test_rejects_incomplete_body(self, client, token):
        assert client.post("/create-customer/", json={"name": "Jane"}).status_code == 422


class TestGetAvailableSlots:
    def _body(self, start_time="2025-01-06 09:00", job_type_id=1):
        return {"args": {"start_time": start_time, "jobTypeId": job_type_id}}

    def test_returns_only_available_slots(self, client, token, monkeypatch):
        captured = {}

        def fake_post(url, json=None, headers=None, **kwargs):
            captured["url"] = url
            captured["json"] = json
            return FakeResponse(
                json_data={
                    "availabilities": [
                        {"start": "2025-01-06T09:00:00Z", "end": "2025-01-06T11:00:00Z", "isAvailable": True},
                        {"start": "2025-01-06T11:00:00Z", "end": "2025-01-06T13:00:00Z", "isAvailable": False},
                    ]
                }
            )

        monkeypatch.setattr(main.requests, "post", fake_post)

        response = client.post("/get-available-slots/", json=self._body(job_type_id=5))

        assert response.status_code == 200
        assert response.json() == {
            "available_slots": [{"starttime": "2025-01-06T09:00:00Z", "endtime": "2025-01-06T11:00:00Z"}]
        }
        assert captured["json"]["jobTypeId"] == 5
        assert captured["json"]["startsOnOrAfter"] == "2025-01-06 09:00"
        assert captured["json"]["skillBasedAvailability"] is True
        assert "capacity" in captured["url"]

    def test_search_window_skips_weekends(self, client, token, monkeypatch):
        captured = {}

        def fake_post(url, json=None, headers=None, **kwargs):
            captured["json"] = json
            return FakeResponse(json_data={"availabilities": []})

        monkeypatch.setattr(main.requests, "post", fake_post)

        # Friday: the 36 business hours must not land on Saturday or Sunday.
        response = client.post("/get-available-slots/", json=self._body(start_time="2025-01-03 09:00"))

        assert response.status_code == 200
        end = datetime.strptime(captured["json"]["endsOnOrBefore"], "%Y-%m-%d %H:%M")
        assert end.weekday() not in (5, 6)
        assert end == datetime(2025, 1, 3, 9, 0) + timedelta(hours=36 + 48)

    def test_no_availability_returns_empty_list(self, client, token, monkeypatch):
        monkeypatch.setattr(
            main.requests, "post", lambda *a, **kw: FakeResponse(json_data={"availabilities": []})
        )
        response = client.post("/get-available-slots/", json=self._body())
        assert response.json() == {"available_slots": []}

    def test_propagates_upstream_failure(self, client, token, monkeypatch):
        monkeypatch.setattr(
            main.requests, "post", lambda *a, **kw: FakeResponse(status_code=503, text="unavailable")
        )
        response = client.post("/get-available-slots/", json=self._body())
        assert response.status_code == 503
        assert "External API call failed" in response.json()["detail"]

    def test_rejects_bad_start_time_format(self, client, token, monkeypatch):
        monkeypatch.setattr(
            main.requests, "post", lambda *a, **kw: FakeResponse(json_data={"availabilities": []})
        )
        response = client.post("/get-available-slots/", json=self._body(start_time="01/06/2025 09:00"))
        assert response.status_code == 500

    def test_requires_job_type_id(self, client, token):
        assert client.post("/get-available-slots/", json={"args": {"start_time": "2025-01-06 09:00"}}).status_code == 422


class TestCreateJob:
    def _body(self, customer_payload, start="2025-01-06 09:00", end="2025-01-06 09:15"):
        return {
            "args": {
                "customer": customer_payload,
                "jobTypeId": 11,
                "jobStartTime": start,
                "jobEndTime": end,
            }
        }

    @pytest.fixture
    def customer_created(self, monkeypatch):
        async def fake_create_customer(customer):
            return (42, 99)

        monkeypatch.setattr(main, "create_customer", fake_create_customer)

    def test_books_job_with_pst_shifted_appointment(self, client, token, customer_created, customer_payload, monkeypatch):
        captured = {}

        def fake_post(url, headers=None, json=None, **kwargs):
            captured["url"] = url
            captured["json"] = json
            return FakeResponse(json_data={"id": 1})

        monkeypatch.setattr(main.requests, "post", fake_post)

        response = client.post("/create-job/", json=self._body(customer_payload))

        assert response.status_code == 200
        assert response.json() == {"status": "Job request booked"}
        payload = captured["json"]
        assert payload["customerId"] == 42
        assert payload["locationId"] == 99
        assert payload["jobTypeId"] == 11
        assert payload["priority"] == "Normal"
        appointment = payload["appointments"][0]
        assert appointment["start"] == "2025-01-06 17:00"
        assert appointment["end"] == "2025-01-06 17:15"
        assert appointment["arrivalWindowStart"] == appointment["start"]
        assert appointment["arrivalWindowEnd"] == appointment["end"]
        assert "jobs" in captured["url"]

    def test_upstream_failure_surfaces_as_500(self, client, token, customer_created, customer_payload, monkeypatch):
        # The blanket `except Exception` re-wraps the upstream status as a 500.
        monkeypatch.setattr(
            main.requests, "post", lambda *a, **kw: FakeResponse(status_code=400, text="bad job")
        )
        response = client.post("/create-job/", json=self._body(customer_payload))
        assert response.status_code == 500
        assert "External API call failed with status code 400" in response.json()["detail"]

    def test_customer_creation_failure_becomes_500(self, client, token, customer_payload, monkeypatch):
        async def failing_create_customer(customer):
            raise HTTPException(status_code=422, detail="Failed to create customer")

        monkeypatch.setattr(main, "create_customer", failing_create_customer)
        monkeypatch.setattr(main.requests, "post", lambda *a, **kw: FakeResponse(json_data={"id": 1}))

        response = client.post("/create-job/", json=self._body(customer_payload))
        assert response.status_code == 500
        assert "An error occurred" in response.json()["detail"]

    def test_http_error_from_transport_becomes_500(self, client, token, customer_created, customer_payload, monkeypatch):
        def boom(*args, **kwargs):
            raise requests.exceptions.HTTPError("upstream exploded")

        monkeypatch.setattr(main.requests, "post", boom)
        response = client.post("/create-job/", json=self._body(customer_payload))
        assert response.status_code == 500

    def test_rejects_bad_time_format(self, client, token, customer_created, customer_payload):
        response = client.post(
            "/create-job/", json=self._body(customer_payload, start="Jan 6 2025 09:00")
        )
        assert response.status_code == 500
