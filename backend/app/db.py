from sqlmodel import SQLModel, create_engine, Session
from sqlalchemy import event

DB_URL = "sqlite:///data/app.db"
# timeout=30 : attend le verrou jusqu'à 30 s au lieu d'échouer (ingestion en tâche de
# fond + requêtes UI accèdent à la base en parallèle, cf. ingest.trigger_ingest).
engine = create_engine(DB_URL, connect_args={"check_same_thread": False, "timeout": 30})

@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")      # lecteurs concurrents pendant une écriture
    cur.execute("PRAGMA busy_timeout=30000")    # attend le verrou au lieu de « database is locked »
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.close()

def init_db():
    import os
    os.makedirs("data", exist_ok=True)
    SQLModel.metadata.create_all(engine)

def get_session():
    with Session(engine) as s:
        yield s
