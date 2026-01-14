import argparse
import csv
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

from dotenv import load_dotenv
from twilio.rest import Client
from db_functions import ensure_clinic_stub

DEFAULT_SLEEP_SECONDS = 2
CALL_POLL_SECONDS = 5
DTMF_WAIT_PREFIX = "ww"
PRESS_PAREN_PATTERN = re.compile(r"\([^)]*press[^)]*\)", re.IGNORECASE)
PRESS_TEXT_PATTERN = re.compile(r"press[^,;]*", re.IGNORECASE)
DTMF_DIGIT_PATTERN = re.compile(r"[0-9*#]")


def parse_args():
    """Define CLI options for single-call vs CSV dialing and parse the input."""
    parser = argparse.ArgumentParser(
        description="Trigger outbound Twilio calls via single number or CSV batch."
    )

    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument(
        "--to",
        help="Destination phone number. Formats like +14155552671 or 4155552671 are accepted.",
    )
    mode_group.add_argument(
        "--csv",
        help="Path to CSV containing doctor name and phone number columns.",
    )

    parser.add_argument(
        "--from-number",
        default=os.getenv("TWILIO_FROM_NUMBER"),
        help="Override the caller ID. Defaults to TWILIO_FROM_NUMBER.",
    )
    parser.add_argument(
        "--twiml-url",
        default=os.getenv("TWILIO_TWIML_URL"),
        help="Override the TwiML URL. Defaults to TWILIO_TWIML_URL.",
    )
    parser.add_argument(
        "--doctor-name",
        default=None,
        help="Name of the clinic or doctor for single-call mode.",
    )
    parser.add_argument(
        "--delay-seconds",
        type=float,
        default=DEFAULT_SLEEP_SECONDS,
        help="Optional delay inserted between CSV calls.",
    )
    return parser.parse_args()


def ensure_e164(value: str, default_country="+1") -> str:
    """Normalize user-provided phone strings to strict E.164 format."""
    digits = re.sub(r"\D", "", value or "")
    if not digits:
        raise ValueError("Phone number is empty.")

    if value.startswith("+"):
        return f"+{digits}"

    if len(digits) == 10:
        return f"{default_country}{digits}"
    if len(digits) > 10 and digits.startswith(default_country.lstrip("+")):
        return f"+{digits}"

    raise ValueError(
        "Phone number must be in E.164 format (+14155552671) or a 10-digit US number."
    )

def collect_dtmf_digits(buffer: List[str], text: str):
    """Pull any keypad digits out of free-form text and append to the buffer."""
    buffer.extend(DTMF_DIGIT_PATTERN.findall(text))


def parse_phone_and_dtmf(raw_phone: str, explicit_digits: Optional[str]) -> Tuple[str, Optional[str]]:
    """Split a CSV phone cell into a clean number plus optional DTMF sequence."""
    digits: List[str] = []
    remainder = raw_phone or ""

    def strip_pattern(pattern: re.Pattern):
        nonlocal remainder

        def _replacer(match):
            collect_dtmf_digits(digits, match.group(0))
            return ""

        remainder = pattern.sub(_replacer, remainder)

    strip_pattern(PRESS_PAREN_PATTERN)
    strip_pattern(PRESS_TEXT_PATTERN)

    if explicit_digits:
        collect_dtmf_digits(digits, explicit_digits)

    remainder = re.sub(r"\bphone\b.*", "", remainder, flags=re.IGNORECASE).strip()
    remainder_parts = re.split(r"(?:ext)", remainder, maxsplit=1, flags=re.IGNORECASE)
    remainder = remainder_parts[0].strip()

    dtmf_sequence = f"{DTMF_WAIT_PREFIX}{''.join(digits)}" if digits else None
    return remainder or raw_phone, dtmf_sequence


def parse_csv_rows(csv_path: str) -> List[Tuple[str, str, Optional[str]]]:
    """Read the campaign CSV and yield tuples of (doctor name, phone, DTMF)."""
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found at {csv_path}")

    rows: List[Tuple[str, str, Optional[str]]] = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError("CSV must include headers for doctor name and phone number.")

        def get_field(row, *candidates):
            for candidate in candidates:
                if candidate in row and row[candidate]:
                    return row[candidate]
            return ""

        for idx, raw_row in enumerate(reader, start=2):
            name = get_field(
                raw_row,
                "Provider Name",
                "Doctor Name",
                "Name",
            ).strip()
            phone = get_field(
                raw_row,
                "Phone Number",
                "Phone",
                "Number",
            ).strip()
            dtmf_hint = get_field(
                raw_row,
                "DTMF",
                "Digits",
                "Send Digits",
            ).strip()

            if not name or not phone:
                print(f"Skipping row {idx}: missing name or phone.")
                continue

            phone_without_instr, dtmf_sequence = parse_phone_and_dtmf(phone, dtmf_hint or None)
            phone_clean = re.split(r"(?:press|ext)", phone_without_instr, flags=re.IGNORECASE)[0]
            try:
                phone_e164 = ensure_e164(phone_clean)
            except ValueError as exc:
                print(f"Skipping row {idx}: {exc}")
                continue

            rows.append((name, phone_e164, dtmf_sequence))

    if not rows:
        raise ValueError("No valid rows found in CSV.")

    return rows

def place_call(
    client: Client,
    *,
    to_number: str,
    from_number: str,
    twiml_url: str,
    doctor_name: str,
    dtmf_sequence: Optional[str] = None,
) -> str:
    """Kick off a Twilio call, persist context for the agent, and return the Call SID."""
    doctor_name = doctor_name.strip() or "doctor's office"
    context_path = Path(__file__).with_name("call_context.json")
    context_path.write_text(
        json.dumps(
            {
                "doctor_name": doctor_name,
                "phone_number": to_number,
            }
        )
    )

    create_kwargs = {
        "to": to_number,
        "from_": from_number,
        "url": twiml_url,
    }
    if dtmf_sequence:
        create_kwargs["send_digits"] = dtmf_sequence

    try:
        ensure_clinic_stub(doctor_name, to_number)
    except Exception as exc:
        print(f"Warning: failed to seed clinic record: {exc}")

    call = client.calls.create(**create_kwargs)
    print(f"Call initiated to {to_number} for {doctor_name}.")
    print(f"  SID: {call.sid}")
    print(f"  Status: {call.status}")
    if dtmf_sequence:
        print(f"  DTMF: {dtmf_sequence} (sent via Twilio)")
    return call.sid


def wait_for_call_completion(client: Client, call_sid: str, poll_interval: int = CALL_POLL_SECONDS):
    """Poll Twilio until a call reaches a terminal status to keep context aligned."""
    print(f"Waiting for call {call_sid} to reach a terminal state...")
    while True:
        call = client.calls(call_sid).fetch()
        if call.status in {"completed", "failed", "busy", "no-answer", "canceled"}:
            print(f"Call {call_sid} finished with status: {call.status}")
            break
        time.sleep(poll_interval)


def main():
    """Entry point that validates env vars, parses CLI flags, and runs the dialer."""
    load_dotenv()
    args = parse_args()

    if not args.from_number:
        print("Missing TWILIO_FROM_NUMBER or --from-number.", file=sys.stderr)
        sys.exit(1)
    if not args.twiml_url:
        print("Missing TWILIO_TWIML_URL or --twiml-url.", file=sys.stderr)
        sys.exit(1)

    from_number = ensure_e164(args.from_number)
    account_sid = os.getenv("TWILIO_ACCOUNT_SID")
    auth_token = os.getenv("TWILIO_AUTH_TOKEN")

    if not account_sid or not auth_token:
        print("TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN must be set.", file=sys.stderr)
        sys.exit(1)

    client = Client(account_sid, auth_token)

    if args.csv:
        entries = parse_csv_rows(args.csv)
        for idx, (name, phone, dtmf_sequence) in enumerate(entries, start=1):
            print(f"\n[{idx}/{len(entries)}] Dialing {name} at {phone}")
            call_sid = place_call(
                client,
                to_number=phone,
                from_number=from_number,
                twiml_url=args.twiml_url,
                doctor_name=name,
                dtmf_sequence=dtmf_sequence,
            )
            wait_for_call_completion(client, call_sid)
            if args.delay_seconds > 0 and idx < len(entries):
                print(f"Waiting {args.delay_seconds} seconds before next call...")
                time.sleep(args.delay_seconds)
    else:
        try:
            to_number = ensure_e164(args.to)
        except ValueError as exc:
            print(f"Invalid destination number: {exc}", file=sys.stderr)
            sys.exit(1)

        call_sid = place_call(
            client,
            to_number=to_number,
            from_number=from_number,
            twiml_url=args.twiml_url,
            doctor_name=args.doctor_name or "doctor's office",
            dtmf_sequence=None,
        )
        wait_for_call_completion(client, call_sid)


if __name__ == "__main__":
    main()

