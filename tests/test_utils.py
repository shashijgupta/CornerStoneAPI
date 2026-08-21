import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import CornerStoneAPI.utils as utils


class TestGenerateIntervals:
    def test_splits_range_into_quarter_hours(self):
        intervals = utils.generate_intervals("2025-01-06 09:00", "2025-01-06 10:00")
        assert intervals == [
            {"starttime": "2025-01-06 09:00", "endtime": "2025-01-06 09:15"},
            {"starttime": "2025-01-06 09:15", "endtime": "2025-01-06 09:30"},
            {"starttime": "2025-01-06 09:30", "endtime": "2025-01-06 09:45"},
            {"starttime": "2025-01-06 09:45", "endtime": "2025-01-06 10:00"},
        ]

    def test_drops_trailing_partial_interval(self):
        intervals = utils.generate_intervals("2025-01-06 09:00", "2025-01-06 09:20")
        assert intervals == [{"starttime": "2025-01-06 09:00", "endtime": "2025-01-06 09:15"}]

    @pytest.mark.parametrize(
        "start,end",
        [
            ("2025-01-06 09:00", "2025-01-06 09:00"),
            ("2025-01-06 10:00", "2025-01-06 09:00"),
            ("2025-01-06 09:00", "2025-01-06 09:14"),
        ],
    )
    def test_returns_empty_when_no_full_interval_fits(self, start, end):
        assert utils.generate_intervals(start, end) == []

    def test_spans_midnight(self):
        intervals = utils.generate_intervals("2025-01-06 23:45", "2025-01-07 00:15")
        assert intervals[0]["starttime"] == "2025-01-06 23:45"
        assert intervals[-1]["endtime"] == "2025-01-07 00:15"
        assert len(intervals) == 2

    @pytest.mark.parametrize(
        "start,end",
        [
            ("06/01/2025 09:00", "2025-01-06 10:00"),
            ("2025-01-06 09:00", "not-a-date"),
            ("2025-01-06", "2025-01-06 10:00"),
        ],
    )
    def test_rejects_bad_date_format(self, start, end):
        with pytest.raises(HTTPException) as exc:
            utils.generate_intervals(start, end)
        assert exc.value.status_code == 400
        assert "YYYY-MM-DD HH:MM" in exc.value.detail


class TestModels:
    def test_address_keeps_extra_fields(self):
        address = utils.Address(street="1 Main St", city="Nashua", zip="03060", state="NH")
        assert address.model_dump()["state"] == "NH"

    def test_address_requires_core_fields(self):
        with pytest.raises(ValidationError):
            utils.Address(city="Nashua", zip="03060")

    def test_location_name_defaults_to_home(self):
        location = utils.Location(address={"street": "1 Main St", "city": "Nashua", "zip": "03060"})
        assert location.name == "Home"

    def test_customer_defaults_to_residential(self, customer_payload):
        customer = utils.CustomerCreateRequest(**customer_payload)
        assert customer.type == "Residential"
        assert customer.locations.address.city == "Nashua"

    def test_customer_requires_locations(self, customer_payload):
        del customer_payload["locations"]
        with pytest.raises(ValidationError):
            utils.CustomerCreateRequest(**customer_payload)

    def test_job_create_request_defaults(self, customer_payload):
        job = utils.JobCreateRequest(customer=customer_payload)
        assert job.jobTypeId == 1
        assert utils.datetime.strptime(job.jobStartTime, "%Y-%m-%d %H:%M") < utils.datetime.strptime(
            job.jobEndTime, "%Y-%m-%d %H:%M"
        )

    def test_tool_request_wraps_args(self, customer_payload):
        request = utils.jobCreateToolRequest(
            event="tool_call", data=None, args={"customer": customer_payload, "jobTypeId": 7}
        )
        assert request.args.jobTypeId == 7
        assert request.event == "tool_call"

    def test_available_slots_tool_request_validates_args(self):
        request = utils.getAvailableSlotsToolRequest(args={"start_time": "2025-01-06 09:00", "jobTypeId": 3})
        assert request.args.start_time == "2025-01-06 09:00"
        with pytest.raises(ValidationError):
            utils.getAvailableSlotsToolRequest(args={"start_time": "2025-01-06 09:00"})
