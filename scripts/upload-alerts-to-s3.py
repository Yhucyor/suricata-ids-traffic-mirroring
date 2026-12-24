
#!/usr/bin/env python3

import os
import sys
import io
import json
import gzip
import hashlib
import base64
import argparse

from datetime import datetime, timezone, timedelta
from collections import Counter


BUCKET_NAME = "suricata-evidence-24110349"
AWS_REGION = "us-east-1"
SOURCE_FILE = "/var/log/suricata/eve.json"
SENSOR_ID = "i-0818a0f51591b1f47"


# 1. Chuyen chuoi thoi gian sang UTC
def parse_time(value):
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))

    if timestamp.tzinfo is None:
        raise ValueError("Timestamp must include timezone")

    return timestamp.astimezone(timezone.utc)


# 2. Trich xuat cac ban ghi alert
def extract_alerts(source_file, start_time, end_time):
    alerts = []
    signatures = Counter()

    with open(source_file, "rb") as file:
        remaining = os.fstat(file.fileno()).st_size

        while remaining > 0:
            line = file.readline(remaining)

            if not line:
                raise RuntimeError("Source file changed during reading")

            remaining -= len(line)

            if not line.endswith(b"\n"):
                raise RuntimeError("Incomplete log record, please retry")

            if not line.strip():
                continue

            event = json.loads(line)

            if event.get("event_type") != "alert":
                continue

            timestamp = parse_time(event["timestamp"])

            if start_time <= timestamp < end_time:
                alerts.append(line.rstrip(b"\r\n") + b"\n")
                signatures[event["alert"]["signature_id"]] += 1

    return alerts, signatures


# 3. Nen du lieu bang GZIP
def compress_alerts(alerts):
    original_data = b"".join(alerts)

    buffer = io.BytesIO()

    with gzip.GzipFile(
        filename="",
        mode="wb",
        fileobj=buffer,
        compresslevel=9,
        mtime=0
    ) as file:
        file.write(original_data)

    compressed_data = buffer.getvalue()

    if gzip.decompress(compressed_data) != original_data:
        raise RuntimeError("GZIP integrity verification failed")

    return original_data, compressed_data


# 4. Tao S3 Object Key
def create_object_key(start_time, end_time, sha256, production):
    start_label = start_time.strftime("%Y%m%dT%H%M%SZ")
    end_label = end_time.strftime("%Y%m%dT%H%M%SZ")

    filename = (
        f"alerts-{start_label}-{end_label}-{sha256}.jsonl.gz"
    )

    if not production:
        return f"suricata/tests/script-upload/{filename}"

    return (
        f"suricata/alerts/"
        f"sensor={SENSOR_ID}/"
        f"year={start_time.year:04d}/"
        f"month={start_time.month:02d}/"
        f"day={start_time.day:02d}/"
        f"{filename}"
    )


# 5. Kiem tra Object tren S3
def verify_object(response, data, metadata):
    expected_checksum = base64.b64encode(
        hashlib.sha256(data).digest()
    ).decode("ascii")

    remote_metadata = response.get("Metadata", {})

    checks = {
        "Object size":
            response["ContentLength"] == len(data),

        "Content type":
            response.get("ContentType") == "application/gzip",

        "Encryption":
            response.get("ServerSideEncryption") == "AES256",

        "Version ID":
            response.get("VersionId") not in (None, "", "null"),

        "S3 checksum":
            response.get("ChecksumSHA256") == expected_checksum,

        "Metadata":
            all(
                remote_metadata.get(key) == value
                for key, value in metadata.items()
            )
    }

    for name, result in checks.items():
        print(f"{name}: {'PASS' if result else 'FAIL'}")

    if not all(checks.values()):
        raise RuntimeError("S3 object verification failed")

    print("Version ID:", response.get("VersionId"))
    print("PASS: S3 object verified")


# 6. Upload du lieu len Amazon S3
def upload_to_s3(key, data, metadata, production):
    import boto3
    from botocore.exceptions import ClientError

    s3 = boto3.client("s3", region_name=AWS_REGION)

    checksum = base64.b64encode(
        hashlib.sha256(data).digest()
    ).decode("ascii")

    # Kiem tra object da ton tai hay chua
    try:
        existing = s3.head_object(
            Bucket=BUCKET_NAME,
            Key=key,
            ChecksumMode="ENABLED"
        )

    except ClientError as error:
        code = error.response["Error"]["Code"]

        if code not in ("404", "NotFound", "NoSuchKey"):
            raise

    else:
        verify_object(existing, data, metadata)
        print("SKIP: Object already exists")
        return

    params = {
        "Bucket": BUCKET_NAME,
        "Key": key,
        "Body": data,
        "ContentType": "application/gzip",
        "StorageClass": "STANDARD",
        "ServerSideEncryption": "AES256",
        "ChecksumSHA256": checksum,
        "Metadata": metadata
    }

    # Kiem tra SDK co ho tro conditional write hay khong
    operation = s3.meta.service_model.operation_model("PutObject")
    supports_conditional = (
        "IfNoneMatch" in operation.input_shape.members
    )

    if supports_conditional:
        params["IfNoneMatch"] = "*"

    elif production:
        raise RuntimeError(
            "Production upload requires conditional write support"
        )

    else:
        print("WARNING: Single-writer test mode")

    try:
        response = s3.put_object(**params)

        status = response["ResponseMetadata"]["HTTPStatusCode"]

        if status != 200:
            raise RuntimeError(f"Unexpected HTTP status: {status}")

        print("HTTP status:", status)
        print("ETag:", response.get("ETag"))
        print("PASS: Upload completed")

    except ClientError as error:
        status = error.response["ResponseMetadata"]["HTTPStatusCode"]

        if status != 412:
            raise

        print("SKIP: Object was created by another request")

    # Xac minh object sau khi upload
    remote = s3.head_object(
        Bucket=BUCKET_NAME,
        Key=key,
        ChecksumMode="ENABLED"
    )

    verify_object(remote, data, metadata)


# 7. Tham so dong lenh
def get_arguments():
    parser = argparse.ArgumentParser(
        description="Export Suricata alerts to Amazon S3"
    )

    parser.add_argument(
        "--source",
        default=SOURCE_FILE,
        help="Path to Suricata eve.json"
    )

    parser.add_argument(
        "--start",
        required=True,
        help="Start timestamp in UTC"
    )

    parser.add_argument(
        "--end",
        required=True,
        help="End timestamp in UTC (exclusive)"
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Process alerts without uploading to S3"
    )

    parser.add_argument(
        "--production",
        action="store_true",
        help="Upload to the production alerts prefix"
    )

    parser.add_argument(
        "--expected-count",
        type=int,
        help="Expected number of alerts for testing"
    )

    return parser.parse_args()


# 8. Chuong trinh chinh
def main():
    args = get_arguments()

    start_time = parse_time(args.start)
    end_time = parse_time(args.end)

    if start_time >= end_time:
        raise ValueError("Start time must be before end time")

    if start_time.microsecond or end_time.microsecond:
        raise ValueError("Use timestamps with whole seconds")

    # Production batches must not span multiple UTC dates
    if args.production:
        last_time = end_time - timedelta(microseconds=1)

        if start_time.date() != last_time.date():
            raise ValueError(
                "Production batch must belong to one UTC day"
            )

    print("===== SURICATA S3 LOG STORAGE =====")
    print("Source:", args.source)
    print("Bucket:", BUCKET_NAME)
    print("Region:", AWS_REGION)
    print("Sensor:", SENSOR_ID)
    print("Start time:", start_time.isoformat())
    print("End time:", end_time.isoformat())

    alerts, signatures = extract_alerts(
        args.source,
        start_time,
        end_time
    )

    alert_count = len(alerts)

    print("\n===== ALERT STATISTICS =====")
    print("Total alerts:", alert_count)

    for sid, count in signatures.most_common():
        print(f"SID {sid}: {count}")

    if args.expected_count is not None:
        if alert_count != args.expected_count:
            raise RuntimeError(
                f"Expected {args.expected_count} alerts, "
                f"found {alert_count}"
            )

        print("PASS: Expected alert count matched")

    if alert_count == 0:
        print("SKIP: No alerts found")
        return

    original, compressed = compress_alerts(alerts)

    original_size = len(original)
    compressed_size = len(compressed)

    saved_size = original_size - compressed_size

    reduction = (
        1 - compressed_size / original_size
    ) * 100

    ratio = original_size / compressed_size

    original_sha256 = hashlib.sha256(original).hexdigest()
    compressed_sha256 = hashlib.sha256(compressed).hexdigest()

    print("\n===== COMPRESSION STATISTICS =====")
    print("Original size:", original_size, "bytes")
    print("Compressed size:", compressed_size, "bytes")
    print("Saved size:", saved_size, "bytes")
    print(f"Size reduction: {reduction:.2f}%")
    print(f"Compression ratio: {ratio:.2f}:1")

    print("\n===== INTEGRITY VERIFICATION =====")
    print("Original SHA-256:", original_sha256)
    print("Compressed SHA-256:", compressed_sha256)
    print("PASS: GZIP integrity verified")

    key = create_object_key(
        start_time,
        end_time,
        compressed_sha256,
        args.production
    )

    metadata = {
        "source": "suricata-sensor",
        "sensor-id": SENSOR_ID,
        "event-type": "alert",
        "alert-count": str(alert_count),
        "format": "jsonl",
        "compression": "gzip",
        "sha256": compressed_sha256,
        "original-sha256": original_sha256,
        "start-time": start_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end-time": end_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    }

    print("\n===== S3 DESTINATION =====")
    print("Object key:", key)
    print(f"S3 URI: s3://{BUCKET_NAME}/{key}")

    if args.dry_run:
        print("\nPASS: Dry run completed")
        print("No data uploaded to S3")
        return

    print("\n===== S3 UPLOAD =====")

    upload_to_s3(
        key,
        compressed,
        metadata,
        args.production
    )

    print("\nPASS: S3 log storage completed")


if __name__ == "__main__":
    try:
        main()

    except Exception as error:
        print("FAIL:", error, file=sys.stderr)
        sys.exit(1)
