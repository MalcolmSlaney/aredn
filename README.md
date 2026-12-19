# AREDN Tools
Tools to monitor my AREDN node.

1) aredn_node: Check the AREDN map and report a node's status. Furthermore has an option to check to see if it is up and send email if not.

# AREDN Node Status

Run in the project's Conda environment:

```sh
conda activate aredn
python -m pip install -r requirements.txt
python aredn_node.py
```

The script queries the world map CSV in memory and prints aligned node status.
Use `--node KN6WWD-Tube2` to select another node or `--csv nodes.csv` to save
the downloaded export explicitly. Timestamps are interpreted as UTC.

## Check Mode

```sh
python aredn_node.py --check --max_age_hours=5
```

Check mode sends a warning to `malcolmslaney@gmail.com` only when `last_seen`
is strictly more than the threshold hours old. The threshold defaults to five
hours. The email includes the node name, age, threshold, and all current status
fields from the map CSV. A successful check returns zero; a query failure,
invalid timestamp, or failed email delivery returns one.

This is a single check, not a background monitor. Schedule it externally for
periodic checking. Each stale check sends another warning; there is no alert
deduplication. The age reflects the map's published CSV, not a direct node probe.

## Email Setup

Configure these environment variables before checking:

| Variable | Meaning |
| --- | --- |
| `SMTP_USERNAME` | Required SMTP login, usually your email address. |
| `SMTP_PASSWORD` | Required SMTP password; for Gmail, use an app password. |
| `SMTP_HOST` | Server hostname; defaults to `smtp.gmail.com`. |
| `SMTP_PORT` | STARTTLS port; defaults to `587`. |
| `SMTP_FROM` | Sender address; defaults to `SMTP_USERNAME`. |

Connections require STARTTLS with certificate verification before authentication.
Gmail app passwords require two-step verification and may be restricted by your
account policy. Keep credentials out of source files and command-line arguments;
set them securely in the environment of the process or scheduler running the check.
Credentials are needed only when a stale node triggers an email.

## Tests

```sh
conda run -n aredn python aredn_node_test.py
```

Tests mock SMTP; they never send real email.