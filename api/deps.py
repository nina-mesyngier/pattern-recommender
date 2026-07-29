from typing import Annotated, Optional
from fastapi import Cookie, HTTPException
import api.session as store


def require_session(
    session_id: Annotated[Optional[str], Cookie()] = None,
) -> store.SessionData:
    if not session_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    session = store.get(session_id)
    if not session:
        raise HTTPException(status_code=401, detail="Session expired — please log in again")
    return session
