"""Parse detailed Interactive Brokers Activity Statement CSV files."""

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

PARSER_ID = "ibkr_activity_statement"
PARSER_VERSION = "1"
MAX_FILE_BYTES = 10 * 1024 * 1024


class StatementError(ValueError):
    """The file is not a supported, sufficiently detailed IBKR statement."""


@dataclass(frozen=True)
class Position:
    row_number: int
    asset_category: str
    symbol: str
    description: str
    currency_code: str
    identity_key: str
    isin: str | None
    conid: str | None
    quantity: Decimal
    market_value: Decimal


@dataclass(frozen=True)
class CashBalance:
    row_number: int
    currency_code: str
    amount: Decimal


@dataclass(frozen=True)
class AggregateValue:
    row_number: int
    currency_code: str
    amount: Decimal


@dataclass(frozen=True)
class Statement:
    file_hash: str
    account_id: str | None
    base_currency: str
    period_start: date | None
    period_end: date
    positions: tuple[Position, ...]
    cash_balances: tuple[CashBalance, ...]
    aggregate: AggregateValue | None
    warnings: tuple[str, ...]


def _decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    cleaned = value.strip().replace(",", "")
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", cleaned):
        return None
    try:
        number = Decimal(cleaned)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _date(value: str | None) -> date | None:
    if not value:
        return None
    candidate = value.strip()
    for pattern in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(candidate, pattern).date()
        except ValueError:
            continue
    return None


def _period(value: str | None) -> tuple[date | None, date | None]:
    if not value:
        return None, None
    parts = re.split(r"\s+-\s+", value.strip(), maxsplit=1)
    if len(parts) != 2:
        return None, None
    return _date(parts[0]), _date(parts[1])


def _currency(value: str | None) -> str | None:
    candidate = (value or "").strip().upper()
    return candidate if re.fullmatch(r"[A-Z]{3}", candidate) else None


def parse_statement(content: bytes) -> Statement:
    if not content or len(content) > MAX_FILE_BYTES:
        raise StatementError("Choose a non-empty IBKR CSV statement smaller than 10 MiB.")
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise StatementError("The IBKR CSV must use UTF-8 encoding.") from error

    try:
        reader = csv.reader(io.StringIO(decoded, newline=""))
        rows = list(reader)
    except csv.Error as error:
        raise StatementError("The IBKR CSV is malformed.") from error
    if not rows or [cell.strip() for cell in rows[0][:4]] != [
        "Statement",
        "Header",
        "Field Name",
        "Field Value",
    ]:
        raise StatementError(
            "Unsupported IBKR CSV. Use an Activity Statement CSV with the "
            "Statement, Header, Field Name, Field Value preamble."
        )

    section_headers: dict[str, list[str]] = {}
    metadata: dict[str, str] = {}
    position_rows: list[tuple[int, dict[str, str]]] = []
    cash_rows: list[tuple[int, dict[str, str]]] = []
    nav_rows: list[tuple[int, dict[str, str]]] = []

    for line_number, row in enumerate(rows[1:], start=2):
        if len(row) < 4:
            continue
        section, row_type = row[0].strip(), row[1].strip()
        if not section:
            continue
        values = [cell.strip() for cell in row[2:]]
        if row_type == "Header":
            section_headers[section] = values
            continue
        if row_type == "Data" and section in {"Statement", "Account Information"}:
            if len(values) >= 2 and values[0]:
                metadata[values[0]] = values[1]
            continue
        if section not in {"Open Positions", "Cash Report", "Net Asset Value"}:
            continue
        headers = section_headers.get(section, [])
        if len(headers) < 2 or len(values) != len(headers):
            continue
        record = dict(zip(headers, values, strict=True))
        if row_type == "Data" and section == "Open Positions":
            position_rows.append((line_number, record))
        elif row_type == "Data" and section == "Cash Report":
            cash_rows.append((line_number, record))
        elif row_type in {"Data", "Total"} and section == "Net Asset Value":
            nav_rows.append((line_number, record))

    account_id = metadata.get("Account") or None
    base_currency = _currency(metadata.get("Base Currency"))
    start, end = _period(metadata.get("Period"))
    if end is None:
        raise StatementError(
            "The statement period could not be read. Include the Account Information "
            "section with its Period field."
        )
    if not base_currency:
        raise StatementError(
            "The statement base currency could not be read. Include Account Information "
            "with its Base Currency field."
        )

    positions: list[Position] = []
    for line_number, record in position_rows:
        symbol = (record.get("Symbol") or "").strip()
        quantity = _decimal(record.get("Quantity"))
        market_value = _decimal(
            record.get("Market Value") or record.get("Value") or record.get("Position Value")
        )
        category = (record.get("Asset Category") or record.get("Asset Class") or "").strip()
        currency = _currency(record.get("Currency"))
        if not symbol or quantity is None or market_value is None or not currency:
            continue
        isin = (record.get("ISIN") or "").strip() or None
        conid = (record.get("Conid") or record.get("ConID") or "").strip() or None
        exchange = (record.get("Listing Exch") or record.get("Exchange") or "").strip()
        identity = (
            f"conid:{conid}"
            if conid
            else f"isin:{isin}"
            if isin
            else "symbol:"
            + ":".join((symbol.casefold(), currency, category.casefold(), exchange.casefold()))
        )
        positions.append(
            Position(
                row_number=line_number,
                asset_category=category[:80],
                symbol=symbol[:80],
                description=(record.get("Description") or symbol).strip()[:200],
                currency_code=currency,
                identity_key=identity[:300],
                isin=isin[:20] if isin else None,
                conid=conid[:40] if conid else None,
                quantity=quantity,
                market_value=market_value,
            )
        )

    cash_balances: list[CashBalance] = []
    for line_number, record in cash_rows:
        currency = _currency(record.get("Currency"))
        amount = _decimal(record.get("Ending Cash"))
        if currency and amount is not None:
            cash_balances.append(CashBalance(line_number, currency, amount))

    aggregate = None
    aggregate_columns = (
        "Current Total",
        "Ending Value",
        "Ending Net Asset Value",
        "Net Asset Value",
    )
    for line_number, record in nav_rows:
        if (record.get("Asset Class") or "").strip().casefold() != "total":
            continue
        amount = next(
            (
                _decimal(record.get(column))
                for column in aggregate_columns
                if _decimal(record.get(column)) is not None
            ),
            None,
        )
        currency = _currency(record.get("Currency")) or base_currency
        if amount is not None:
            aggregate = AggregateValue(line_number, currency, amount)

    warnings = []
    if not positions:
        warnings.append(
            "No detailed open positions were found. Include Symbol, Quantity, Currency, "
            "and Value in the Open Positions section; summary rows are not holdings."
        )
    if not cash_balances:
        warnings.append(
            "No per-currency ending cash balances were found. Include Currency and "
            "Ending Cash in the Cash Report section."
        )
    if aggregate is None:
        warnings.append(
            "No current total NAV value was found. Prior-period totals are not used as "
            "current reconciliation evidence."
        )
    if not positions and not cash_balances:
        raise StatementError(
            "This IBKR CSV has no importable holdings or per-currency ending cash. "
            "The Open Positions section contains summary rows only. "
            "Create a detailed Activity Statement with Symbol, Quantity, Currency, and "
            "Value fields in Open Positions, plus Currency and Ending Cash in Cash Report."
        )

    return Statement(
        file_hash=hashlib.sha256(content).hexdigest(),
        account_id=account_id,
        base_currency=base_currency,
        period_start=start,
        period_end=end,
        positions=tuple(positions),
        cash_balances=tuple(cash_balances),
        aggregate=aggregate,
        warnings=tuple(warnings),
    )
