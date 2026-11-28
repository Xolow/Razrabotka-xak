from club.config import Settings
from club.db import Database
from club.web import create_app

from event_service.api import events, private, registrations
from event_service.historical import history_router

settings = Settings(service="event")
database = Database(settings.database_url)
app = create_app(settings, database, outbox=True)
app.include_router(events)
app.include_router(registrations)
app.include_router(history_router)
app.include_router(private)
