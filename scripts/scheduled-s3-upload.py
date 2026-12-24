#!/usr/bin/env python3

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile

from datetime import datetime, timedelta, timezone
from pathlib import Path


# ============================================================
# 1. CONFIGURATION
# ============================================================

STATE_DIR = Path("/var/lib/suricata-s3-upload")

CHECKPOINT_FILE = STATE_DIR / "checkpoint.json"

LOCK_FILE = STATE_DIR / "upload.lock"

PENDING_DIR = STATE_DIR / "pending"

UPLOADER_SCRIPT = Path(
    "/opt/suricata/scripts/upload-alerts-to-s3.py"
)

SOURCE_FILE = Path("/var/log/suricata/eve.json")

SENSOR_ID = "i-0818a0f51591b1f47"

WINDOW_SECONDS = 300

GRACE_SECONDS = 120

MAX_WINDOWS_PER_RUN = 12

UPLOAD_TIMEOUT = 180

EXPECTED_UPLOADER_SHA256 = (
    "89d8b5929f4353d463d0b687063c7a6807"
    "b12a49bc0435d80518c8821a55f98c"
)


# ============================================================
# 2. TIME UTILITIES
# ============================================================

def utc_now():
    return datetime.now(timezone.utc)


def parse_utc(value):
    timestamp = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if timestamp.tzinfo is None:
        raise ValueError("Timestamp must include timezone")

    return timestamp.astimezone(timezone.utc)


def format_utc(timestamp):
    return timestamp.astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def compact_timestamp(timestamp):
    return timestamp.astimezone(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )


def log(message):
    print(
        f"[{utc_now().isoformat()}] {message}",
        flush=True
    )


# ============================================================
# 3. TIME WINDOW CALCULATION
# ============================================================

def calculate_eligible_end(now, window_seconds, grace_seconds):

    safe_cutoff = now - timedelta(
        seconds=grace_seconds
    )

    eligible_timestamp = (
        int(safe_cutoff.timestamp()) // window_seconds
    ) * window_seconds

    return datetime.fromtimestamp(
        eligible_timestamp,
        tz=timezone.utc
    )


def calculate_pending_windows(start, eligible_end):

    pending_seconds = max(
        0,
        (eligible_end - start).total_seconds()
    )

    return int(pending_seconds // WINDOW_SECONDS)


# ============================================================
# 4. CHECKPOINT MANAGEMENT
# ============================================================

def load_checkpoint():

    if not CHECKPOINT_FILE.is_file():
        raise RuntimeError("Checkpoint file not found")

    with CHECKPOINT_FILE.open("r", encoding="utf-8") as file:
        state = json.load(file)

    if state["schema_version"] != 1:
        raise RuntimeError("Unsupported checkpoint schema")

    if state["sensor_id"] != SENSOR_ID:
        raise RuntimeError("Sensor identity mismatch")

    if state["source"] != str(SOURCE_FILE):
        raise RuntimeError("Unexpected source file")

    if state["window_seconds"] != WINDOW_SECONDS:
        raise RuntimeError("Window configuration mismatch")

    if state["grace_seconds"] != GRACE_SECONDS:
        raise RuntimeError("Grace period mismatch")

    next_start = parse_utc(state["next_start"])

    if next_start.microsecond != 0:
        raise RuntimeError("Invalid checkpoint precision")

    if int(next_start.timestamp()) % WINDOW_SECONDS != 0:
        raise RuntimeError("Checkpoint is not aligned")

    if next_start > utc_now():
        raise RuntimeError("Checkpoint is in the future")

    if state["source_size"] < 0:
        raise RuntimeError("Invalid saved source size")

    return state


def sync_directory(directory):

    fd = os.open(str(directory), os.O_RDONLY)

    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save_checkpoint(state):

    fd, temp_name = tempfile.mkstemp(
        prefix=".checkpoint-",
        dir=STATE_DIR
    )

    temp_path = Path(temp_name)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:

            json.dump(
                state,
                file,
                indent=4
            )

            file.write("\n")
            file.flush()
            os.fsync(file.fileno())

        # Atomic checkpoint replacement.
        os.replace(
            temp_path,
            CHECKPOINT_FILE
        )

        sync_directory(STATE_DIR)

    finally:
        if temp_path.exists():
            temp_path.unlink()


# ============================================================
# 5. SOURCE FILE VALIDATION
# ============================================================

def validate_source(state, minimum_size=None):

    if not SOURCE_FILE.is_file():
        raise RuntimeError("Suricata source file not found")

    file_stat = SOURCE_FILE.stat()

    if file_stat.st_dev != state["source_device"]:
        raise RuntimeError(
            "Source filesystem device changed"
        )

    if file_stat.st_ino != state["source_inode"]:
        raise RuntimeError(
            "Source inode changed: possible log rotation"
        )

    required_size = state["source_size"]

    if minimum_size is not None:
        required_size = max(
            required_size,
            minimum_size
        )

    if file_stat.st_size < required_size:
        raise RuntimeError(
            "Source file decreased in size: "
            "possible truncation or rotation"
        )

    return file_stat


def validate_uploader():

    if not UPLOADER_SCRIPT.is_file():
        raise RuntimeError("Uploader script not found")

    actual_sha256 = hashlib.sha256(
        UPLOADER_SCRIPT.read_bytes()
    ).hexdigest()

    if actual_sha256 != EXPECTED_UPLOADER_SHA256:
        raise RuntimeError(
            "Uploader script SHA-256 mismatch"
        )


# ============================================================
# 6. FILE LOCKING
# ============================================================

def acquire_lock():

    # fcntl is available on the Linux Sensor.
    import fcntl

    fd = os.open(
        str(LOCK_FILE),
        os.O_RDWR | os.O_CREAT,
        0o600
    )

    try:
        fcntl.flock(
            fd,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

    except BlockingIOError:
        os.close(fd)
        return None

    except Exception:
        os.close(fd)
        raise

    return fd


# ============================================================
# 7. PERSISTENT WINDOW SNAPSHOT
# ============================================================

def create_window_snapshot(state, start, end):

    PENDING_DIR.mkdir(
        mode=0o700,
        exist_ok=True
    )

    snapshot_name = (
        f"alerts-{compact_timestamp(start)}-"
        f"{compact_timestamp(end)}.jsonl"
    )

    snapshot = PENDING_DIR / snapshot_name

    validate_source(state)

    # Reuse the same snapshot when retrying a failed window.
    if snapshot.exists():

        if not snapshot.is_file():
            raise RuntimeError("Invalid pending snapshot")

        log(f"REUSE: Existing snapshot: {snapshot}")

        return snapshot

    fd, temp_name = tempfile.mkstemp(
        prefix=".snapshot-",
        dir=PENDING_DIR
    )

    temp_path = Path(temp_name)

    alert_count = 0

    try:
        with os.fdopen(fd, "wb") as output:
            with SOURCE_FILE.open("rb") as source:

                source_stat = os.fstat(
                    source.fileno()
                )

                if source_stat.st_dev != state["source_device"]:
                    raise RuntimeError("Source device changed")

                if source_stat.st_ino != state["source_inode"]:
                    raise RuntimeError("Source inode changed")

                snapshot_size = source_stat.st_size

                if snapshot_size < state["source_size"]:
                    raise RuntimeError("Source was truncated")

                # Only read bytes that existed when the
                # source file was opened.
                remaining = snapshot_size

                while remaining > 0:

                    line = source.readline(remaining)

                    if not line:
                        raise RuntimeError(
                            "Unexpected end of source file"
                        )

                    remaining -= len(line)

                    if not line.endswith(b"\n"):
                        raise RuntimeError(
                            "Incomplete JSONL record; retry later"
                        )

                    if not line.strip():
                        continue

                    event = json.loads(line)

                    if event.get("event_type") != "alert":
                        continue

                    timestamp = parse_utc(
                        event["timestamp"]
                    )

                    if start <= timestamp < end:

                        output.write(line)

                        alert_count += 1

            validate_source(
                state,
                minimum_size=snapshot_size
            )

            output.flush()
            os.fsync(output.fileno())

        os.replace(
            temp_path,
            snapshot
        )

        sync_directory(PENDING_DIR)

    finally:
        if temp_path.exists():
            temp_path.unlink()

    log(f"PASS: Snapshot created: {snapshot}")
    log(f"Snapshot alerts: {alert_count}")

    return snapshot


# ============================================================
# 8. EXECUTE S3 UPLOADER
# ============================================================

def execute_uploader(snapshot, start, end):

    command = [
        sys.executable,
        str(UPLOADER_SCRIPT),
        "--source",
        str(snapshot),
        "--start",
        format_utc(start),
        "--end",
        format_utc(end),
        "--production"
    ]

    log("Executing S3 uploader in production mode")

    result = subprocess.run(
        command,
        timeout=UPLOAD_TIMEOUT,
        check=False
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"Uploader failed with exit code "
            f"{result.returncode}"
        )

    log("PASS: Uploader completed successfully")


# ============================================================
# 9. PROCESS A SINGLE TIME WINDOW
# ============================================================

def process_window(state, start, end):

    log("=" * 55)

    log(f"Window start: {format_utc(start)}")
    log(f"Window end:   {format_utc(end)}")

    before_stat = validate_source(state)

    snapshot = create_window_snapshot(
        state,
        start,
        end
    )

    execute_uploader(
        snapshot,
        start,
        end
    )

    after_stat = validate_source(
        state,
        minimum_size=before_stat.st_size
    )

    updated_state = state.copy()

    updated_state["next_start"] = format_utc(end)

    updated_state["source_size"] = after_stat.st_size

    updated_state["last_success"] = {
        "start": format_utc(start),
        "end": format_utc(end),
        "completed_at": utc_now().isoformat()
    }

    updated_state["updated_at"] = utc_now().isoformat()

    # Advance only after successful uploader execution.
    save_checkpoint(updated_state)

    log(
        "PASS: Checkpoint advanced to "
        f"{updated_state['next_start']}"
    )

    # Delete only after the checkpoint has been committed.
    try:
        snapshot.unlink()
        sync_directory(PENDING_DIR)

        log("PASS: Processed snapshot removed")

    except OSError as error:

        log(
            f"WARNING: Snapshot cleanup failed: {error}"
        )

    return updated_state


# ============================================================
# 10. DISPLAY EXECUTION PLAN
# ============================================================

def display_plan(state, max_windows):

    start = parse_utc(
        state["next_start"]
    )

    now = utc_now()

    eligible_end = calculate_eligible_end(
        now,
        WINDOW_SECONDS,
        GRACE_SECONDS
    )

    pending_windows = calculate_pending_windows(
        start,
        eligible_end
    )

    planned_windows = min(
        pending_windows,
        max_windows
    )

    log("===== SCHEDULER EXECUTION PLAN =====")

    log(f"Sensor: {SENSOR_ID}")
    log(f"Source: {SOURCE_FILE}")
    log(f"Checkpoint: {format_utc(start)}")
    log(f"Current UTC: {now.isoformat()}")
    log(f"Eligible end: {format_utc(eligible_end)}")
    log(f"Window seconds: {WINDOW_SECONDS}")
    log(f"Grace seconds: {GRACE_SECONDS}")
    log(f"Pending windows: {pending_windows}")
    log(f"Planned windows: {planned_windows}")

    for i in range(planned_windows):

        window_start = start + timedelta(
            seconds=i * WINDOW_SECONDS
        )

        window_end = window_start + timedelta(
            seconds=WINDOW_SECONDS
        )

        log(
            f"Window {i + 1}: "
            f"{format_utc(window_start)} -> "
            f"{format_utc(window_end)}"
        )

    return planned_windows


# ============================================================
# 11. RUN SCHEDULER
# ============================================================

def run_scheduler(max_windows, execute):

    # Dry-run is read-only and does not invoke the uploader.
    if not execute:

        state = load_checkpoint()

        validate_source(state)
        validate_uploader()

        display_plan(
            state,
            max_windows
        )

        log("PASS: Scheduler dry-run completed")
        log("No data uploaded to S3")
        log("Checkpoint was not modified")

        return 0

    lock_fd = acquire_lock()

    if lock_fd is None:

        log(
            "SKIP: Another scheduler instance is running"
        )

        return 0

    try:

        state = load_checkpoint()

        validate_source(state)
        validate_uploader()

        planned_windows = display_plan(
            state,
            max_windows
        )

        if planned_windows == 0:

            log("SKIP: No eligible windows")

            return 0

        completed = 0

        for _ in range(planned_windows):

            start = parse_utc(
                state["next_start"]
            )

            end = start + timedelta(
                seconds=WINDOW_SECONDS
            )

            state = process_window(
                state,
                start,
                end
            )

            completed += 1

        log("===== SCHEDULER SUMMARY =====")
        log(f"Completed windows: {completed}")
        log(f"Next checkpoint: {state['next_start']}")

        log("PASS: Scheduler execution completed")

        return 0

    finally:
        # Closing the descriptor also releases its flock.
        os.close(lock_fd)


# ============================================================
# 12. COMMAND-LINE INTERFACE
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Automated Suricata S3 upload scheduler"
        )
    )

    mode = parser.add_mutually_exclusive_group()

    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Display execution plan without uploading"
    )

    mode.add_argument(
        "--execute",
        action="store_true",
        help="Execute production S3 uploads"
    )

    parser.add_argument(
        "--max-windows",
        type=int,
        default=MAX_WINDOWS_PER_RUN,
        choices=range(1, MAX_WINDOWS_PER_RUN + 1),
        metavar="N",
        help="Maximum windows per execution (1-12)"
    )

    args = parser.parse_args()

    try:

        return run_scheduler(
            max_windows=args.max_windows,
            execute=args.execute
        )

    except Exception as error:

        log(f"FAIL: {type(error).__name__}: {error}")

        log(
            "Scheduler stopped. "
            "Check the last committed checkpoint before retry."
        )

        return 1


if __name__ == "__main__":
    sys.exit(main())