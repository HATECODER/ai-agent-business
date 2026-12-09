"""Strict inventory CSV ingestion: preview, then an owner-approved apply.

The raw file is checked and validated in memory, then discarded. Only bounded,
tenant-scoped preview metadata, the validated rows and controlled error messages
are persisted. Nothing changes until an ``apply_inventory_import`` proposal is
approved; then ``apply_import`` writes the rows once (see actions.py).
"""

import csv
import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import PurePath
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import TenantAuthority
from backend.app.database import tenant_transaction

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000
MAX_ERRORS = 200
PREVIEW_TTL_HOURS = 24
MAX_PREVIEWS_PER_DAY = 30
IMPORT_REFERENCE = "import:{preview_id}"
ALLOWED_CONTENT_TYPES = frozenset({"text/csv", "application/csv"})
REQUIRED_HEADERS = (
    "product_name",
    "variant_name",
    "sku",
    "location_code",
    "location_name",
    "quantity",
    "low_stock_threshold",
)
OPTIONAL_HEADERS = ("variant_options", "base_price_bdt", "expected_record_version")
ALLOWED_HEADERS = frozenset((*REQUIRED_HEADERS, *OPTIONAL_HEADERS))


class ImportRejected(ValueError):
    """A controlled validation rejection safe to show to the caller."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ImportPreviewUnavailable(RuntimeError):
    """Preview infrastructure failed without exposing implementation details."""


class MalwareScanner(Protocol):
    def __call__(self, content: bytes) -> None:
        """Raise ImportRejected or ImportPreviewUnavailable unless content is clean."""


class ImportErrorItem(BaseModel):
    row_number: int = Field(ge=1)
    column: str = Field(max_length=64)
    code: str = Field(max_length=64)
    message: str = Field(max_length=240)


class ImportPreviewCounts(BaseModel):
    total: int = Field(ge=0)
    valid: int = Field(ge=0)
    errors: int = Field(ge=0)
    new: int = Field(ge=0)
    changes: int = Field(ge=0)
    conflicts: int = Field(ge=0)
    unchanged: int = Field(ge=0)


class InventoryImportPreview(BaseModel):
    preview_id: UUID
    status: str
    filename: str
    expires_at: datetime
    counts: ImportPreviewCounts
    errors: list[ImportErrorItem]
    error_report_available: bool
    errors_truncated: bool = False
    apply_enabled: bool = False
    # Rows whose price differs from the catalogue. Import never changes prices.
    price_differences: int = 0


@dataclass(frozen=True)
class NormalizedRow:
    row_number: int
    product_name: str
    variant_name: str
    sku: str
    location_code: str
    location_name: str
    quantity: int
    low_stock_threshold: int
    variant_options: dict[str, str]
    base_price_minor: int | None
    expected_record_version: int | None


@dataclass(frozen=True)
class ParsedInventoryCsv:
    total_rows: int
    rows: list[NormalizedRow]
    errors: list[ImportErrorItem]


InventoryImportPreviewer = Callable[
    [TenantAuthority, str, str, bytes], InventoryImportPreview
]
ImportErrorReporter = Callable[[TenantAuthority, UUID], bytes]


def _safe_filename(filename: str) -> str:
    name = PurePath(filename.replace("\\", "/")).name.strip()
    if (
        not name
        or name.lower() == ".csv"
        or len(name) > 200
        or not name.lower().endswith(".csv")
        or name[0] in "=+-@"
        or any(character in name for character in "\x00\r\n\t")
    ):
        raise ImportRejected(
            "invalid_file", "Upload a .csv file with a valid filename."
        )
    return name


def _clean_text(value: str | None, column: str, maximum: int) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError(f"{column} is required.")
    if len(cleaned) > maximum:
        raise ValueError(f"{column} is too long.")
    if cleaned[0] in "=+-@" or cleaned[0] in "\t\r":
        raise ValueError(f"{column} cannot contain a spreadsheet formula.")
    if "<" in cleaned or ">" in cleaned:
        raise ValueError(f"{column} cannot contain < or >.")
    return cleaned


def _whole_number(value: str | None, column: str, *, minimum: int = 0) -> int:
    raw = (value or "").strip()
    try:
        parsed = int(raw)
    except ValueError as error:
        raise ValueError(f"{column} must be a whole number.") from error
    if str(parsed) != raw:
        raise ValueError(f"{column} must be a whole number.")
    if parsed < minimum or parsed > 9_000_000_000_000:
        raise ValueError(f"{column} is outside the allowed range.")
    return parsed


def _optional_version(value: str | None) -> int | None:
    if not (value or "").strip():
        return None
    return _whole_number(value, "expected_record_version", minimum=1)


def _price_minor(value: str | None) -> int | None:
    raw = (value or "").strip()
    if not raw:
        return None
    if re.fullmatch(r"\d+(?:\.\d{1,2})?", raw) is None:
        raise ValueError("base_price_bdt must be a valid BDT amount.")
    try:
        amount = Decimal(raw)
    except InvalidOperation as error:
        raise ValueError("base_price_bdt must be a valid BDT amount.") from error
    if not amount.is_finite() or amount < 0 or amount.as_tuple().exponent < -2:
        raise ValueError("base_price_bdt must be non-negative with at most 2 decimals.")
    minor = int(amount * 100)
    if minor > 9_000_000_000_000:
        raise ValueError("base_price_bdt is outside the allowed range.")
    return minor


def _options(value: str | None) -> dict[str, str]:
    raw = (value or "").strip()
    if not raw:
        return {}
    if len(raw) > 2_000:
        raise ValueError("variant_options is too long.")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError("variant_options must be a JSON object.") from error
    if not isinstance(parsed, dict) or len(parsed) > 20:
        raise ValueError(
            "variant_options must be a JSON object with at most 20 entries."
        )
    result: dict[str, str] = {}
    for key, item in parsed.items():
        if not isinstance(key, str) or not isinstance(item, str):
            raise TypeError("variant_options keys and values must be text.")
        result[_clean_text(key, "variant_options key", 100)] = _clean_text(
            item, "variant_options value", 100
        )
    return result


def validate_inventory_csv(
    filename: str,
    content_type: str,
    content: bytes,
) -> tuple[str, ParsedInventoryCsv]:
    safe_name = _safe_filename(filename)
    normalized_type = content_type.split(";", 1)[0].strip().lower()
    if normalized_type not in ALLOWED_CONTENT_TYPES:
        raise ImportRejected(
            "invalid_content_type", "The file must use the CSV content type."
        )
    if not content or len(content) > MAX_FILE_BYTES:
        raise ImportRejected(
            "invalid_file_size", "CSV files must be between 1 byte and 5 MB."
        )
    if b"\x00" in content:
        raise ImportRejected("invalid_encoding", "The CSV must be plain UTF-8 text.")
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ImportRejected(
            "invalid_encoding", "The CSV must be valid UTF-8 text."
        ) from error

    try:
        reader = csv.DictReader(io.StringIO(decoded, newline=""), strict=True)
        headers = reader.fieldnames
        if headers is None:
            raise ImportRejected("missing_header", "The CSV header is required.")
        if len(headers) != len(set(headers)):
            raise ImportRejected("duplicate_header", "CSV header names must be unique.")
        missing = sorted(set(REQUIRED_HEADERS) - set(headers))
        unknown = sorted(set(headers) - ALLOWED_HEADERS)
        if missing or unknown:
            raise ImportRejected(
                "invalid_header",
                "CSV headers do not match the inventory import template.",
            )

        rows: list[NormalizedRow] = []
        errors: list[ImportErrorItem] = []
        seen: set[tuple[str, str]] = set()
        total = 0
        for row_number, raw in enumerate(reader, start=2):
            if raw.get(None):
                raise ImportRejected(
                    "invalid_columns", "A CSV row has too many columns."
                )
            if not any((value or "").strip() for value in raw.values()):
                continue
            total += 1
            if total > MAX_ROWS:
                raise ImportRejected(
                    "row_limit", "CSV files may contain at most 10,000 data rows."
                )
            try:
                row = NormalizedRow(
                    row_number=row_number,
                    product_name=_clean_text(
                        raw.get("product_name"), "product_name", 200
                    ),
                    variant_name=_clean_text(
                        raw.get("variant_name"), "variant_name", 200
                    ),
                    sku=_clean_text(raw.get("sku"), "sku", 120),
                    location_code=_clean_text(
                        raw.get("location_code"), "location_code", 64
                    ),
                    location_name=_clean_text(
                        raw.get("location_name"), "location_name", 160
                    ),
                    quantity=_whole_number(raw.get("quantity"), "quantity"),
                    low_stock_threshold=_whole_number(
                        raw.get("low_stock_threshold"), "low_stock_threshold"
                    ),
                    variant_options=_options(raw.get("variant_options")),
                    base_price_minor=_price_minor(raw.get("base_price_bdt")),
                    expected_record_version=_optional_version(
                        raw.get("expected_record_version")
                    ),
                )
                key = (row.sku, row.location_code)
                if key in seen:
                    raise ValueError(
                        "sku and location_code must be unique within the file."
                    )
                seen.add(key)
                rows.append(row)
            except (TypeError, ValueError) as error:
                if len(errors) < MAX_ERRORS:
                    errors.append(
                        ImportErrorItem(
                            row_number=row_number,
                            column="row",
                            code="invalid_row",
                            message=str(error),
                        )
                    )
    except csv.Error as error:
        raise ImportRejected("invalid_csv", "The CSV structure is invalid.") from error
    if total == 0:
        raise ImportRejected("empty_csv", "The CSV must contain at least one data row.")
    return safe_name, ParsedInventoryCsv(total, rows, errors)


def _price_differs(row: NormalizedRow, current: dict | None) -> bool:
    return (current is not None and row.base_price_minor is not None
            and row.base_price_minor != current["base_price_minor"])


def _classify(row: NormalizedRow, current: dict | None) -> str:
    if current is None:
        return "new"
    if (
        row.expected_record_version is not None
        and row.expected_record_version != current["record_version"]
    ):
        return "conflict"
    comparable = (
        row.product_name,
        row.variant_name,
        row.location_name,
        row.quantity,
        row.low_stock_threshold,
        row.variant_options,
        # A blank price means "keep the catalogue price", not a change.
        current["base_price_minor"] if row.base_price_minor is None else row.base_price_minor,
    )
    existing = (
        current["product_name"],
        current["variant_name"],
        current["location_name"],
        current["quantity"],
        current["low_stock_threshold"],
        current["variant_options"],
        current["base_price_minor"],
    )
    return "unchanged" if comparable == existing else "change"


def database_import_previewer(
    engine: Engine, scanner: MalwareScanner
) -> InventoryImportPreviewer:
    def preview(
        authority: TenantAuthority,
        filename: str,
        content_type: str,
        content: bytes,
    ) -> InventoryImportPreview:
        scanner(content)
        safe_name, parsed = validate_inventory_csv(filename, content_type, content)
        tenant = UUID(authority.tenant_id)
        preview_id = uuid4()
        expires_at = datetime.now(timezone.utc) + timedelta(hours=PREVIEW_TTL_HOURS)
        requested = json.dumps(
            [
                {"sku": row.sku, "location_code": row.location_code}
                for row in parsed.rows
            ]
        )
        try:
            with tenant_transaction(engine, authority) as connection:
                recent = connection.execute(
                    text("""
                        SELECT COUNT(*) FROM inventory_import_previews
                        WHERE tenant_id = :tenant_id
                          AND created_at > CURRENT_TIMESTAMP - INTERVAL '1 day'
                    """),
                    {"tenant_id": tenant},
                ).scalar_one()
                if recent >= MAX_PREVIEWS_PER_DAY:
                    raise ImportRejected(
                        "daily_limit",
                        f"This workspace has made {MAX_PREVIEWS_PER_DAY} previews in the last 24 hours. "
                        "Try again tomorrow.",
                    )
                existing_rows = (
                    connection.execute(
                        text("""
                        WITH requested AS (
                            SELECT * FROM jsonb_to_recordset(CAST(:requested AS jsonb))
                            AS item(sku text, location_code text)
                        )
                        SELECT variant.sku, location.code AS location_code,
                               product.name AS product_name, variant.name AS variant_name,
                               location.name AS location_name, balance.quantity,
                               balance.low_stock_threshold, variant.options AS variant_options,
                               variant.base_price_minor, balance.record_version
                        FROM requested
                        JOIN product_variants AS variant ON variant.sku = requested.sku
                        JOIN products AS product
                          ON product.tenant_id = variant.tenant_id
                         AND product.id = variant.product_id
                        JOIN inventory_balances AS balance
                          ON balance.tenant_id = variant.tenant_id
                         AND balance.variant_id = variant.id
                        JOIN locations AS location
                          ON location.tenant_id = balance.tenant_id
                         AND location.id = balance.location_id
                         AND location.code = requested.location_code
                        WHERE variant.tenant_id = :tenant_id
                    """),
                        {
                            "requested": requested,
                            "tenant_id": UUID(authority.tenant_id),
                        },
                    )
                    .mappings()
                    .all()
                )
                current = {
                    (item["sku"], item["location_code"]): dict(item)
                    for item in existing_rows
                }
                categories = {"new": 0, "change": 0, "conflict": 0, "unchanged": 0}
                stored_rows = []
                price_differences = 0
                for row in parsed.rows:
                    seen = current.get((row.sku, row.location_code))
                    classification = _classify(row, seen)
                    categories[classification] += 1
                    price_differences += _price_differs(row, seen)
                    stored_rows.append({
                        "id": uuid4(), "tenant_id": tenant, "preview_id": preview_id,
                        "row_number": row.row_number, "classification": classification,
                        "product_name": row.product_name, "variant_name": row.variant_name,
                        "sku": row.sku, "location_code": row.location_code,
                        "location_name": row.location_name, "quantity": row.quantity,
                        "low_stock_threshold": row.low_stock_threshold,
                        "variant_options": json.dumps(row.variant_options, ensure_ascii=False),
                        "base_price_minor": row.base_price_minor,
                        "price_differs": _price_differs(row, seen),
                        "seen_record_version": seen["record_version"] if seen else None,
                    })
                error_rows = parsed.total_rows - len(parsed.rows)
                status = (
                    "needs_correction"
                    if error_rows
                    else "requires_review"
                    if categories["conflict"]
                    else "ready"
                )
                connection.execute(
                    text("""
                        INSERT INTO inventory_import_previews
                            (id, tenant_id, membership_id, original_filename,
                             content_sha256, byte_size, status, total_rows, valid_rows,
                             error_rows, new_rows, change_rows, conflict_rows,
                             unchanged_rows, expires_at)
                        VALUES
                            (:id, :tenant_id, :membership_id, :filename, :digest,
                             :byte_size, :status, :total, :valid, :errors, :new,
                             :changes, :conflicts, :unchanged, :expires_at)
                    """),
                    {
                        "id": preview_id,
                        "tenant_id": UUID(authority.tenant_id),
                        "membership_id": UUID(authority.membership_id),
                        "filename": safe_name,
                        "digest": sha256(content).hexdigest(),
                        "byte_size": len(content),
                        "status": status,
                        "total": parsed.total_rows,
                        "valid": len(parsed.rows),
                        "errors": error_rows,
                        "new": categories["new"],
                        "changes": categories["change"],
                        "conflicts": categories["conflict"],
                        "unchanged": categories["unchanged"],
                        "expires_at": expires_at,
                    },
                )
                if stored_rows:
                    connection.execute(
                        text("""
                            INSERT INTO inventory_import_rows
                                (id, tenant_id, preview_id, row_number, classification,
                                 product_name, variant_name, sku, location_code, location_name,
                                 quantity, low_stock_threshold, variant_options,
                                 base_price_minor, price_differs, seen_record_version)
                            VALUES
                                (:id, :tenant_id, :preview_id, :row_number, :classification,
                                 :product_name, :variant_name, :sku, :location_code,
                                 :location_name, :quantity, :low_stock_threshold,
                                 CAST(:variant_options AS jsonb), :base_price_minor,
                                 :price_differs, :seen_record_version)
                        """),
                        stored_rows,
                    )
                if parsed.errors:
                    connection.execute(
                        text("""
                            INSERT INTO inventory_import_errors
                                (id, tenant_id, preview_id, row_number, column_name,
                                 error_code, message)
                            VALUES
                                (:id, :tenant_id, :preview_id, :row_number,
                                 :column_name, :error_code, :message)
                        """),
                        [
                            {
                                "id": uuid4(),
                                "tenant_id": UUID(authority.tenant_id),
                                "preview_id": preview_id,
                                "row_number": item.row_number,
                                "column_name": item.column,
                                "error_code": item.code,
                                "message": item.message,
                            }
                            for item in parsed.errors
                        ],
                    )
        except ImportRejected:
            raise
        except SQLAlchemyError as error:
            raise ImportPreviewUnavailable("Import preview failed.") from error

        counts = ImportPreviewCounts(
            total=parsed.total_rows,
            valid=len(parsed.rows),
            errors=parsed.total_rows - len(parsed.rows),
            new=categories["new"],
            changes=categories["change"],
            conflicts=categories["conflict"],
            unchanged=categories["unchanged"],
        )
        return InventoryImportPreview(
            preview_id=preview_id,
            status=status,
            filename=safe_name,
            expires_at=expires_at,
            counts=counts,
            errors=parsed.errors,
            error_report_available=bool(parsed.errors),
            errors_truncated=(parsed.total_rows - len(parsed.rows))
            > len(parsed.errors),
            apply_enabled=status == "ready" and categories["new"] + categories["change"] > 0,
            price_differences=price_differences,
        )

    return preview


def database_error_reporter(engine: Engine) -> ImportErrorReporter:
    def report(authority: TenantAuthority, preview_id: UUID) -> bytes:
        try:
            with tenant_transaction(engine, authority) as connection:
                exists = connection.execute(
                    text("""
                        SELECT 1 FROM inventory_import_previews
                        WHERE tenant_id = :tenant_id AND id = :preview_id
                          AND expires_at > CURRENT_TIMESTAMP
                    """),
                    {"tenant_id": UUID(authority.tenant_id), "preview_id": preview_id},
                ).first()
                if exists is None:
                    raise ImportRejected(
                        "preview_not_found", "Import preview not found or expired."
                    )
                rows = connection.execute(
                    text("""
                        SELECT row_number, column_name, error_code, message
                        FROM inventory_import_errors
                        WHERE tenant_id = :tenant_id AND preview_id = :preview_id
                        ORDER BY row_number, id
                    """),
                    {"tenant_id": UUID(authority.tenant_id), "preview_id": preview_id},
                ).all()
        except ImportRejected:
            raise
        except SQLAlchemyError as error:
            raise ImportPreviewUnavailable("Import error report failed.") from error
        output = io.StringIO(newline="")
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(("row_number", "column", "error_code", "message"))
        for row in rows:
            writer.writerow(row)
        return output.getvalue().encode("utf-8")

    return report


def purge_expired_import_metadata(engine: Engine) -> int:
    """Delete expired preview metadata with a separately privileged engine.

    The foreign key cascade removes associated error rows. The normal runtime
    database role intentionally has no DELETE grant, so this function belongs in
    an operator-controlled maintenance job.
    """
    try:
        with engine.begin() as connection:
            result = connection.execute(
                text("""
                    DELETE FROM inventory_import_previews
                    WHERE expires_at <= CURRENT_TIMESTAMP
                """)
            )
            return max(result.rowcount or 0, 0)
    except SQLAlchemyError as error:
        raise ImportPreviewUnavailable("Import metadata cleanup failed.") from error


class ImportApplyRejected(ValueError):
    """The approved apply cannot run; nothing was changed. Safe to show."""


ImportApplyPlanner = Callable[[TenantAuthority, UUID], dict]

_PREVIEW_STATE = """
    SELECT p.original_filename, p.content_sha256, p.status, p.valid_rows,
           p.new_rows, p.change_rows, p.unchanged_rows,
           p.expires_at > CURRENT_TIMESTAMP AS live,
           (SELECT COUNT(*) FROM inventory_import_rows r
             WHERE r.tenant_id = p.tenant_id AND r.preview_id = p.id) AS kept_rows,
           (SELECT COUNT(*) FROM inventory_import_rows r
             WHERE r.tenant_id = p.tenant_id AND r.preview_id = p.id AND r.price_differs) AS price_rows,
           EXISTS (SELECT 1 FROM inventory_import_applications a
             WHERE a.tenant_id = p.tenant_id AND a.preview_id = p.id) AS applied
    FROM inventory_import_previews p
    WHERE p.tenant_id = :tenant_id AND p.id = :preview_id
"""


def _applicable_preview(connection, tenant: UUID, preview_id: UUID) -> dict:
    """The preview's state, or ImportRejected with the reason it cannot be applied."""
    state = connection.execute(text(_PREVIEW_STATE), {"tenant_id": tenant, "preview_id": preview_id}
                               ).mappings().one_or_none()
    if state is None:
        raise ImportRejected("preview_not_found", "Import preview not found.")
    if state["applied"]:
        raise ImportRejected("already_applied", "This preview was already applied.")
    if not state["live"]:
        raise ImportRejected("preview_expired", "This preview has expired. Upload the file again.")
    if state["status"] != "ready":
        raise ImportRejected("preview_not_ready",
                     "Only a preview with no errors or conflicts can be applied. Fix the file and upload it again.")
    if state["kept_rows"] != state["valid_rows"]:
        raise ImportRejected("preview_outdated", "This preview was made before apply existed. Upload the file again.")
    if state["new_rows"] + state["change_rows"] == 0:
        raise ImportRejected("nothing_to_apply", "Every row matches current stock. There is nothing to apply.")
    return dict(state)


def database_import_apply_planner(engine: Engine) -> ImportApplyPlanner:
    """Build the apply_inventory_import payload for a preview that may be applied."""
    def plan(authority: TenantAuthority, preview_id: UUID) -> dict:
        try:
            with tenant_transaction(engine, authority) as connection:
                state = _applicable_preview(connection, UUID(authority.tenant_id), preview_id)
        except ImportRejected:
            raise
        except SQLAlchemyError as error:
            raise ImportPreviewUnavailable("Import preview unavailable.") from error
        return {"preview_id": str(preview_id), "filename": state["original_filename"],
                "content_sha256": state["content_sha256"], "new_rows": state["new_rows"],
                "change_rows": state["change_rows"], "unchanged_rows": state["unchanged_rows"],
                "price_differences": state["price_rows"]}
    return plan


def _rows_text(numbers: list[int]) -> str:
    shown = ", ".join(str(n) for n in numbers[:10])
    return f"Row{'s' if len(numbers) > 1 else ''} {shown}{' and more' if len(numbers) > 10 else ''}"


def apply_import(connection, authority: TenantAuthority, proposal_id: UUID, payload: dict) -> dict:
    """Write an approved preview's rows in the caller's transaction, all or nothing.

    Existing balances get the file's quantity and low-stock threshold; unknown SKUs
    become new products, variants and balances. Names and prices of existing items
    are never changed. Every quantity change appends an inventory movement.
    """
    tenant, preview_id = UUID(authority.tenant_id), UUID(payload["preview_id"])
    try:
        state = _applicable_preview(connection, tenant, preview_id)
    except ImportRejected as error:
        raise ImportApplyRejected(f"{error.message} Nothing was changed.") from error
    if state["content_sha256"] != payload["content_sha256"]:
        raise ImportApplyRejected("The preview does not match this request. Nothing was changed.")
    rows = connection.execute(text("""
        SELECT row_number, classification, product_name, variant_name, sku, location_code,
               quantity, low_stock_threshold, variant_options, base_price_minor, price_differs,
               seen_record_version
        FROM inventory_import_rows
        WHERE tenant_id = :t AND preview_id = :p AND classification IN ('new', 'change')
        ORDER BY row_number
    """), {"t": tenant, "p": preview_id}).mappings().all()
    skus = sorted({row["sku"] for row in rows})
    codes = sorted({row["location_code"] for row in rows})
    locations = dict(connection.execute(text(
        "SELECT code, id FROM locations WHERE tenant_id = :t AND code = ANY(:codes)"),
        {"t": tenant, "codes": codes}).all())
    unknown = [row["row_number"] for row in rows if row["location_code"] not in locations]
    if unknown:
        raise ImportApplyRejected(f"{_rows_text(unknown)}: the location code does not exist in this shop. "
                                  "Use an existing location code. Nothing was changed.")
    balances = {
        (item["sku"], item["code"]): item
        for item in connection.execute(text("""
            SELECT v.sku, l.code, b.id, b.variant_id, b.location_id, b.quantity,
                   b.low_stock_threshold, b.record_version
            FROM inventory_balances b
            JOIN product_variants v ON v.tenant_id = b.tenant_id AND v.id = b.variant_id
            JOIN locations l ON l.tenant_id = b.tenant_id AND l.id = b.location_id
            WHERE b.tenant_id = :t AND v.sku = ANY(:skus)
            FOR UPDATE OF b
        """), {"t": tenant, "skus": skus}).mappings().all()
    }
    stale = []
    for row in rows:
        current = balances.get((row["sku"], row["location_code"]))
        seen = row["seen_record_version"]
        if (current is None) != (seen is None) or (current is not None and current["record_version"] != seen):
            stale.append(row["row_number"])
    if stale:
        raise ImportApplyRejected(f"{_rows_text(stale)} changed since the preview. Upload the file again "
                                  "to see the current stock. Nothing was changed.")

    variants = dict(connection.execute(text(
        "SELECT sku, id FROM product_variants WHERE tenant_id = :t AND sku = ANY(:skus)"),
        {"t": tenant, "skus": skus}).all())
    reference = IMPORT_REFERENCE.format(preview_id=preview_id)
    source = {"t": tenant, "ref": reference, "version": str(proposal_id)}
    reason = f"CSV import: {state['original_filename']}"[:200]
    products: dict[str, UUID] = {}
    counts = {"products_created": 0, "variants_created": 0, "balances_created": 0,
              "balances_updated": 0, "movements": 0}

    def movement(row, balance_id, variant_id, location_id, before: int) -> None:
        delta = row["quantity"] - before
        if delta == 0:
            return
        connection.execute(text("""
            INSERT INTO inventory_movements (id, tenant_id, balance_id, variant_id, location_id,
                actor_type, membership_id, quantity_before, quantity_delta, quantity_after,
                reason, source_kind, source_reference, source_version, idempotency_key)
            VALUES (:id, :t, :b, :v, :l, 'member', :m, :before, :delta, :after,
                :reason, 'csv_snapshot', :ref, :version, :key)
        """), {**source, "id": uuid4(), "b": balance_id, "v": variant_id, "l": location_id,
               "m": UUID(authority.membership_id), "before": before, "delta": delta,
               "after": row["quantity"], "reason": reason,
               "key": f"{reference}:{row['row_number']}"})
        counts["movements"] += 1

    def product_for(name: str) -> UUID:
        if name not in products:
            found = connection.execute(text(
                "SELECT id FROM products WHERE tenant_id = :t AND name = :n ORDER BY created_at, id LIMIT 1"),
                {"t": tenant, "n": name}).scalar_one_or_none()
            if found is None:
                found = uuid4()
                connection.execute(text("""
                    INSERT INTO products (id, tenant_id, name, source_kind, source_reference,
                        source_version, observed_at)
                    VALUES (:id, :t, :n, 'csv_snapshot', :ref, :version, CURRENT_TIMESTAMP)
                """), {**source, "id": found, "n": name})
                counts["products_created"] += 1
            products[name] = found
        return products[name]

    for row in rows:
        current = balances.get((row["sku"], row["location_code"]))
        if current is not None:
            if (row["quantity"], row["low_stock_threshold"]) == (current["quantity"], current["low_stock_threshold"]):
                continue  # only a name or price differs, and import never changes those
            connection.execute(text("""
                UPDATE inventory_balances
                SET quantity = :q, low_stock_threshold = :th, record_version = record_version + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE tenant_id = :t AND id = :id
            """), {"t": tenant, "q": row["quantity"], "th": row["low_stock_threshold"], "id": current["id"]})
            counts["balances_updated"] += 1
            movement(row, current["id"], current["variant_id"], current["location_id"], current["quantity"])
            continue
        variant_id = variants.get(row["sku"])
        if variant_id is None:
            variant_id = uuid4()
            price = row["base_price_minor"]
            connection.execute(text("""
                INSERT INTO product_variants (id, tenant_id, product_id, sku, name, options,
                    base_price_minor, currency, source_kind, source_reference, source_version, observed_at)
                VALUES (:id, :t, :product, :sku, :name, CAST(:options AS jsonb), :price, :currency,
                    'csv_snapshot', :ref, :version, CURRENT_TIMESTAMP)
            """), {**source, "id": variant_id, "product": product_for(row["product_name"]),
                   "sku": row["sku"], "name": row["variant_name"],
                   "options": json.dumps(row["variant_options"] or {}, ensure_ascii=False),
                   "price": price, "currency": "BDT" if price is not None else None})
            variants[row["sku"]] = variant_id
            counts["variants_created"] += 1
        balance_id, location_id = uuid4(), locations[row["location_code"]]
        connection.execute(text("""
            INSERT INTO inventory_balances (id, tenant_id, variant_id, location_id, quantity,
                low_stock_threshold, source_kind, source_reference, source_version, observed_at)
            VALUES (:id, :t, :v, :l, :q, :th, 'csv_snapshot', :ref, :version, CURRENT_TIMESTAMP)
        """), {**source, "id": balance_id, "v": variant_id, "l": location_id,
               "q": row["quantity"], "th": row["low_stock_threshold"]})
        counts["balances_created"] += 1
        movement(row, balance_id, variant_id, location_id, 0)

    connection.execute(text("""
        INSERT INTO inventory_import_applications (id, tenant_id, preview_id, proposal_id, membership_id)
        VALUES (:id, :t, :p, :proposal, :m)
    """), {"id": uuid4(), "t": tenant, "p": preview_id, "proposal": proposal_id,
           "m": UUID(authority.membership_id)})
    return {"preview_id": str(preview_id), "filename": state["original_filename"], **counts,
            "price_differences_ignored": sum(1 for row in rows if row["price_differs"])}
