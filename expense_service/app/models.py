from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db


class CategoryModel(db.Model):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Просто Integer без ForeignKey, бо users в іншій БД
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    records: Mapped[list["RecordModel"]] = relationship(
        back_populates="category", cascade="all, delete-orphan"
    )

    def __init__(self, name: str, user_id: int | None = None) -> None:
        self.name = name
        self.user_id = user_id


class RecordModel(db.Model):
    __tablename__ = "records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Просто Integer без ForeignKey
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    category_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("categories.id", ondelete="CASCADE"), nullable=False
    )
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )

    category: Mapped["CategoryModel"] = relationship(back_populates="records")

    def __init__(self, user_id: int, category_id: int, amount: float) -> None:
        self.user_id = user_id
        self.category_id = category_id
        self.amount = amount