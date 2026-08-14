import uuid
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client

from app.api.auth import current_user
from app.core.db import get_session
from app.core.temporal import get_client

# Registration only, in routes: path, method, status code, response shape. Everything a route does
# lives in usecases, which knows nothing about HTTP and can be called from a test or a script.

Session = Annotated[AsyncSession, Depends(get_session)]
Temporal = Annotated[Client, Depends(get_client)]
Owner = Annotated[uuid.UUID, Depends(current_user)]
