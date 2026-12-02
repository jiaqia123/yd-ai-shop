from sqlalchemy import Column, Integer, String

from app.db.postgres import Base

class Book(Base):
    __tablename__ = "books"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(100), index=True)
    author = Column(String(50), index=True)
