"""书籍接口（/books）—— 学习用的最简 CRUD 示例

保留原因：这是「一行 CRUD + 404 照样能跑」的参照实现，
           对比 admin/ 里的正式资源能看出规则层（app/service/）到底解决了什么问题。

不挂鉴权，谁都能增删改 → 按"不区分角色"归到 comment/。
⚠️ 它不是商城业务的一部分，别照着它写新接口：
    没有 service 层、没有 response_model、没有分页结构，正式资源请看 admin/ 下的文件。
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.books import Book
from app.schemas.books import BookCreate, BookUpdate

router = APIRouter(prefix="/books", tags=["books"])


@router.post("", status_code=201)
def create_book(book_in: BookCreate, db: Session = Depends(get_db)):
    db_book = Book(**book_in.model_dump())
    db.add(db_book)
    db.commit()
    db.refresh(db_book)
    return db_book


@router.get("")
def read_books(page: int = 1, limit: int = 10, db: Session = Depends(get_db)):
    skip = (page - 1) * limit
    books = db.query(Book).offset(skip).limit(limit).all()
    return books


@router.get("/{book_id}")
def read_book(book_id: int, db: Session = Depends(get_db)):
    book = db.query(Book).filter(Book.id == book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="书籍不存在")
    return book


@router.post("/{book_id}/update")
def update_book(book_id: int, book_update: BookUpdate, db: Session = Depends(get_db)):
    book = db.query(Book).filter(Book.id == book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="书籍不存在")

    if book_update.title is not None:
        book.title = book_update.title
    if book_update.author is not None:
        book.author = book_update.author

    db.commit()
    db.refresh(book)
    return book


@router.post("/{book_id}/delete")
def delete_book(book_id: int, db: Session = Depends(get_db)):
    book = db.query(Book).filter(Book.id == book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="书籍不存在")
    db.delete(book)
    db.commit()
    return {"message": "删除成功"}
