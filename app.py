# Start-up entry point.
# The whole app still lives in server.py. This file only loads it and adds the
# optional GitHub sign-in routes, so nothing in server.py has to change.
#
# Start command:  uvicorn app:app --host 0.0.0.0 --port 7860

from server import app, APP_TITLE

import github_auth

github_auth.install(app, APP_TITLE)

from coding_knowledge import router as coding_knowledge_router
app.include_router(coding_knowledge_router)

from brain_ingestion import router as brain_ingestion_router
app.include_router(brain_ingestion_router)

from code_selection_agent import router as code_selection_agent_router
app.include_router(code_selection_agent_router)

from youtube_discovery import router as youtube_discovery_router
app.include_router(youtube_discovery_router)

__all__ = ['app']
