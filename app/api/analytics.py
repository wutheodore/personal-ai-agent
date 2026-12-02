from datetime import datetime, timezone
from statistics import fmean

from app.api.performance import (
    get_recent_measurements,
    safe_number,
)


def average_metric(records, field):

    values = []

    for record in records:

        value = safe_number(
            record.get(field)
        )

        if value is not None:

            values.append(value)

    if not values:

        return None

    return round(fmean(values), 4)


def summarize_measurements(records):

    completed = [
        record for record in records
        if record["outcome"] == "completed"
    ]

    cancelled = [
        record for record in records
        if record["outcome"] == "cancelled"
    ]

    failed = [
        record for record in records
        if record["outcome"] == "failed"
    ]

    streams = [
        record for record in records
        if record["kind"] == "stream"
    ]

    commands = [
        record for record in records
        if record["kind"] == "command"
    ]

    completed_streams = [
        record for record in completed
        if record["kind"] == "stream"
    ]

    token_counts = [
        record["generated_tokens"]
        for record in completed_streams
        if type(
            record.get("generated_tokens")
        ) is int
        and record["generated_tokens"] >= 0
    ]

    total = len(records)

    completion_rate = (
        round(len(completed) / total * 100, 2)
        if total > 0
        else None
    )

    cancellation_rate = (
        round(len(cancelled) / total * 100, 2)
        if total > 0
        else None
    )

    failure_rate = (
        round(len(failed) / total * 100, 2)
        if total > 0
        else None
    )

    return {
        "total_operations": total,

        "completed_operations": len(completed),
        "cancelled_operations": len(cancelled),
        "failed_operations": len(failed),

        "stream_operations": len(streams),
        "command_operations": len(commands),

        "completed_streams": len(
            completed_streams
        ),

        "completion_rate_percent": completion_rate,
        "cancellation_rate_percent": cancellation_rate,
        "failure_rate_percent": failure_rate,

        "avg_duration_seconds": average_metric(
            records,
            "duration_seconds",
        ),

        "avg_stream_duration_seconds": average_metric(
            completed_streams,
            "duration_seconds",
        ),

        "avg_first_chunk_seconds": average_metric(
            completed_streams,
            "first_chunk_seconds",
        ),

        "avg_tokens_per_second": average_metric(
            completed_streams,
            "tokens_per_second",
        ),

        "total_generated_tokens": (
            sum(token_counts)
            if token_counts
            else None
        ),

        "token_measurement_count": len(
            token_counts
        ),
    }


def get_performance_analytics(limit=100):

    records = get_recent_measurements(
        limit=limit
    )

    return {
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(timespec="seconds"),

        "limit": limit,

        "scope": "recent_recorded_operations",

        "summary": summarize_measurements(
            records
        ),

        "records": records,
    }