"""Core data model (spec section 5). Every table supports the audit layer.

Confidence floats are 0..1 unless noted. All times are UTC ISO strings or datetimes.
"""
from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# NOTE: JSON is dialect-agnostic (SQLAlchemy renders it for SQLite as TEXT-backed
# JSON via the JSON type); keep types portable so DuckDB/Postgres stays possible.


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    table_name: Mapped[str] = mapped_column(String(64), index=True)
    row_id: Mapped[str | None] = mapped_column(String(64))
    field: Mapped[str] = mapped_column(String(128))
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str | None] = mapped_column(String(128))


class Company(Base):
    __tablename__ = "company"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    canonical_name: Mapped[str] = mapped_column(String(255), index=True)
    legal_name: Mapped[str | None] = mapped_column(String(255))
    domain: Mapped[str | None] = mapped_column(String(255), index=True)
    country: Mapped[str | None] = mapped_column(String(8), index=True)
    city: Mapped[str | None] = mapped_column(String(128))
    address: Mapped[str | None] = mapped_column(Text)
    registry_id: Mapped[str | None] = mapped_column(String(64))
    vat_id: Mapped[str | None] = mapped_column(String(64))
    lei: Mapped[str | None] = mapped_column(String(32))
    type: Mapped[str | None] = mapped_column(String(64))
    size_band: Mapped[str | None] = mapped_column(String(32))
    tier: Mapped[int | None] = mapped_column(Integer, index=True)
    score: Mapped[float | None] = mapped_column(Float)
    state: Mapped[str] = mapped_column(String(32), default="active", index=True)
    state_reason: Mapped[str | None] = mapped_column(String(255))
    tags: Mapped[list | None] = mapped_column(JSON, default=list)
    parent_company_id: Mapped[int | None] = mapped_column(ForeignKey("company.id"))
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_enriched: Mapped[datetime | None] = mapped_column(DateTime)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    # 04_M9 s4.3 (revision 0002): intake additions, all nullable for old rows
    display_name: Mapped[str | None] = mapped_column(String(200))
    website_url: Mapped[str | None] = mapped_column(Text)
    richness: Mapped[str | None] = mapped_column(String(20))
    needs: Mapped[list | None] = mapped_column(JSON)
    intake_door: Mapped[str | None] = mapped_column(String(1))
    attributes: Mapped[dict | None] = mapped_column(JSON)
    first_source: Mapped[str | None] = mapped_column(String(80))


class CompanyAlias(Base):
    __tablename__ = "company_alias"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    alias: Mapped[str] = mapped_column(String(255), index=True)
    script: Mapped[str | None] = mapped_column(String(16))
    kind: Mapped[str | None] = mapped_column(String(16))  # legal|trade|brand|local|translit
    __table_args__ = (UniqueConstraint("company_id", "alias", "kind"),)


class CompanyStage(Base):
    """Per-company stage gating (04_M9 s4.3, revision 0003).

    Replaces the single-row `enrich_checkpoint` for gating; the checkpoint
    stays for the coverage meters (compatibility shim, M9.4.4). Stage names:
    light, score, deep, people, paid; status: pending|running|done|skipped|
    failed.
    """

    __tablename__ = "company_stage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"))
    stage: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(12))
    detail: Mapped[dict | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("company_id", "stage"),)


class SourceRecord(Base):
    """Raw ingested row. Idempotency key: (source, raw_hash)."""

    __tablename__ = "source_record"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(64), index=True)
    expo_edition_id: Mapped[int | None] = mapped_column(ForeignKey("expo_edition.id"))
    raw_hash: Mapped[str] = mapped_column(String(64), index=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("company.id"), index=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("source", "raw_hash"),)


class Expo(Base):
    __tablename__ = "expo"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    # 04_M9 s4.3 (revision 0002): expo registry columns, nullable for old rows
    source_id: Mapped[int | None] = mapped_column(ForeignKey("source.id"))
    website: Mapped[str | None] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(String(60))
    city: Mapped[str | None] = mapped_column(String(80))
    venue: Mapped[str | None] = mapped_column(String(200))
    industry_tags: Mapped[list | None] = mapped_column(JSON)
    status: Mapped[str | None] = mapped_column(String(12))  # upcoming|past|unknown
    next_start: Mapped[date | None] = mapped_column(Date)
    next_end: Mapped[date | None] = mapped_column(Date)
    exhibitor_list_url: Mapped[str | None] = mapped_column(Text)
    list_strategy: Mapped[str | None] = mapped_column(String(40))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_mined_at: Mapped[datetime | None] = mapped_column(DateTime)
    rows_last: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime | None] = mapped_column(DateTime)


class ExpoEdition(Base):
    __tablename__ = "expo_edition"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    expo_id: Mapped[int] = mapped_column(ForeignKey("expo.id"), index=True)
    year: Mapped[int] = mapped_column(Integer, index=True)
    # 04_M9 s4.3 (revision 0002), nullable for old rows
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    exhibitor_list_url: Mapped[str | None] = mapped_column(Text)
    exhibitor_count: Mapped[int | None] = mapped_column(Integer)
    mined_at: Mapped[datetime | None] = mapped_column(DateTime)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("source.id"))


class ExpoAppearance(Base):
    __tablename__ = "expo_appearance"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    edition_id: Mapped[int] = mapped_column(ForeignKey("expo_edition.id"), index=True)
    booth: Mapped[str | None] = mapped_column(String(64))
    listed_products: Mapped[list | None] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("company_id", "edition_id", "booth"),)


class Person(Base):
    __tablename__ = "person"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    name_local: Mapped[str | None] = mapped_column(String(255))
    title: Mapped[str | None] = mapped_column(String(255))
    title_normalized: Mapped[str | None] = mapped_column(String(255), index=True)
    seniority: Mapped[str | None] = mapped_column(String(32), index=True)
    department: Mapped[str | None] = mapped_column(String(64))
    is_decision_maker: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (Index("ix_person_company_name", "company_id", "full_name"),)


class ContactPoint(Base):
    __tablename__ = "contact_point"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_type: Mapped[str] = mapped_column(String(16), index=True)  # company|person
    owner_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(24), index=True)  # email|phone|linkedin|...
    value: Mapped[str] = mapped_column(String(512), index=True)
    source_url: Mapped[str | None] = mapped_column(Text)
    found_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    verified_status: Mapped[str] = mapped_column(
        String(24), default="unverified"
    )  # published|pattern-guessed|verified|bounced
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    is_historical: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("owner_type", "owner_id", "kind", "value"),)


class Product(Base):
    __tablename__ = "product"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    latin_name: Mapped[str | None] = mapped_column(String(128))
    part: Mapped[str | None] = mapped_column(String(64))
    forms: Mapped[list | None] = mapped_column(JSON)
    conventional: Mapped[bool] = mapped_column(Boolean, default=True)
    organic: Mapped[bool] = mapped_column(Boolean, default=False)


class ProductName(Base):
    __tablename__ = "product_name"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"), index=True)
    language: Mapped[str] = mapped_column(String(8), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # common|synonym|latin|trade|misspelling
    name: Mapped[str] = mapped_column(String(192), index=True)


class HsCandidate(Base):
    __tablename__ = "hs_candidate"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"), index=True)
    hs_code: Mapped[str] = mapped_column(String(16), index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)


class ProductMatch(Base):
    __tablename__ = "product_match"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"), index=True)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    matched_term: Mapped[str | None] = mapped_column(String(192))
    lang: Mapped[str | None] = mapped_column(String(8))
    evidence_url: Mapped[str | None] = mapped_column(Text)
    evidence_snippet: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("company_id", "product_id", "matched_term"),)


class Persona(Base):
    __tablename__ = "persona"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    persona_id: Mapped[str] = mapped_column(String(8), unique=True)  # P1..P8
    name: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict | None] = mapped_column(JSON)
    embedding: Mapped[list | None] = mapped_column(JSON)


class CompanyPersona(Base):
    __tablename__ = "company_persona"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    persona_id: Mapped[int] = mapped_column(ForeignKey("persona.id"), index=True)
    similarity: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (UniqueConstraint("company_id", "persona_id"),)


class ScoreRun(Base):
    __tablename__ = "score_run"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    components: Mapped[dict | None] = mapped_column(JSON)
    total: Mapped[float] = mapped_column(Float, default=0.0)
    tier: Mapped[int | None] = mapped_column(Integer)
    weights_version: Mapped[int] = mapped_column(Integer, default=1)


class Shipment(Base):
    __tablename__ = "shipment"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(64), index=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("company.id"), index=True)
    shipper: Mapped[str | None] = mapped_column(String(255))
    consignee: Mapped[str | None] = mapped_column(String(255))
    date: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    hs_code: Mapped[str | None] = mapped_column(String(16), index=True)
    product_desc: Mapped[str | None] = mapped_column(Text)
    qty: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String(16))
    value_usd: Mapped[float | None] = mapped_column(Float)
    origin: Mapped[str | None] = mapped_column(String(8))
    dest: Mapped[str | None] = mapped_column(String(8), index=True)
    raw_json: Mapped[dict | None] = mapped_column(JSON)


class TradeFlow(Base):
    __tablename__ = "trade_flow"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    reporter: Mapped[str] = mapped_column(String(8), index=True)
    partner: Mapped[str] = mapped_column(String(8), index=True)
    hs: Mapped[str] = mapped_column(String(16), index=True)
    period: Mapped[str] = mapped_column(String(16), index=True)  # e.g. 2025-01
    value_usd: Mapped[float | None] = mapped_column(Float)
    qty: Mapped[float | None] = mapped_column(Float)
    unit_value: Mapped[float | None] = mapped_column(Float)
    __table_args__ = (UniqueConstraint("reporter", "partner", "hs", "period"),)


class MarketSignal(Base):
    """Demand signals (spec section 15): Google Trends, PubMed counts, FX, GDELT.

    Addition to the core table list, logged in docs/DECISIONS.md: the spec's
    section-5 core tables have no home for demand signals, but section 15
    requires storing them. One row per (source, subject, period).
    """

    __tablename__ = "market_signal"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32), index=True)  # trends|pubmed|fx|gdelt
    subject: Mapped[str] = mapped_column(String(128), index=True)  # product / currency pair / topic
    period: Mapped[str] = mapped_column(String(16), index=True)
    value: Mapped[float | None] = mapped_column(Float)
    raw_json: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("source", "subject", "period"),)


class ArchiveSnapshot(Base):
    __tablename__ = "archive_snapshot"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url: Mapped[str] = mapped_column(Text, index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, index=True)
    source: Mapped[str] = mapped_column(String(32))  # wayback|commoncrawl|archive.today
    content_hash: Mapped[str | None] = mapped_column(String(64))
    extracted_json: Mapped[dict | None] = mapped_column(JSON)


class OutreachEvent(Base):
    __tablename__ = "outreach_event"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("person.id"))
    channel: Mapped[str] = mapped_column(String(24), index=True)
    direction: Mapped[str | None] = mapped_column(String(8))  # out|in
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    subject: Mapped[str | None] = mapped_column(String(255))
    outcome: Mapped[str | None] = mapped_column(String(32))
    notes: Mapped[str | None] = mapped_column(Text)


class Quote(Base):
    __tablename__ = "quote"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    products: Mapped[list | None] = mapped_column(JSON)
    qty: Mapped[float | None] = mapped_column(Float)
    incoterm: Mapped[str | None] = mapped_column(String(8))
    price: Mapped[float | None] = mapped_column(Float)
    currency: Mapped[str | None] = mapped_column(String(8))
    date: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str | None] = mapped_column(String(24))


class Sample(Base):
    __tablename__ = "sample"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    product_ids: Mapped[list | None] = mapped_column(JSON)
    status: Mapped[str | None] = mapped_column(String(24), index=True)
    shipping_terms: Mapped[str | None] = mapped_column(String(64))
    date: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)


class ContentItem(Base):
    __tablename__ = "content_item"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[str | None] = mapped_column(Text)
    image_brief: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ContentSuggestion(Base):
    __tablename__ = "content_suggestion"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    content_id: Mapped[int] = mapped_column(ForeignKey("content_item.id"), index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    decision: Mapped[str] = mapped_column(String(8))  # send|skip
    reason: Mapped[str | None] = mapped_column(Text)


class Job(Base):
    __tablename__ = "job"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[str] = mapped_column(String(64), unique=True)
    cron: Mapped[str | None] = mapped_column(String(64))
    params: Mapped[dict | None] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    retries: Mapped[int] = mapped_column(Integer, default=0)


class JobRun(Base):
    __tablename__ = "job_run"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[str] = mapped_column(String(64), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str | None] = mapped_column(String(16))  # ok|error|skipped
    error: Mapped[str | None] = mapped_column(Text)


class SearchCache(Base):
    __tablename__ = "search_cache"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cache_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    engine: Mapped[str | None] = mapped_column(String(32))
    results_json: Mapped[dict | None] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LlmCallLog(Base):
    __tablename__ = "llm_call_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), index=True)
    model: Mapped[str | None] = mapped_column(String(64))
    task: Mapped[str | None] = mapped_column(String(64))
    prompt_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    tokens_in: Mapped[int | None] = mapped_column(Integer)
    tokens_out: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[str | None] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LlmCache(Base):
    """Completed LLM responses keyed by prompt hash (spec section 9).

    Addition to the core table list, logged in docs/DECISIONS.md: the spec
    requires prompt-hash caching but names no table. One row per (provider,
    model, prompt_hash).
    """

    __tablename__ = "llm_cache"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    prompt_hash: Mapped[str] = mapped_column(String(64), index=True)
    provider: Mapped[str] = mapped_column(String(32), index=True)
    model: Mapped[str] = mapped_column(String(64))
    task: Mapped[str | None] = mapped_column(String(64))
    response_text: Mapped[str] = mapped_column(Text)
    tokens_in: Mapped[int | None] = mapped_column(Integer)
    tokens_out: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("provider", "model", "prompt_hash"),)


class EnrichCheckpoint(Base):
    """Per-company enrichment checkpoint (spec section 6: resumable queue).

    Addition to the core table list, logged in docs/DECISIONS.md: the spec
    requires checkpointed, resumable per-company work but names no table.
    One row per company; `stage` is the last COMPLETED stage (s0..s4), so a
    forced stop resumes at the next stage.
    """

    __tablename__ = "enrich_checkpoint"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), unique=True, index=True)
    stage: Mapped[str] = mapped_column(String(8), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")
    # status values: pending|running|done|failed
    detail: Mapped[dict | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class PaidToolCall(Base):
    """One paid-tool (Apollo/Hunter) API call, S7 paid gate (spec section 12.9).

    Addition to the core table list, logged in docs/DECISIONS.md: the monthly
    credit budget must be enforced across runs, which needs persisted usage.
    Append-only; the budget check sums credits over the calendar month.
    """

    __tablename__ = "paid_tool_call"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    tool: Mapped[str] = mapped_column(String(32), index=True)  # apollo|hunter
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    credits: Mapped[float] = mapped_column(Float, default=0.0)
    outcome: Mapped[str] = mapped_column(String(32))  # ok|no_key|error|skipped_budget
    detail: Mapped[dict | None] = mapped_column(JSON)


class Forecast(Base):
    """Per company x product order forecast (spec section 15, M7).

    Addition to the core table list, logged in docs/DECISIONS.md: the spec
    requires forecast output (window, quantity range, value range, confidence)
    but names no table. One row per (company, product_key) where product_key
    is the HS code or 'all'; recomputes overwrite (unique constraint).
    """

    __tablename__ = "forecast"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    product_key: Mapped[str] = mapped_column(String(16), index=True)  # hs code or "all"
    n_shipments: Mapped[int] = mapped_column(Integer, default=0)
    last_shipment: Mapped[datetime | None] = mapped_column(DateTime)
    median_interval_days: Mapped[float | None] = mapped_column(Float)
    window_start: Mapped[datetime | None] = mapped_column(DateTime)
    window_end: Mapped[datetime | None] = mapped_column(DateTime)
    qty_min: Mapped[float | None] = mapped_column(Float)
    qty_max: Mapped[float | None] = mapped_column(Float)
    unit_value_usd: Mapped[float | None] = mapped_column(Float)
    uv_source: Mapped[str | None] = mapped_column(String(24))  # shipments|trade_flow|default
    value_min_usd: Mapped[float | None] = mapped_column(Float)
    value_max_usd: Mapped[float | None] = mapped_column(Float)
    seasonality_index: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[str] = mapped_column(String(8), default="low")  # low|medium|high
    detail: Mapped[dict | None] = mapped_column(JSON)
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("company_id", "product_key"),)


# ---------------------------------------------------------------------------
# 04_M9 s4.3 pipeline tables (revision 0002_pipeline_tables, task M9.1.1)


class PipelineRun(Base):
    """One row per user action or scheduled seed (04_M9 s4.3)."""

    __tablename__ = "pipeline_run"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # kind: discover|mine|search|import|enrich|manual
    kind: Mapped[str | None] = mapped_column(String(20))
    door: Mapped[str | None] = mapped_column(String(1))   # 'A','B','C'
    label: Mapped[str | None] = mapped_column(String(200))
    params: Mapped[dict | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str | None] = mapped_column(String(12))
    counts: Mapped[dict | None] = mapped_column(JSON)
    notes: Mapped[str | None] = mapped_column(Text)


class WorkItem(Base):
    """The pipeline queue (04_M9 s4.3, s6).

    Claimed via ix_work_claim (status, run_after, priority). uq_work_active is
    a PARTIAL unique index: only queued/running rows with a dedupe_key collide
    (created with raw SQL in the migration, as SQLite partial indexes need).
    """

    __tablename__ = "work_item"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_type: Mapped[str] = mapped_column(String(40))
    entity_type: Mapped[str | None] = mapped_column(String(20))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    payload: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(12), default="queued")
    # queued|running|done|failed|dead|cancelled
    priority: Mapped[int] = mapped_column(Integer, default=50)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_after: Mapped[datetime | None] = mapped_column(DateTime)
    locked_by: Mapped[str | None] = mapped_column(String(40))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    error: Mapped[str | None] = mapped_column(Text)  # last error, 2000 chars max
    result: Mapped[dict | None] = mapped_column(JSON)  # small summary, never page bodies
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("work_item.id"))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("pipeline_run.id"))
    dedupe_key: Mapped[str | None] = mapped_column(String(200))
    # deferrals (05_M10 S3, task M10.1.1): times re-queued by queue.defer()
    # without consuming an attempt (quota/cooldown waits)
    deferrals: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    __table_args__ = (
        Index("ix_work_claim", "status", "run_after", "priority"),
        Index("uq_work_active", "job_type", "dedupe_key", unique=True,
              sqlite_where=text(
                  "status IN ('queued','running') AND dedupe_key IS NOT NULL")),
    )


class Source(Base):
    """Registry of websites Door A can mine (04_M9 s4.3).

    `url` is normalized (scheme + host + path, no tracking query); the unique
    index is on lower(url) so tracking-query/case variants collide.
    """

    __tablename__ = "source"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # kind: expo|directory|association|chamber|marketplace|other
    kind: Mapped[str | None] = mapped_column(String(20))
    name: Mapped[str | None] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(Text)
    host: Mapped[str | None] = mapped_column(String(120))
    country: Mapped[str | None] = mapped_column(String(60))
    recipe: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[str | None] = mapped_column(String(12), default="new")
    # new|active|dormant|failing|disabled
    discovered_via: Mapped[str | None] = mapped_column(String(20))  # seed|search|link|manual
    discovered_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_probed_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_mined_at: Mapped[datetime | None] = mapped_column(DateTime)
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_rows: Mapped[int | None] = mapped_column(Integer)
    total_rows: Mapped[int | None] = mapped_column(Integer)
    fail_count: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (Index("uq_source_url_lower", func.lower(url), unique=True),)


class ScrapeRun(Base):
    """Door A run inspector history (04_M9 s4.3, s7.7). Not audited (s4.1)."""

    __tablename__ = "scrape_run"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("source.id"), index=True)
    expo_id: Mapped[int | None] = mapped_column(ForeignKey("expo.id"), index=True)
    work_item_id: Mapped[int | None] = mapped_column(ForeignKey("work_item.id"))
    url: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    ok: Mapped[bool | None] = mapped_column(Boolean)
    strategy: Mapped[str | None] = mapped_column(String(40))
    rung: Mapped[int | None] = mapped_column(Integer)
    pages: Mapped[int | None] = mapped_column(Integer)
    rows_found: Mapped[int | None] = mapped_column(Integer)
    rows_new: Mapped[int | None] = mapped_column(Integer)
    # [{scenario, ok, rows, ms, http_status, error}]
    attempts: Mapped[list | None] = mapped_column(JSON)
    sample: Mapped[list | None] = mapped_column(JSON)    # first 5 rows
    error_class: Mapped[str | None] = mapped_column(String(30))
    # blocked|needs_js|no_list|parse_empty|network|timeout|unknown
    notes: Mapped[str | None] = mapped_column(Text)


class SearchRun(Base):
    """Door B run log (04_M9 s4.3, s8.5). Not audited (s4.1)."""

    __tablename__ = "search_run"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    engine: Mapped[str | None] = mapped_column(String(30))
    query: Mapped[str | None] = mapped_column(Text)
    query_type: Mapped[str | None] = mapped_column(String(20))
    country: Mapped[str | None] = mapped_column(String(60))
    language: Mapped[str | None] = mapped_column(String(10))
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    ok: Mapped[bool | None] = mapped_column(Boolean)
    result_count: Mapped[int | None] = mapped_column(Integer)
    classified: Mapped[dict | None] = mapped_column(JSON)  # counts per result class
    error: Mapped[str | None] = mapped_column(Text)
    work_item_id: Mapped[int | None] = mapped_column(ForeignKey("work_item.id"))
    # outcome + engine_chain (05_M10 s11.4, task M10.1.1): the run's final
    # outcome class and the engines tried, each with its outcome
    outcome: Mapped[str | None] = mapped_column(String(24))
    engine_chain: Mapped[list | None] = mapped_column(JSON)  # [{engine, outcome, ms}]


class ImportBatch(Base):
    """Door C import bookkeeping (04_M9 s4.3, s9)."""

    __tablename__ = "import_batch"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str | None] = mapped_column(String(260))
    sha256: Mapped[str | None] = mapped_column(String(64))
    sheet: Mapped[str | None] = mapped_column(String(80))
    header_row: Mapped[int | None] = mapped_column(Integer)
    mapping: Mapped[dict | None] = mapped_column(JSON)  # role -> {column, confidence, method}
    row_count: Mapped[int | None] = mapped_column(Integer)
    rows_new: Mapped[int | None] = mapped_column(Integer)
    rows_merged: Mapped[int | None] = mapped_column(Integer)
    rows_skipped: Mapped[int | None] = mapped_column(Integer)
    rows_error: Mapped[int | None] = mapped_column(Integer)
    rows_done: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    richness_counts: Mapped[dict | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str | None] = mapped_column(String(12))
    error_rows: Mapped[list | None] = mapped_column(JSON)  # first 50 {row, reason}
    label: Mapped[str | None] = mapped_column(String(120))


class ColumnMappingMemo(Base):
    """Remembered column mappings keyed by header signature (04_M9 s4.3)."""

    __tablename__ = "column_mapping_memo"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    signature: Mapped[str] = mapped_column(String(64), unique=True)  # sha256 of normalized headers
    mapping: Mapped[dict | None] = mapped_column(JSON)
    times_used: Mapped[int | None] = mapped_column(Integer, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime)


class WorkerHeartbeat(Base):
    """Liveness of `buyerintel work` (04_M9 s10.4); written every 10 s.

    Primary key is worker_id (s10.4 names the columns exactly); Windows-safe
    process checks rely on last_beat_at, not the PID.
    """

    __tablename__ = "worker_heartbeat"
    worker_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    pid: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_beat_at: Mapped[datetime | None] = mapped_column(DateTime)
    current_job: Mapped[str | None] = mapped_column(String(80))


class UiView(Base):
    """Saved Companies-page views (04_M9 s10.5, Companies)."""

    __tablename__ = "ui_view"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str | None] = mapped_column(String(120))
    filters: Mapped[dict | None] = mapped_column(JSON)


# ================================================================ M10
# The access layer's tables (05_M10 sections 6 and 10.8, task M10.1.1).
# High volume or sensitive: all six are in db/audit.py AUDIT_EXCLUDE.
# Credentials NEVER enter the database: proxy URLs with credentials live in
# config/proxies.txt / config/access.yaml and are held in memory keyed by
# url_hash; the table keeps only the masked display (rule A2/A3).


class CaptchaSolve(Base):
    """One row per solver call, successful or not (05_M10 s6 ledger)."""

    __tablename__ = "captcha_solve"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime | None] = mapped_column(DateTime, index=True, default=utcnow)
    provider: Mapped[str | None] = mapped_column(String(30))
    challenge_type: Mapped[str | None] = mapped_column(String(30))
    host: Mapped[str | None] = mapped_column(String(120))
    ok: Mapped[bool | None] = mapped_column(Boolean)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    task_id: Mapped[str | None] = mapped_column(String(80))
    error: Mapped[str | None] = mapped_column(String(300))
    reported_bad: Mapped[bool | None] = mapped_column(Boolean, default=False)
    __table_args__ = (Index("ix_captcha_solve_provider_ts", "provider", "ts"),)


class Proxy(Base):
    """A proxy exit (05_M10 s6). url_hash is the sha256 of the normalized
    proxy URL; credentials stay in the config file / memory."""

    __tablename__ = "proxy"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    url_hash: Mapped[str] = mapped_column(String(64), unique=True)
    display: Mapped[str | None] = mapped_column(String(120))  # scheme, host, port only
    scheme: Mapped[str | None] = mapped_column(String(10))
    # kind: datacenter|residential|mobile|gateway|public|unknown
    kind: Mapped[str | None] = mapped_column(String(12))
    country: Mapped[str | None] = mapped_column(String(60))
    tags: Mapped[dict | None] = mapped_column(JSON)
    # source: file|gateway|public
    source: Mapped[str | None] = mapped_column(String(10))
    # status: active|quarantined|dead
    status: Mapped[str | None] = mapped_column(String(12), default="active")
    success_ema: Mapped[float | None] = mapped_column(Float, default=0.5)
    latency_ms_ema: Mapped[int | None] = mapped_column(Integer)
    fail_streak: Mapped[int | None] = mapped_column(Integer, default=0)
    uses: Mapped[int | None] = mapped_column(Integer, default=0)
    last_used: Mapped[datetime | None] = mapped_column(DateTime)
    last_ok: Mapped[datetime | None] = mapped_column(DateTime)
    last_checked: Mapped[datetime | None] = mapped_column(DateTime)
    added_at: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
    quarantine_reason: Mapped[str | None] = mapped_column(String(80))


class ProxyHostState(Base):
    """Per-(proxy, host) cooling and counters (05_M10 s6, s7.4)."""

    __tablename__ = "proxy_host_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proxy_id: Mapped[int] = mapped_column(ForeignKey("proxy.id"))
    host: Mapped[str | None] = mapped_column(String(120))
    cooling_until: Mapped[datetime | None] = mapped_column(DateTime)
    fails: Mapped[int | None] = mapped_column(Integer, default=0)
    oks: Mapped[int | None] = mapped_column(Integer, default=0)
    __table_args__ = (UniqueConstraint("proxy_id", "host"),)


class FingerprintProfile(Base):
    """A browser fingerprint profile (05_M10 s6, s8.1); the full profile is
    the spec JSON. Retired profiles keep their rows for statistics."""

    __tablename__ = "fingerprint_profile"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    spec: Mapped[dict | None] = mapped_column(JSON)
    country: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime)
    uses: Mapped[int | None] = mapped_column(Integer, default=0)
    blocks: Mapped[int | None] = mapped_column(Integer, default=0)
    retired: Mapped[bool | None] = mapped_column(Boolean, default=False)
    user_data_dir: Mapped[str | None] = mapped_column(String(260))


class SessionState(Base):
    """Cookies + user agent per (host, profile, proxy) (05_M10 s6, s8.4).
    Only PUBLIC-site session cookies (consent, clearance) - never account
    cookies (rule A2); reused only with the user agent and proxy that
    earned them."""

    __tablename__ = "session_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host: Mapped[str | None] = mapped_column(String(120))
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("fingerprint_profile.id"))
    proxy_id: Mapped[int | None] = mapped_column(ForeignKey("proxy.id"))
    cookies: Mapped[dict | None] = mapped_column(JSON)
    user_agent: Mapped[str | None] = mapped_column(String(400))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    __table_args__ = (UniqueConstraint("host", "profile_id", "proxy_id"),)


class AccessAttempt(Base):
    """One row per fetch attempt (05_M10 s10.8): rung, proxy, profile,
    outcome, timings, challenge, solver. Notes pass through redact. A
    daily job prunes rows older than 30 days."""

    __tablename__ = "access_attempt"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime | None] = mapped_column(DateTime, index=True, default=utcnow)
    host: Mapped[str | None] = mapped_column(String(120))
    host_class: Mapped[str | None] = mapped_column(String(30))
    rung: Mapped[int | None] = mapped_column(Integer)
    proxy_id: Mapped[int | None] = mapped_column(Integer)   # id, never the URL
    profile_id: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[str | None] = mapped_column(String(24))
    http_status: Mapped[int | None] = mapped_column(Integer)
    ms: Mapped[int | None] = mapped_column(Integer)
    bytes: Mapped[int | None] = mapped_column(Integer)
    challenge: Mapped[str | None] = mapped_column(String(30))
    solver: Mapped[str | None] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(String(200))
    __table_args__ = (Index("ix_access_attempt_host_ts", "host", "ts"),)
