"""PostgreSQL tables. Postgres is the source of truth for documents and chunks (decision D1)."""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class DocumentStatus:
    PENDING = "pending"  # Postgres rows written, vectors not (fully) written yet
    INDEXED = "indexed"  # Postgres and Pinecone both complete
    FAILED = "failed"  # last ingestion attempt raised an error


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'indexed', 'failed')", name="ck_documents_status"),
    )

    # Derived from the file path (deterministic), so the same file always gets the same ID.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(Text, unique=True)  # absolute file path
    file_type: Mapped[str] = mapped_column(String(16))
    content_hash: Mapped[str] = mapped_column(String(64))  # SHA-256 hex of the raw file bytes
    status: Mapped[str] = mapped_column(String(16), default=DocumentStatus.PENDING)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="Chunk.chunk_index"
    )


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (UniqueConstraint("document_id", "chunk_index"),)

    # "<document_id>:<chunk_index>", also used as the Pinecone vector ID.
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # No separate index needed: the (document_id, chunk_index) unique constraint's index
    # starts with document_id, so "all chunks of a document" queries already use it.
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    token_count: Mapped[int] = mapped_column(Integer)
    page: Mapped[int | None] = mapped_column(Integer)  # PDFs only, 1-based
    section: Mapped[str | None] = mapped_column(Text)  # nearest Markdown heading
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    document: Mapped[Document] = relationship(back_populates="chunks")
