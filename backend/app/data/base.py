"""Data-source interface. The engine and services depend only on this, never on SQL."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

MR_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-/]{2,29}$")


class DataSourceError(Exception):
    code = "DATA_SOURCE_ERROR"

    def __init__(self, message: str, action: str = "", detail: Optional[dict] = None):
        super().__init__(message)
        self.message, self.action, self.detail = message, action, detail or {}


class AccessDenied(DataSourceError):
    code = "ACCESS_DENIED"


class SchemaMismatch(DataSourceError):
    code = "SCHEMA_MISMATCH"


class Unavailable(DataSourceError):
    code = "DATA_SOURCE_UNAVAILABLE"


class InvalidInput(DataSourceError):
    code = "INVALID_INPUT"


def clean_id(value: str) -> str:
    """Normalise MR / visit / bill identifiers exactly like the documented SQL (upper, no spaces/hyphens
    for visit matching is done in SQL). Rejects anything that is not a plain identifier."""
    v = (value or "").strip().upper()
    if not MR_RE.match(v):
        raise InvalidInput("Enter a valid MR number, IP visit number or bill number.",
                           "Use letters, digits and '-' only, e.g. WHB0010239 or WHB-IP275126.")
    return v


@dataclass
class OpVisit:
    visit_id: str
    centre: Optional[str]
    date: Optional[date]
    bills: int
    net_billed: object
    direct: object
    acquisition: object
    contribution: object
    collected: object
    due: object


@dataclass
class PatientBundle:
    mr_no: str
    ip_visits: list  # VisitInputs
    op_visits: list  # OpVisit
    merged_into: list = field(default_factory=list)  # this MR's cash visits merged into another MR's credit visit
    unattributed_leads: list = field(default_factory=list)
    source_table: str = "core.final_table_bill_level"
    notes: list = field(default_factory=list)


class DataSource(ABC):
    name: str = "base"
    is_demo: bool = False

    @abstractmethod
    def status(self) -> dict:
        """{'access': {...}, 'freshness': {...}, 'checked_at': ...} – never raises for access problems."""

    @abstractmethod
    def schema_report(self) -> dict: ...

    @abstractmethod
    def resolve(self, query: str) -> list[dict]:
        """Search by MR, IP visit or bill number -> [{'mr_no', 'visit_id', 'visit_type', 'centre', ...}]."""

    @abstractmethod
    def patient(self, mr_no: str, as_of: date, conversion_decisions: dict) -> PatientBundle: ...

    @abstractmethod
    def batch(self, kind: str, date_from: Optional[date], date_to: Optional[date], as_of: date,
              conversion_decisions: dict) -> tuple[list, list]:
        """kind: 'discharged' | 'onbed'. Returns (VisitInputs list, stale-admission list).
        Batch work requires the core table – never the de-identified fallback."""

    @abstractmethod
    def conversion_candidates(self, date_from: date, date_to: date) -> list[dict]: ...
