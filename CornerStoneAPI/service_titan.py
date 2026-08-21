import requests
from fastapi import HTTPException


AUTH_URL_INT = "https://auth-integration.servicetitan.io/connect/token"
AUTH_URL = "https://auth.servicetitan.io/connect/token"
CLIENT_ID = "cid.g4y7nxozzkzfjamb8dttxh9xj"
CLIENT_SECRET = "cs1.hp5lbxkaeuznsr0rpnrpldo8gj347rmp7t1rq0ngsoj3q91jom"
TENANT_ID = 488267682
APP_ID = "ak1.huv221jqp2ky1gsaspj857kjf"


async def get_access_token():
    try:
        response = requests.post(
            AUTH_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials", "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET},
        )
        if response.status_code == 200:
            token_data = response.json()
            return token_data.get("access_token")
        else:
            raise HTTPException(status_code=response.status_code, detail=f"Authentication failed: {response.text}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get access token: {str(e)}")


def build_tenant_url(api_area: str, resource: str) -> str:
    return f"https://api.servicetitan.io/{api_area}/v2/tenant/{TENANT_ID}/{resource}"


async def get_request_headers():
    access_token = await get_access_token()
    return {
        "Authorization": access_token,
        "ST-App-Key": APP_ID,
        "Content-Type": "application/json",
    }


def parse_response(response, context: str):
    if response.status_code == 200:
        return response.json()
    raise HTTPException(
        status_code=response.status_code,
        detail=f"{context}: {response.text}",
    )
