from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker


def database(url: str) -> sessionmaker[Session]:
    return sessionmaker(create_engine(url, pool_pre_ping=True, hide_parameters=True), expire_on_commit=False)
