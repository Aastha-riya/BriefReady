"""Verify the caller's Supabase access token. Fails closed when Supabase is not configured."""
import httpx
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from api import config
from core import supa

bearer = HTTPBearer(auto_error=False)


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    """Return the identity Supabase reports for the token. Never taken from the request body."""
    if credentials is None:
        raise HTTPException(401, "Sign in required.")
    url, key = config.get("SUPABASE_URL"), config.get("SUPABASE_PUBLISHABLE_KEY")
    if not url or not key:
        raise HTTPException(503, "Authentication is not configured on the server.")
    try:
        response = httpx.get(f"{url.rstrip('/')}/auth/v1/user", timeout=10,
                             headers={"apikey": key, "Authorization": f"Bearer {credentials.credentials}"})
    except httpx.HTTPError:
        raise HTTPException(503, "Could not reach the authentication service.")
    if response.status_code in (401, 403):
        raise HTTPException(401, "Your session is invalid or has expired.")
    if response.status_code != 200:
        raise HTTPException(503, "The authentication service returned an error.")
    user = response.json()
    return {"id": user["id"], "email": user.get("email"), "token": credentials.credentials}


def database(user: dict = Depends(current_user)):
    """A Supabase client that acts as this user, so Row Level Security applies."""
    return supa.rest_client(config.get("SUPABASE_URL"), config.get("SUPABASE_PUBLISHABLE_KEY"), user["token"])
