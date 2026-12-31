"""BriefReady API. Run from backend/:  uvicorn api.main:app --reload --port 8000"""
import logging

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from api import config
from api.routes import analysis, documents, iris, projects
from core import supa
from core.db import PersistenceError





def create_app() -> FastAPI:
    app = FastAPI(title="BriefReady API")
    app.add_middleware(CORSMiddleware, allow_origins=config.allowed_origins(),
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type"])
    app.include_router(analysis.router)
    app.include_router(documents.router)
    app.include_router(projects.router)
    app.include_router(iris.router)

    @app.exception_handler(PersistenceError)
    def database_error(request, exc):
        status, message = {supa.NotFound: (404, "Not found."),
                           supa.Conflict: (409, "This change conflicts with the saved data. Reload and try again.")
                           }.get(type(exc), (502, "The database request failed."))
        if status == 502:
            logging.getLogger(__name__).error("%s", exc)
        return JSONResponse({"detail": message}, status_code=status)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app


app = create_app()
