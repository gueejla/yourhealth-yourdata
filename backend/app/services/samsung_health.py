import csv
import io
import math
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

START_TIME_COLUMN = "com.samsung.health.heart_rate.start_time"
TIME_OFFSET_COLUMN = "com.samsung.health.heart_rate.time_offset"
HEART_RATE_COLUMN = "com.samsung.health.heart_rate.heart_rate"
HEART_RATE_MAX_COLUMN = "com.samsung.health.heart_rate.max"
HEART_RATE_MIN_COLUMN = "com.samsung.health.heart_rate.min"
SOURCE_NAME = "Samsung Health"
DEFAULT_BATCH_SIZE = 500


class HealthDataCsvError(ValueError):
    pass


@dataclass(frozen=True)
class ParsedHealthMetric:
    metric_type: str
    measured_at: datetime
    value: float
    source: str
    value_max: float | None = None
    value_min: float | None = None


@dataclass(frozen=True)
class ParsedMetricBatch:
    metrics: list[ParsedHealthMetric]
    rows_processed: int


def _open_samsung_health_csv(raw_csv: bytes):
    try:
        text = raw_csv.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HealthDataCsvError("CSV must be UTF-8 encoded") from exc

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        type_row = next(reader)
        headers = [header.strip() for header in next(reader)]
    except StopIteration as exc:
        raise HealthDataCsvError(
            "CSV must contain a metric type row and a header row",
        ) from exc
    except csv.Error as exc:
        raise HealthDataCsvError("CSV format is invalid") from exc

    if not type_row or not type_row[0].strip():
        raise HealthDataCsvError("CSV metric type is missing")

    metric_type = type_row[0].strip().rsplit(".", 1)[-1]
    if metric_type != "heart_rate":
        raise HealthDataCsvError(f"Unsupported metric type: {metric_type}")

    try:
        indices = (
            headers.index(START_TIME_COLUMN),
            headers.index(TIME_OFFSET_COLUMN),
            headers.index(HEART_RATE_COLUMN),
            _optional_column_index(headers, HEART_RATE_MAX_COLUMN),
            _optional_column_index(headers, HEART_RATE_MIN_COLUMN),
        )
    except ValueError as exc:
        raise HealthDataCsvError("CSV is missing required heart-rate columns") from exc

    return reader, metric_type, indices


def validate_samsung_health_csv(raw_csv: bytes) -> None:
    try:
        _open_samsung_health_csv(raw_csv)
    except csv.Error as exc:
        raise HealthDataCsvError("CSV format is invalid") from exc


def count_samsung_health_csv_rows(raw_csv: bytes) -> int:
    reader, _, _ = _open_samsung_health_csv(raw_csv)
    try:
        return sum(1 for _ in reader)
    except csv.Error as exc:
        raise HealthDataCsvError("CSV format is invalid") from exc


def iter_samsung_health_csv_batches(
    raw_csv: bytes,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> Iterator[ParsedMetricBatch]:
    if batch_size < 1:
        raise ValueError("batch_size must be greater than zero")

    reader, metric_type, indices = _open_samsung_health_csv(raw_csv)
    start_time_index, time_offset_index, heart_rate_index, max_index, min_index = indices
    metrics: list[ParsedHealthMetric] = []
    rows_in_batch = 0

    try:
        for row in reader:
            rows_in_batch += 1
            metric = _parse_metric(
                row,
                metric_type,
                start_time_index,
                time_offset_index,
                heart_rate_index,
                max_index,
                min_index,
            )
            if metric is not None:
                metrics.append(metric)

            if rows_in_batch == batch_size:
                yield ParsedMetricBatch(metrics=metrics, rows_processed=rows_in_batch)
                metrics = []
                rows_in_batch = 0
    except csv.Error as exc:
        raise HealthDataCsvError("CSV format is invalid") from exc

    if rows_in_batch:
        yield ParsedMetricBatch(metrics=metrics, rows_processed=rows_in_batch)


def parse_samsung_health_csv(raw_csv: bytes) -> list[ParsedHealthMetric]:
    return [
        metric
        for batch in iter_samsung_health_csv_batches(raw_csv)
        for metric in batch.metrics
    ]


def _parse_metric(
    row: list[str],
    metric_type: str,
    start_time_index: int,
    time_offset_index: int,
    heart_rate_index: int,
    max_index: int | None,
    min_index: int | None,
) -> ParsedHealthMetric | None:
    try:
        start_time = row[start_time_index].strip()
        time_offset = row[time_offset_index].strip()
        value = float(row[heart_rate_index].strip())
        if not time_offset.startswith("UTC") or len(time_offset) == 3:
            return None
        measured_at = datetime.fromisoformat(
            f"{start_time}{time_offset[3:]}",
        ).astimezone(UTC)
        if not math.isfinite(value):
            return None
    except (IndexError, ValueError):
        return None

    return ParsedHealthMetric(
        metric_type=metric_type,
        measured_at=measured_at,
        value=value,
        source=SOURCE_NAME,
        value_max=_optional_float(row, max_index),
        value_min=_optional_float(row, min_index),
    )


def _optional_column_index(headers: list[str], column: str) -> int | None:
    try:
        return headers.index(column)
    except ValueError:
        return None


def _optional_float(row: list[str], index: int | None) -> float | None:
    if index is None:
        return None
    try:
        value = float(row[index].strip())
    except (IndexError, ValueError):
        return None
    return value if math.isfinite(value) else None
