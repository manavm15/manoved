# Databricks notebook source
import json
import os
import smtplib
import uuid
from email.message import EmailMessage

# COMMAND ----------

DEFAULT_CATALOG = "your_catalog"
DEFAULT_SCHEMA = "smartpage"
DEFAULT_OUTBOX_TABLE = "smartpage_email_outbox"
DEFAULT_SMTP_HOST = "smtp.example.com"
DEFAULT_SMTP_PORT = "25"
DEFAULT_MAIL_FROM = "smartpage@example.com"
DEFAULT_LIMIT = "50"
DEFAULT_MAX_ATTEMPTS = "5"
DEFAULT_WORKER_SLOT = "0"
DEFAULT_WORKER_COUNT = "1"

try:
    dbutils.widgets.text("catalog", DEFAULT_CATALOG)
    dbutils.widgets.text("schema", DEFAULT_SCHEMA)
    dbutils.widgets.text("outbox_table", DEFAULT_OUTBOX_TABLE)
    dbutils.widgets.text("smtp_host", DEFAULT_SMTP_HOST)
    dbutils.widgets.text("smtp_port", DEFAULT_SMTP_PORT)
    dbutils.widgets.text("mail_from", DEFAULT_MAIL_FROM)
    dbutils.widgets.text("limit", DEFAULT_LIMIT)
    dbutils.widgets.text("max_attempts", DEFAULT_MAX_ATTEMPTS)
    dbutils.widgets.text("worker_slot", DEFAULT_WORKER_SLOT)
    dbutils.widgets.text("worker_count", DEFAULT_WORKER_COUNT)
except NameError:
    dbutils = None


def widget(name, default):
    if dbutils is None:
        return os.getenv(name.upper(), default)
    return dbutils.widgets.get(name) or default


CATALOG = widget("catalog", DEFAULT_CATALOG)
SCHEMA = widget("schema", DEFAULT_SCHEMA)
OUTBOX_TABLE = widget("outbox_table", DEFAULT_OUTBOX_TABLE)
SMTP_HOST = widget("smtp_host", DEFAULT_SMTP_HOST)
SMTP_PORT = int(widget("smtp_port", DEFAULT_SMTP_PORT))
MAIL_FROM = widget("mail_from", DEFAULT_MAIL_FROM)
LIMIT = int(widget("limit", DEFAULT_LIMIT))
MAX_ATTEMPTS = int(widget("max_attempts", DEFAULT_MAX_ATTEMPTS))
WORKER_COUNT = max(1, int(widget("worker_count", DEFAULT_WORKER_COUNT)))
WORKER_SLOT = int(widget("worker_slot", DEFAULT_WORKER_SLOT)) % WORKER_COUNT
WORKER_ID = f"smartpage-email-worker-{WORKER_SLOT + 1}-of-{WORKER_COUNT}-{uuid.uuid4()}"
QUALIFIED_OUTBOX = f"`{CATALOG}`.`{SCHEMA}`.`{OUTBOX_TABLE}`"


def sql_literal(value):
    if value is None:
        return "NULL"
    return "'" + str(value).replace("'", "''") + "'"


def recipients_from_json(value):
    try:
        parsed = json.loads(value or "[]")
    except json.JSONDecodeError:
        parsed = [part.strip() for part in str(value or "").split(",")]
    return [str(item).strip() for item in parsed if str(item).strip()]


def is_concurrent_claim_error(exc):
    message = str(exc).lower()
    return any(
        marker in message
        for marker in (
            "concurrent",
            "conflicting commit",
            "deltaconcurrent",
            "delta_concurrent",
            "metadatachanged",
            "metadata_changed",
            "metadata of the delta table has been changed",
            "files were added",
            "files were deleted",
        )
    )


def ensure_outbox_table():
    try:
        spark.sql(
            f"""
            CREATE TABLE IF NOT EXISTS {QUALIFIED_OUTBOX} (
              id STRING NOT NULL,
              recipients STRING NOT NULL,
              subject STRING NOT NULL,
              body STRING NOT NULL,
              status STRING NOT NULL,
              attempts BIGINT NOT NULL,
              last_error STRING,
              created_at TIMESTAMP NOT NULL,
              claimed_at TIMESTAMP,
              claimed_by STRING,
              sent_at TIMESTAMP
            ) USING DELTA
            """
        )
    except Exception as exc:
        message = str(exc).lower()
        if "already exists" not in message and not is_concurrent_claim_error(exc):
            raise
    try:
        spark.sql(f"ALTER TABLE {QUALIFIED_OUTBOX} ADD COLUMNS (claimed_by STRING)")
    except Exception as exc:
        message = str(exc).lower()
        if "already exists" not in message and "duplicate" not in message and not is_concurrent_claim_error(exc):
            raise


def send_email(recipients, subject, body):
    msg = EmailMessage()
    msg["From"] = MAIL_FROM
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as smtp:
        smtp.send_message(msg)


def reset_stale_claims():
    spark.sql(
        f"""
        UPDATE {QUALIFIED_OUTBOX}
        SET status = 'pending',
            claimed_at = NULL,
            claimed_by = NULL,
            last_error = 'Reset stale SmartPage email claim'
        WHERE status = 'sending'
          AND claimed_at < current_timestamp() - INTERVAL 15 MINUTES
        """
    )


def claim_email(email_id, attempt):
    try:
        spark.sql(
            f"""
            UPDATE {QUALIFIED_OUTBOX}
            SET status = 'sending',
                attempts = {attempt},
                claimed_at = current_timestamp(),
                claimed_by = {sql_literal(WORKER_ID)},
                last_error = NULL
            WHERE id = {sql_literal(email_id)}
              AND status = 'pending'
            """
        )
    except Exception as exc:
        if is_concurrent_claim_error(exc):
            print(f"Email skipped because another worker won the claim race: {email_id}")
            return False
        raise
    rows = spark.sql(
        f"""
        SELECT count(*) AS claimed
        FROM {QUALIFIED_OUTBOX}
        WHERE id = {sql_literal(email_id)}
          AND status = 'sending'
          AND claimed_by = {sql_literal(WORKER_ID)}
        """
    ).collect()
    return bool(rows and int(rows[0]["claimed"]) > 0)


def mark_sent(email_id):
    spark.sql(
        f"""
        UPDATE {QUALIFIED_OUTBOX}
        SET status = 'sent',
            sent_at = current_timestamp(),
            last_error = NULL
        WHERE id = {sql_literal(email_id)}
          AND claimed_by = {sql_literal(WORKER_ID)}
        """
    )


def mark_failed(email_id, attempt, error):
    next_status = "failed" if attempt >= MAX_ATTEMPTS else "pending"
    claimed_at_value = "claimed_at" if next_status == "failed" else "NULL"
    claimed_by_value = sql_literal(WORKER_ID) if next_status == "failed" else "NULL"
    spark.sql(
        f"""
        UPDATE {QUALIFIED_OUTBOX}
        SET status = {sql_literal(next_status)},
            claimed_at = {claimed_at_value},
            claimed_by = {claimed_by_value},
            last_error = {sql_literal(error[:4000])}
        WHERE id = {sql_literal(email_id)}
          AND claimed_by = {sql_literal(WORKER_ID)}
        """
    )


# COMMAND ----------

ensure_outbox_table()
reset_stale_claims()
rows = spark.sql(
    f"""
    SELECT id, recipients, subject, body, attempts
    FROM {QUALIFIED_OUTBOX}
    WHERE status = 'pending'
      AND attempts < {MAX_ATTEMPTS}
      AND pmod(xxhash64(id), {WORKER_COUNT}) = {WORKER_SLOT}
    ORDER BY created_at ASC
    LIMIT {LIMIT}
    """
).collect()

if not rows:
    print(f"No queued emails for worker slot {WORKER_SLOT + 1}/{WORKER_COUNT}.")

sent = 0
failed = 0
for row in rows:
    item = row.asDict()
    email_id = item["id"]
    attempt = int(item.get("attempts") or 0) + 1
    if not claim_email(email_id, attempt):
        print(f"Email skipped because another worker claimed it: {email_id}")
        continue
    try:
        recipients = recipients_from_json(item["recipients"])
        if not recipients:
            raise ValueError("No recipients in queued email.")
        send_email(recipients, item["subject"], item["body"])
        mark_sent(email_id)
        sent += 1
        print(f"Email sent: {item['subject']}")
    except Exception as exc:
        mark_failed(email_id, attempt, str(exc))
        failed += 1
        print(f"Email failed: {item['subject']} - {exc}")

print(f"SmartPage email worker complete. sent={sent}, failed={failed}, checked={len(rows)}")
