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
    _add_missing_columns()

def _add_missing_columns():
    """Migration minimale : ajoute aux tables existantes les colonnes (nullables) apparues
    depuis leur création. Ne supprime ni ne modifie jamais rien."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            known = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in known:
                    ctype = col.type.compile(engine.dialect)
                    conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ctype}'))

def get_session():
    # expire_on_commit=False : sinon un objet renvoyé après un commit est sérialisé vide ({}).
    with Session(engine, expire_on_commit=False) as s:
        yield s
