"""Download the AREDN world map CSV and display a node's information."""

import csv
from datetime import datetime, timezone
from email.message import EmailMessage
import io
import math
import os
from pathlib import Path
import smtplib
import ssl
import sys
from urllib.error import URLError
from urllib.request import Request, urlopen

from absl import app
from absl import flags


CSV_URL = "https://worldmap.arednmesh.org/data/out.csv"
DEFAULT_NODE = "KN6WWD-YaleStreet"
WARNING_RECIPIENT = "malcolmslaney@gmail.com"

_NODE = flags.DEFINE_string("node", DEFAULT_NODE, "Node name to query.")
_CSV = flags.DEFINE_string(
    "csv", None, "Optional CSV save destination, overwritten when supplied."
)
_CHECK = flags.DEFINE_bool("check", False, "Email a warning if the node is stale.")
_MAX_AGE_HOURS = flags.DEFINE_float(
    "max_age_hours", 5.0, "Maximum last_seen age in hours before sending a warning."
)
flags.register_validator(
    "max_age_hours",
    lambda value: math.isfinite(value) and value > 0,
    message="--max_age_hours must be finite and greater than zero.",
)


def download_csv(destination: Path | None = None) -> str:
    """Download the world map's CSV export, optionally saving a local copy.

    Args:
        destination: Optional file to create or overwrite with the CSV export.

    Returns:
        The decoded CSV export.

    Raises:
        OSError: If the destination cannot be written.
        URLError: If the download fails.
        UnicodeDecodeError: If the export is not valid UTF-8.
    """
    request = Request(CSV_URL, headers={"User-Agent": "aredn-node-query/1.0"})
    with urlopen(request, timeout=30) as response:
        contents = response.read()
    if destination is not None:
        destination.write_bytes(contents)
    return contents.decode("utf-8-sig")


def find_node(csv_contents: str, node_name: str) -> dict[str, str]:
    """Find a node in a downloaded AREDN CSV export.

    Args:
        csv_contents: Decoded CSV export.
        node_name: Exact node name to match, ignoring case.

    Returns:
        The matching node's named columns and values.

    Raises:
        ValueError: If the node column or requested node is missing.
    """
    with io.StringIO(csv_contents, newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if not reader.fieldnames or "node" not in reader.fieldnames:
            raise ValueError("The downloaded CSV has no 'node' column.")
        for row in reader:
            if (row.get("node") or "").strip().casefold() == node_name.casefold():
                return {
                    field: row.get(field) or "" for field in reader.fieldnames
                }
    raise ValueError(f"Node {node_name!r} was not found in the AREDN map CSV.")


def hours_since_last_seen(node: dict[str, str]) -> float:
    """Calculate a node's age using its UTC last_seen timestamp.

    Args:
        node: Node status fields from the CSV export.

    Returns:
        Hours since last_seen, negative for a future timestamp.

    Raises:
        ValueError: If last_seen is missing or malformed.
    """
    last_seen = datetime.strptime(
        node.get("last_seen", ""), "%Y-%m-%d %H:%M:%S"
    ).replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - last_seen).total_seconds() / 3600


def format_status(node: dict[str, str], hours: float | None) -> str:
    """Format aligned node fields with the last_seen age.

    Args:
        node: Node status fields from the CSV export.
        hours: Hours since last_seen, or None if the timestamp is unavailable.

    Returns:
        Node status suitable for terminal output or an email body.
    """
    label_width = max(len(field) for field in node) + 1
    lines = []
    for field, value in node.items():
        if field == "last_seen":
            if hours is None:
                value = f"{value} (elapsed time unavailable)"
            else:
                elapsed = (
                    f"{hours:.2f} hours ago" if hours >= 0 else f"in {-hours:.2f} hours"
                )
                value = f"{value} UTC ({elapsed})"
        lines.append(f"{field + ':':<{label_width}} {value}")
    return "\n".join(lines)


def send_warning(node_name: str, hours: float, status: str) -> None:
    """Email a stale-node warning through an authenticated STARTTLS server.

    Args:
        node_name: Name of the stale node.
        hours: Hours since the node was last seen.
        status: Formatted current CSV status to include in the email.

    Raises:
        ValueError: If SMTP credentials or port configuration are invalid.
        OSError: If connecting to the SMTP server fails.
        smtplib.SMTPException: If authentication or delivery fails.
    """
    username = os.environ.get("SMTP_USERNAME")
    password = os.environ.get("SMTP_PASSWORD")
    if not username or not password:
        raise ValueError("Set SMTP_USERNAME and SMTP_PASSWORD to send warning emails.")
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "587"))
    if not 1 <= port <= 65535:
        raise ValueError("SMTP_PORT must be between 1 and 65535.")

    message = EmailMessage()
    message["From"] = os.environ.get("SMTP_FROM") or username
    message["To"] = WARNING_RECIPIENT
    message["Subject"] = f"AREDN warning: {node_name} last seen {hours:.2f} hours ago"
    message.set_content(
        f"Warning: {node_name} has not been seen for {hours:.2f} hours, "
        f"exceeding the {_MAX_AGE_HOURS.value:g}-hour threshold.\n\n"
        f"Current status from the AREDN world map CSV:\n{status}\n\n"
        f"Source: {CSV_URL}\n"
    )
    with smtplib.SMTP(host, port, timeout=30) as server:
        server.starttls(context=ssl.create_default_context())
        server.login(username, password)
        refused = server.send_message(message)
        if refused:
            raise smtplib.SMTPException("Warning email recipient was refused.")


def main(argv: list[str]) -> int:
    """Print the requested node and optionally email a stale-node warning.

    Args:
        argv: Command-line arguments remaining after Abseil parses flags.

    Returns:
        Zero on success, or one if querying, checking, or emailing fails.

    Raises:
        app.UsageError: If unexpected positional arguments are supplied.
    """
    if len(argv) > 1:
        raise app.UsageError("Unexpected positional arguments.")
    csv_path = Path(_CSV.value) if _CSV.value is not None else None
    try:
        csv_contents = download_csv(csv_path)
        node = find_node(csv_contents, _NODE.value)
    except (OSError, URLError, ValueError, csv.Error) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    if csv_path is not None:
        print(f"CSV saved to: {csv_path}")
    try:
        hours = hours_since_last_seen(node)
    except ValueError:
        hours = None
    status = format_status(node, hours)
    print(status)
    if _CHECK.value:
        if hours is None:
            print(
                "Error: Cannot check node age: invalid or missing last_seen.",
                file=sys.stderr,
            )
            return 1
        if hours > _MAX_AGE_HOURS.value:
            try:
                send_warning(node["node"], hours, status)
            except (OSError, ValueError, smtplib.SMTPException) as error:
                print(f"Error: Could not send warning email: {error}", file=sys.stderr)
                return 1
            print(f"Warning email sent to {WARNING_RECIPIENT}.")
        else:
            print(f"No warning: last_seen is within {_MAX_AGE_HOURS.value:g} hours.")
    return 0


if __name__ == "__main__":
    app.run(main)