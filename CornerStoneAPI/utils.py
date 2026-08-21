from datetime import datetime, timedelta
from fastapi import HTTPException
from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional, Any


DATETIME_FORMAT = "%Y-%m-%d %H:%M"


def parse_datetime(value: str) -> datetime:
    return datetime.strptime(value, DATETIME_FORMAT)


def format_datetime(value: datetime) -> str:
    return value.strftime(DATETIME_FORMAT)


class ToolRequest(BaseModel):
    event: Optional[str] = None
    data: Optional[Any] = None
    args: Any


# Helper function to generate 15-minute intervals
def generate_intervals(start_time: str, end_time: str):

    try:
        start_dt = parse_datetime(start_time)
        end_dt = parse_datetime(end_time)
        intervals = []
        while start_dt < end_dt:
            interval_end = start_dt + timedelta(minutes=15)
            if interval_end > end_dt:
                break
            intervals.append(
                {"starttime": format_datetime(start_dt), "endtime": format_datetime(interval_end)}
            )
            start_dt = interval_end
        return intervals
    except ValueError as e:
        raise HTTPException(status_code=400, detail="Invalid date format. Use 'YYYY-MM-DD HH:MM'.")


class Address(BaseModel):
    street: str
    city: str
    zip: str

    model_config = ConfigDict(
        extra='allow',
    )



class Location(BaseModel):
    name: Optional[str] = "Home"
    address: Address


class CustomerCreateRequest(BaseModel):
    name: str = Field(description="Name of the customer")
    email: str = Field(description="Email of the customer")
    phone: str = Field(description="Phone number of the customer")
    type: Optional[str] = "Residential"
    locations: Location = Field(..., description="Locations for the customer")
    


class JobCreateRequest(BaseModel):
    customer: CustomerCreateRequest
    # customerId: int
    # locationId: int
    jobTypeId: int = Field(default=1, description="ID of the job type")
    jobStartTime: str = Field(
        default=format_datetime(datetime.now() + timedelta(hours=5)),
        description="Scheduled date in YYYY-MM-DD format",
    )
    jobEndTime: str = Field(
        default=format_datetime(datetime.now() + timedelta(hours=5, minutes=15)),
        description="Scheduled date in YYYY-MM-DD format",
    )
    # scheduledDate: str = Field(
    #     default=datetime.now().strftime("%Y-%m-%d"), description="Scheduled date in YYYY-MM-DD format"
    # )
    # scheduledTime: str = Field(default=datetime.now().strftime("%H:%M"), description="Scheduled time in HH:MM format")
    # summary: str = Field(..., description="Summary of the job")
    # description: str = Field(..., description="Detailed description of the job")

class jobCreateToolRequest(ToolRequest):
    args: JobCreateRequest

class getAvailableSlotsRequest(BaseModel):
    start_time: str
    jobTypeId: int
    # end_time: str

class getAvailableSlotsToolRequest(ToolRequest):
    args: getAvailableSlotsRequest
    