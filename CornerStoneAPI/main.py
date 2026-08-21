import hmac
import logging
import os
import requests
from typing import Optional, Tuple
import CornerStoneAPI.utils as utils
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Security
from fastapi.security import APIKeyHeader

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 30

# Configuration for authentication
AUTH_URL_INT = "https://auth-integration.servicetitan.io/connect/token"
AUTH_URL = "https://auth.servicetitan.io/connect/token"


def required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        logger.error("Missing required environment variable: %s", name)
        raise HTTPException(status_code=500, detail="Server configuration error")
    return value


api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def require_api_key(api_key: Optional[str] = Security(api_key_header)) -> None:
    expected = required_env("API_KEY")
    if not api_key or not hmac.compare_digest(api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


router = APIRouter(dependencies=[Depends(require_api_key)])


# Function to generate access token: https://developer.servicetitan.io/docs/get-going-first-api-call/
async def get_access_token():
    try:
        response = requests.post(
            AUTH_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "client_credentials",
                "client_id": required_env("SERVICETITAN_CLIENT_ID"),
                "client_secret": required_env("SERVICETITAN_CLIENT_SECRET"),
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException:
        logger.exception("Request to ServiceTitan auth endpoint failed")
        raise HTTPException(status_code=502, detail="Failed to get access token")

    if response.status_code != 200:
        logger.error("Authentication failed (%s): %s", response.status_code, response.text)
        raise HTTPException(status_code=502, detail="Failed to get access token")
    return response.json().get("access_token")


def parse_datetime(value: str, field_name: str) -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M")
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {field_name}. Use 'YYYY-MM-DD HH:MM'.",
        )


# Create new customer in system: https://developer.servicetitan.io/api-details/#api=tenant-crm-v2&operation=Customers_Create&definition=Crm.V2.Customers.CustomerAddress
@router.post("/create-customer/")
async def create_customer(customer: utils.CustomerCreateRequest) -> Tuple[str, str]:

    url = f"https://api.servicetitan.io/crm/v2/tenant/{required_env('SERVICETITAN_TENANT_ID')}/customers"

    access_token = await get_access_token()
    headers = {
        "Authorization": access_token,
        "ST-App-Key": required_env("SERVICETITAN_APP_ID"),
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
        response = requests.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT_SECONDS)
        if response.status_code == 200:
            data = response.json()
            customer_id = data.get("id")
            locations = data.get("locations") or []
            if not customer_id or not locations:
                logger.error("Unexpected customer creation response: %s", data)
                raise HTTPException(status_code=502, detail="Failed to create customer")
            return (customer_id, locations[0].get("id"))
        logger.error("Failed to create customer (%s): %s", response.status_code, response.text)
        raise HTTPException(status_code=502, detail="Failed to create customer")
    except requests.RequestException:
        logger.exception("Request to ServiceTitan customers endpoint failed")
        raise HTTPException(status_code=502, detail="Failed to create customer")


# Main API endpoint: https://developer.servicetitan.io/api-details/#api=tenant-dispatch-v2&operation=Capacity_GetList
@router.post("/get-available-slots/")
async def get_available_slots(availabilityRequest: utils.getAvailableSlotsToolRequest):
    start_time = availabilityRequest.args.start_time
    jobTypeId = availabilityRequest.args.jobTypeId
    
    # Calculate end datetime skipping weekends
    start_datetime = parse_datetime(start_time, "start_time")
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

    external_api_url = (
        f"https://api.servicetitan.io/dispatch/v2/tenant/{required_env('SERVICETITAN_TENANT_ID')}/capacity"
    )
    headers = {
        "Authorization": access_token,
        "ST-App-Key": required_env("SERVICETITAN_APP_ID"),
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
        response = requests.post(
            external_api_url, json=payload, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS
        )

        if response.status_code == 200:
            data = response.json()
            availabilities = data.get("availabilities") or []
            for slot in availabilities:
                if slot["isAvailable"]:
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

        else:
            logger.error("Capacity lookup failed (%s): %s", response.status_code, response.text)
            raise HTTPException(status_code=502, detail="Failed to fetch available slots")
        break

    # Return available slots in string format
    return {"available_slots": available_slots}


@router.post("/create-job/")
async def create_job(job_request: utils.jobCreateToolRequest):
    job_request = job_request.args

    # Convert EST to PST by adding 8 hours
    start_time = parse_datetime(job_request.jobStartTime, "jobStartTime") + timedelta(hours=8)
    end_time = parse_datetime(job_request.jobEndTime, "jobEndTime") + timedelta(hours=8)

    start_time_pst = start_time.strftime("%Y-%m-%d %H:%M")
    end_time_pst = end_time.strftime("%Y-%m-%d %H:%M")

    url = f"https://api.servicetitan.io/jpm/v2/tenant/{required_env('SERVICETITAN_TENANT_ID')}/jobs"
    access_token = await get_access_token()

    headers = {
        "Authorization": access_token,
        "ST-App-Key": required_env("SERVICETITAN_APP_ID"),
        "Content-Type": "application/json",
    }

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
        response = requests.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT_SECONDS)
        if response.status_code == 200:
            return {"status": "Job request booked"}
        logger.error("Job creation failed (%s): %s", response.status_code, response.text)
        raise HTTPException(status_code=502, detail="Failed to create job")
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unexpected error while creating job")
        raise HTTPException(status_code=500, detail="Internal server error")
