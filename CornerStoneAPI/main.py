import logging
import requests
from typing import Tuple
import CornerStoneAPI.utils as utils
from datetime import datetime, timedelta
from fastapi.responses import JSONResponse
from pytz import timezone
import json
from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)

router = APIRouter()

# Seconds to wait for ServiceTitan responses before giving up
REQUEST_TIMEOUT = 30

# Configuration for authentication
AUTH_URL_INT = "https://auth-integration.servicetitan.io/connect/token"
AUTH_URL = "https://auth.servicetitan.io/connect/token"
CLIENT_ID = "cid.g4y7nxozzkzfjamb8dttxh9xj"  # Replace with your client ID
CLIENT_SECRET = "cs1.hp5lbxkaeuznsr0rpnrpldo8gj347rmp7t1rq0ngsoj3q91jom"  # Replace with your client secret
TENANT_ID = 488267682
APP_ID = "ak1.huv221jqp2ky1gsaspj857kjf"


# Function to generate access token: https://developer.servicetitan.io/docs/get-going-first-api-call/
async def get_access_token():
    try:
        response = requests.post(
            AUTH_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials", "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET},
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException as e:
        logger.exception("Authentication request to ServiceTitan failed")
        raise HTTPException(status_code=502, detail=f"Failed to reach authentication service: {e}") from e

    if response.status_code != 200:
        logger.error("Authentication failed with status %s: %s", response.status_code, response.text)
        raise HTTPException(status_code=response.status_code, detail=f"Authentication failed: {response.text}")

    try:
        token_data = response.json()
    except ValueError as e:
        logger.exception("Authentication response was not valid JSON: %s", response.text)
        raise HTTPException(status_code=502, detail="Authentication service returned a malformed response") from e

    access_token = token_data.get("access_token")
    if not access_token:
        logger.error("Authentication response did not contain an access token: %s", token_data)
        raise HTTPException(status_code=502, detail="Authentication service did not return an access token")
    return access_token


# Create new customer in system: https://developer.servicetitan.io/api-details/#api=tenant-crm-v2&operation=Customers_Create&definition=Crm.V2.Customers.CustomerAddress
@router.post("/create-customer/")
async def create_customer(customer: utils.CustomerCreateRequest) -> Tuple[str, str]:

    url = f"https://api.servicetitan.io/crm/v2/tenant/{TENANT_ID}/customers"

    # Replace these placeholders with actual token and app key
    access_token = await get_access_token()
    headers = {
        "Authorization": access_token,
        "ST-App-Key": APP_ID,
        "Content-Type": "application/json",
    }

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
        response = requests.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as e:
        logger.exception("Create customer request to ServiceTitan failed")
        raise HTTPException(status_code=502, detail=f"Request error: {e}") from e

    if response.status_code != 200:
        logger.error("Create customer failed with status %s: %s", response.status_code, response.text)
        raise HTTPException(
            status_code=response.status_code,
            detail=f"Failed to create customer: {response.text}",
        )

    try:
        data = response.json()
        customer_id = data["id"]
        location_id = data["locations"][0]["id"]
    except (ValueError, KeyError, IndexError, TypeError) as e:
        logger.exception("Unexpected create customer response: %s", response.text)
        raise HTTPException(
            status_code=502,
            detail="ServiceTitan returned an unexpected create customer response",
        ) from e
    return (customer_id, location_id)


# Main API endpoint: https://developer.servicetitan.io/api-details/#api=tenant-dispatch-v2&operation=Capacity_GetList
@router.post("/get-available-slots/")
async def get_available_slots(availabilityRequest: utils.getAvailableSlotsToolRequest):
    start_time = availabilityRequest.args.start_time
    jobTypeId = availabilityRequest.args.jobTypeId
    
    # Calculate end datetime skipping weekends
    try:
        start_datetime = datetime.strptime(start_time, "%Y-%m-%d %H:%M")
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid start_time '{start_time}'. Use 'YYYY-MM-DD HH:MM'.",
        ) from e
    remaining_hours = 36  # 2160 minutes = 36 hours
    end_datetime = start_datetime

    while remaining_hours > 0:
        end_datetime += timedelta(hours=1)
        # Skip if it's weekend (5 = Saturday, 6 = Sunday)
        if end_datetime.weekday() not in [5, 6]:
            remaining_hours -= 1
            
    end_time = end_datetime.strftime("%Y-%m-%d %H:%M")

    access_token = await get_access_token()
    intervals = utils.generate_intervals(start_time, end_time)

    external_api_url = f"https://api.servicetitan.io/dispatch/v2/tenant/{TENANT_ID}/capacity"
    headers = {
        "Authorization": access_token,
        "ST-App-Key": APP_ID,
        "Content-Type": "application/json",
    }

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
        try:
            response = requests.post(external_api_url, json=payload, headers=headers, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as e:
            logger.exception("Capacity request to ServiceTitan failed")
            raise HTTPException(status_code=502, detail=f"Request error: {e}") from e

        if response.status_code == 200:
            try:
                availabilities = response.json().get("availabilities") or []
            except ValueError as e:
                logger.exception("Capacity response was not valid JSON: %s", response.text)
                raise HTTPException(
                    status_code=502,
                    detail="ServiceTitan returned a malformed capacity response",
                ) from e
            logger.info("Len of availabilities: %s", len(availabilities))
            for slot in availabilities:
                if slot.get("isAvailable"):
                    # if previous_slot and previous_slot["endtime"] == interval["starttime"]:
                    #     # Extend the previous slot's end time
                    #     previous_slot["endtime"] = interval["endtime"]
                    # else:
                    # # Add a new slot
                    #     previous_slot = interval
                    available_slot = {
                        "starttime": slot.get("start"),
                        "endtime": slot.get("end"),
                    }
                    available_slots.append(available_slot)
                # Ensure Service Length Fits:
                # Filter out slots that don’t meet the required service duration (e.g., 30 minutes).

        else:
            logger.error("Capacity call failed with status %s: %s", response.status_code, response.text)
            raise HTTPException(
                status_code=response.status_code,
                detail=f"External API call failed with status code {response.status_code}: {response.text}",
            )
        break

    # Return available slots in string format
    return {"available_slots": available_slots}


@router.post("/create-job/")
async def create_job(job_request: utils.jobCreateToolRequest):
    job_request = job_request.args

    # Convert EST to PST by adding 8 hours
    try:
        start_time = datetime.strptime(job_request.jobStartTime, "%Y-%m-%d %H:%M") + timedelta(hours=8)
        end_time = datetime.strptime(job_request.jobEndTime, "%Y-%m-%d %H:%M") + timedelta(hours=8)
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail="Invalid jobStartTime or jobEndTime. Use 'YYYY-MM-DD HH:MM'.",
        ) from e
    
    start_time_pst = start_time.strftime("%Y-%m-%d %H:%M")
    end_time_pst = end_time.strftime("%Y-%m-%d %H:%M")

    url = f"https://api.servicetitan.io/jpm/v2/tenant/{TENANT_ID}/jobs"
    access_token = await get_access_token()

    headers = {
        "Authorization": access_token,
        "ST-App-Key": APP_ID,
        "Content-Type": "application/json",
    }

    customer_id, location_id = await create_customer(job_request.customer)

    try:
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
        response = requests.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as e:
        logger.exception("Create job request to ServiceTitan failed")
        raise HTTPException(status_code=502, detail=f"Request error: {e}") from e

    if response.status_code != 200:
        logger.error("Create job failed with status %s: %s", response.status_code, response.text)
        raise HTTPException(
            status_code=response.status_code,
            detail=f"External API call failed with status code {response.status_code}: {response.text}",
        )
    return {"status": "Job request booked"}
