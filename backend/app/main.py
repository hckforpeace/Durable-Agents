from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import connections, harnesses, runs, tool_servers

app = FastAPI(title="Durable Agents")

# The frontend is served by Vite on another port in development, so it is a cross origin caller.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(connections.router)
app.include_router(harnesses.router)
app.include_router(runs.launcher)
app.include_router(runs.router)
app.include_router(tool_servers.router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
