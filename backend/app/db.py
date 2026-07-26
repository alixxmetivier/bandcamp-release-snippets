from sqlmodel import SQLModel, create_engine, Session

DB_URL = "sqlite:///data/app.db"
engine = create_engine(DB_URL, connect_args={"check_same_thread": False})

def init_db():
    import os
    os.makedirs("data", exist_ok=True)
    SQLModel.metadata.create_all(engine)

def get_session():
    with Session(engine) as s:
        yield s
