from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db


class UserModel(db.Model):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), default="user", nullable=False)

    categories: Mapped[list["CategoryModel"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    records: Mapped[list["RecordModel"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    def __init__(self, name: str, password_hash: str, role: str = "user") -> None:
        self.name = name
        self.password_hash = password_hash
        self.role = role


class CategoryModel(db.Model):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )

    user: Mapped["UserModel | None"] = relationship(back_populates="categories")
    records: Mapped[list["RecordModel"]] = relationship(
        back_populates="category", cascade="all, delete-orphan"
    )

    def __init__(self, name: str, user_id: int | None = None) -> None:
        self.name = name
        self.user_id = user_id


class RecordModel(db.Model):
    __tablename__ = "records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    category_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("categories.id", ondelete="CASCADE"), nullable=False
    )
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )

    user: Mapped["UserModel"] = relationship(back_populates="records")
    category: Mapped["CategoryModel"] = relationship(back_populates="records")

    def __init__(self, user_id: int, category_id: int, amount: float) -> None:
        self.user_id = user_id
        self.category_id = category_id
        self.amount = amount