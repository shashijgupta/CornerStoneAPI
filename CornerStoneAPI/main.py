import requests
from typing import Tuple
import CornerStoneAPI.utils as utils
import CornerStoneAPI.service_titan as service_titan
from datetime import datetime, timedelta
from fastapi.responses import JSONResponse
from pytz import timezone
import json
from fastapi import APIRouter, HTTPException

router = APIRouter()

# Create new customer in system: https://developer.servicetitan.io/api-details/#api=tenant-crm-v2&operation=Customers_Create&definition=Crm.V2.Customers.CustomerAddress
@router.post("/create-customer/")
async def create_customer(customer: utils.CustomerCreateRequest) -> Tuple[str, str]:

    url = service_titan.build_tenant_url("crm", "customers")

    # Replace these placeholders with actual token and app key
    headers = await service_titan.get_request_headers()

    try:
        # customer.locations.address.street_name = customer.street_name
        # customer.locations.address.city = customer.city
        # customer.locations.address.zip_code = customer.zip_code
        customer.locations.address.state = "NH"
        customer.locations.address.country = "USA"
        customer.locations.name = "Home"
        payload = customer.model_dump(by_alias=True)
        payload["locations"] = [payload["locations"]]
        payload["address"] = customer.locations.address.model_dump()
        response = requests.post(url, headers=headers, json=payload)
        data = service_titan.parse_response(response, "Failed to create customer")
        customer_id = data.get("id")
        location_id = data.get("locations")[0].get("id")
        return (customer_id, location_id)
    except requests.RequestException as e:
        raise HTTPException(status_code=500, detail=f"Request error: {str(e)}")


# Main API endpoint: https://developer.servicetitan.io/api-details/#api=tenant-dispatch-v2&operation=Capacity_GetList
@router.post("/get-available-slots/")
async def get_available_slots(availabilityRequest: utils.getAvailableSlotsToolRequest):
    start_time = availabilityRequest.args.start_time
    jobTypeId = availabilityRequest.args.jobTypeId
    
    # Calculate end datetime skipping weekends
    start_datetime = utils.parse_datetime(start_time)
    remaining_hours = 36  # 2160 minutes = 36 hours
    end_datetime = start_datetime

    while remaining_hours > 0:
        end_datetime += timedelta(hours=1)
        # Skip if it's weekend (5 = Saturday, 6 = Sunday)
        if end_datetime.weekday() not in [5, 6]:
            remaining_hours -= 1
            
    end_time = utils.format_datetime(end_datetime)

    intervals = utils.generate_intervals(start_time, end_time)

    external_api_url = service_titan.build_tenant_url("dispatch", "capacity")
    headers = await service_titan.get_request_headers()

    available_slots = []
    # Iterate over intervals and call the external API
    for interval in intervals:
        payload = {
            "startsOnOrAfter": start_time,  # interval["starttime"],
            "endsOnOrBefore": end_time,  # interval["endtime"],
            # "businessUnitIds": [
            #     1097
            # ],  # get business unit list: https://developer.servicetitan.io/api-details/#api=tenant-settings-v2&operation=BusinessUnits_GetList
            "jobTypeId": jobTypeId,
            "skillBasedAvailability": True,
        }
        response = requests.post(external_api_url, json=payload, headers=headers)

        data = service_titan.parse_response(
            response,
            f"External API call failed with status code {response.status_code}",
        )
        availabilities = data.get("availabilities")
        print("Len of availabilities: ", len(availabilities))
        for slot in availabilities:
            print("start: ", slot["start"], "end: ", slot["end"])
            print(slot)
            if slot["isAvailable"]:
                print("slots are available")
                # if previous_slot and previous_slot["endtime"] == interval["starttime"]:
                #     # Extend the previous slot's end time
                #     previous_slot["endtime"] = interval["endtime"]
                # else:
                # # Add a new slot
                #     previous_slot = interval
                available_slot = {
                    "starttime": slot["start"],
                    "endtime": slot["end"]
                }
                available_slots.append(available_slot)
            # Ensure Service Length Fits:
            # Filter out slots that don’t meet the required service duration (e.g., 30 minutes).
        break

    # Return available slots in string format
    return {"available_slots": available_slots}


@router.post("/create-job/")
async def create_job(job_request: utils.jobCreateToolRequest):
    job_request = job_request.args

    # Convert EST to PST by adding 8 hours
    start_time = utils.parse_datetime(job_request.jobStartTime) + timedelta(hours=8)
    end_time = utils.parse_datetime(job_request.jobEndTime) + timedelta(hours=8)
    
    start_time_pst = utils.format_datetime(start_time)
    end_time_pst = utils.format_datetime(end_time)

    url = service_titan.build_tenant_url("jpm", "jobs")
    headers = await service_titan.get_request_headers()

    try:
        customer_id, location_id = await create_customer(job_request.customer)
        payload = {
            "customerId": customer_id,
            "locationId": location_id,
            "jobTypeId": job_request.jobTypeId,
            "priority": "Normal",
            "businessUnitId": 3619517,
            "campaignId": 82014707,
            "appointments": [
                {
                    "start": start_time_pst,
                    "end": end_time_pst,
                    "arrivalWindowStart": start_time_pst,
                    "arrivalWindowEnd": end_time_pst,
                    # "technicianIds": [0],
                }
            ],
            "scheduledDate": datetime.now().strftime("%Y-%m-%d"),
            "scheduledTime": datetime.now().strftime("%H:%M"),
        }
        # return {"status": "Job request booked"}
        response = requests.post(url, headers=headers, json=payload)
        service_titan.parse_response(
            response,
            f"External API call failed with status code {response.status_code}",
        )
        return {"status": "Job request booked"}
    except requests.exceptions.HTTPError as http_err:
        raise HTTPException(
            status_code=response.status_code,
            detail=f"HTTP error occurred: {http_err}",
        )
    except Exception as err:
        raise HTTPException(
            status_code=500,
            detail=f"An error occurred: {err}",
        )
