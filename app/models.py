"""Database tables. All times are stored in UTC."""
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Store(Base):
    __tablename__ = "stores"
    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="")


class Product(Base):
    """One article. Same for all stores."""

    __tablename__ = "products"
    sku: Mapped[str] = mapped_column(String(64), primary_key=True)
    ean: Mapped[str] = mapped_column(String(32), default="", index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    unit: Mapped[str] = mapped_column(String(32), default="")  # for example "1 kg", "500 ml"
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Price(Base):
    """A price for one product in one store, starting at valid_from.

    The current price is the newest row whose valid_from has passed.
    """

    __tablename__ = "prices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_code: Mapped[str] = mapped_column(ForeignKey("stores.code"), index=True)
    sku: Mapped[str] = mapped_column(ForeignKey("products.sku"), index=True)
    price: Mapped[float] = mapped_column(Float)
    promo_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    valid_from: Mapped[datetime] = mapped_column(DateTime, index=True)
    # True once labels were queued for this price.
    applied: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("store_code", "sku", "valid_from", name="uq_price_start"),)


class AccessPoint(Base):
    __tablename__ = "access_points"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    store_code: Mapped[str] = mapped_column(ForeignKey("stores.code"), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    online: Mapped[bool] = mapped_column(Boolean, default=True)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    info: Mapped[str] = mapped_column(String(200), default="", nullable=True)  # what the AP says about itself


class Label(Base):
    """One physical shelf label (tag)."""

    __tablename__ = "labels"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # the barcode printed on the tag
    store_code: Mapped[str] = mapped_column(ForeignKey("stores.code"), index=True)
    model: Mapped[str] = mapped_column(String(32))  # key in tag_models.TAG_MODELS
    ap_id: Mapped[str | None] = mapped_column(ForeignKey("access_points.id"), nullable=True)
    sku: Mapped[str | None] = mapped_column(ForeignKey("products.sku"), nullable=True, index=True)
    template: Mapped[str] = mapped_column(String(32), default="standard")
    last_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_update_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="new")  # new, ok, pending, failed
    battery: Mapped[int | None] = mapped_column(Integer, nullable=True)  # percent


class LabelUpdate(Base):
    """A job: send the latest picture to one label."""

    __tablename__ = "label_updates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label_id: Mapped[str] = mapped_column(ForeignKey("labels.id"), index=True)
    # pending -> (emulated/real AP that collects: sent -> delivered) -> ok / failed / skipped
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    reason: Mapped[str] = mapped_column(String(64), default="")
    force: Mapped[bool] = mapped_column(Boolean, default=False)
    tries: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    done_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # when the AP collected it
