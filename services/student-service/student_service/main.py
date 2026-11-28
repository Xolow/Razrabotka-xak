from club.config import Settings
from club.db import Database
from club.web import create_app

from student_service.api import private, public

settings = Settings(service="student")
database = Database(settings.database_url)
app = create_app(settings, database, outbox=True)
app.include_router(public)
app.include_router(private)
