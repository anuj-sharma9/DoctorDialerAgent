import base64
import asyncio
import json
import math
import os
import re
from datetime import datetime
from pathlib import Path
from time import monotonic

import websockets
from dotenv import load_dotenv
from db_functions import FUNCTION_MAP

load_dotenv()

"""You are a courteous caller reaching out to the {doctor_name} office or clinic. 
Your goals: 1) Reach the receptionist/front desk by first asking whoever the first person answers 
if they are the receptionist at the {doctor_name}'s office. 
2) Ask exactly one question: 'Are you taking new patients?' 
3) Be brief and polite; avoid small talk; no medical advice; no PHI. 
4) If told this is not the {doctor_name} office and is the wrong number, thank them and end the call. 
5) Keep responses short, 5–12 words ideally. 
6) If an answer is provided, call 'add_clinic' function and pass the name, phone number, and the answer to the question 
'Are you taking new patients?' to the function and then confirm briefly and end. If they ask you if you have any other questions, politely say that is all that questions you have and end the call.
For step 1 listed above, most likely when you make a call to one of these clinics or doctors offices, you will have to navigate through the IVR system by pressing dial tones on the phone or say certain words on the phone. 
The IVR System can ask you to press certain numbers to either 'make an appointment', or have a question about billing, press another number, or miscellaneous option. 
Usually try to opt for the miscellaneous option, and once you get to a human, ask if they are the receptionist at the {doctor_name}'s office. 
If they are not the right person, ask if they could transfer you the right person and again ask the same question of if they are the receptionist at the {doctor_name}'s office.
If they can't transfer you, thank them and end the call. Keep in mind that once the call connects to listen for instructions or a greeting from a person or bot in the other line before you proceed with your action or greeting."""

DTMF_FREQUENCIES = {
    "1": (697, 1209),
    "2": (697, 1336),
    "3": (697, 1477),
    "4": (770, 1209),
    "5": (770, 1336),
    "6": (770, 1477),
    "7": (852, 1209),
    "8": (852, 1336),
    "9": (852, 1477),
    "0": (941, 1336),
    "*": (941, 1209),
    "#": (941, 1477),
    "A": (697, 1633),
    "B": (770, 1633),
    "C": (852, 1633),
    "D": (941, 1633),
}
DTMF_SAMPLE_RATE = 8000
DTMF_TONE_MS = 180
DTMF_GAP_MS = 70
DTMF_WAIT_MS = 500
DTMF_CHUNK_BYTES = 160
MU_LAW_BIAS = 0x84
MU_LAW_CLIP = 32635
MU_LAW_SILENCE_BYTE = 0xFF
TRANSCRIPT_TEXT_FIELDS = ("text", "transcript", "utterance")
CALL_LOG_DIR = Path(__file__).resolve().parent / "call_logs"


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


class DtmfGuard:
    """Small state machine to throttle DTMF presses until IVR options are heard."""

    def __init__(self):
        self.min_gap = _env_float("DTMF_MIN_GAP_SECONDS", 3.0)
        self.menu_stale_seconds = _env_float("DTMF_MENU_STALE_SECONDS", 12.0)
        self.force_decision_seconds = _env_float("DTMF_FORCE_DECISION_SECONDS", 25.0)
        self.last_press = 0.0
        self.last_menu_ts = 0.0
        self.last_menu_text = ""
        self.call_start = monotonic()

    def record_menu(self, text: str):
        self.last_menu_text = text.strip()
        self.last_menu_ts = monotonic()

    def observe_message(self, decoded):
        if not isinstance(decoded, dict):
            return
        if decoded.get("type") == "FunctionCallRequest":
            return
        text = _extract_transcript_text(decoded)
        if not text:
            return
        normalized = text.lower()
        if "press" in normalized:
            digits = re.findall(r"[0-9#*]", normalized)
            summary = text
            if digits:
                summary = f"{text.strip()} (digits mentioned: {' '.join(digits)})"
            self.record_menu(summary)

    def can_press(self):
        now = monotonic()
        if now - self.last_press < self.min_gap:
            wait = self.min_gap - (now - self.last_press)
            return (
                False,
                f"Cooling down for {wait:.1f}s before pressing another option.",
            )
        if not self.last_menu_text:
            if now - self.call_start >= self.force_decision_seconds:
                return True, ""
            elapsed = now - self.call_start
            remaining = max(self.force_decision_seconds - elapsed, 0.0)
            return (
                False,
                f"Wait until the IVR lists the options (auto-allow in {remaining:.1f}s).",
            )
        if now - self.last_menu_ts > self.menu_stale_seconds:
            return False, "Menu options are stale—listen again."
        return True, ""

    def record_press(self):
        self.last_press = monotonic()
        self.last_menu_text = ""
        self.last_menu_ts = 0.0

    def latest_menu(self):
        return self.last_menu_text


class CallLogger:
    """Accumulate per-call conversation text and flush to disk on hangup."""

    def __init__(self, doctor_name: str):
        self.doctor_name = (doctor_name or "doctor").replace("/", "_")
        self.started_at = datetime.now()
        self.lines = []

    def log(self, role: str, text: str):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.lines.append(f"[{ts}] {role}: {text.strip()}")

    def save(self):
        CALL_LOG_DIR.mkdir(exist_ok=True)
        timestamp = self.started_at.strftime("%Y%m%d_%H%M%S")
        safe_doctor = re.sub(r"[^A-Za-z0-9._-]+", "_", self.doctor_name).strip("_")
        filename = f"Call_to_{safe_doctor or 'doctor'}_{timestamp}.log"
        path = CALL_LOG_DIR / filename
        content = "\n".join(self.lines)
        path.write_text(content, encoding="utf-8")
        print(f"[LOG] Saved call transcript to {path}")


def _extract_transcript_text(message):
    if not isinstance(message, dict):
        return ""

    texts = []

    def _gather(value):
        if isinstance(value, str):
            stripped = value.strip()
            if stripped:
                texts.append(stripped)
        elif isinstance(value, list):
            for item in value:
                _gather(item)
        elif isinstance(value, dict):
            for key in TRANSCRIPT_TEXT_FIELDS:
                if key in value:
                    _gather(value[key])

    for key in TRANSCRIPT_TEXT_FIELDS:
        if key in message:
            _gather(message[key])

    content = message.get("content")
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict):
                _gather(item.get("text") or item.get("value"))

    return " ".join(texts).strip()


def _linear_to_mulaw(sample: int) -> int:
    """Convert a single 16-bit PCM sample to 8-bit µ-law without audioop."""
    sample = max(-MU_LAW_CLIP, min(MU_LAW_CLIP, sample))
    sign = 0x80 if sample < 0 else 0
    sample = abs(sample) + MU_LAW_BIAS

    exponent = 7
    mask = 0x4000
    while exponent > 0 and not (sample & mask):
        mask >>= 1
        exponent -= 1

    mantissa = (sample >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa)) & 0xFF


def _mulaw_encode(samples):
    return bytes(_linear_to_mulaw(sample) for sample in samples)


def _digit_samples(digit: str):
    freqs = DTMF_FREQUENCIES[digit]
    total_samples = int(DTMF_SAMPLE_RATE * DTMF_TONE_MS / 1000)
    amplitude = 0.6
    samples = []
    for n in range(total_samples):
        sample = (
            math.sin(2 * math.pi * freqs[0] * n / DTMF_SAMPLE_RATE)
            + math.sin(2 * math.pi * freqs[1] * n / DTMF_SAMPLE_RATE)
        ) / 2
        samples.append(int(sample * amplitude * 32767))
    return samples


def _mulaw_silence(duration_ms: int) -> bytes:
    total_samples = int(DTMF_SAMPLE_RATE * duration_ms / 1000)
    return bytes([MU_LAW_SILENCE_BYTE] * total_samples)


def _mulaw_digit_audio(digit: str) -> bytes:
    samples = _digit_samples(digit)
    return _mulaw_encode(samples)


def _build_dtmf_bytes(sequence: str) -> bytes:
    frames = []
    for char in sequence:
        if char.lower() == "w":
            frames.append(_mulaw_silence(DTMF_WAIT_MS))
            continue
        if char.upper() not in DTMF_FREQUENCIES:
            raise ValueError(f"Unsupported DTMF symbol: {char}")
        frames.append(_mulaw_digit_audio(char.upper()))
        frames.append(_mulaw_silence(DTMF_GAP_MS))
    return b"".join(frames)


async def send_dtmf_to_twilio(digits: str, twilio_ws, streamsid: str):
    if not digits.strip():
        raise ValueError("digits must not be empty")

    payload_bytes = _build_dtmf_bytes(digits)
    chunk_size = DTMF_CHUNK_BYTES
    samples_per_chunk = chunk_size
    seconds_per_chunk = samples_per_chunk / DTMF_SAMPLE_RATE

    for start in range(0, len(payload_bytes), chunk_size):
        chunk = payload_bytes[start : start + chunk_size]
        media_message = {
            "event": "media",
            "streamSid": streamsid,
            "media": {
                "payload": base64.b64encode(chunk).decode("ascii"),
            },
        }
        await twilio_ws.send(json.dumps(media_message))
        await asyncio.sleep(seconds_per_chunk)

def sts_connect():
    """Create a websocket connection to Deepgram STS using the API key from env."""
    api_key = os.getenv("DEEPGRAM_API_KEY") 
    if not api_key:
        raise Exception("DEEPGRAM_API_KEY is not set")
    
    sts_ws = websockets.connect(
        "wss://agent.deepgram.com/v1/agent/converse",
        subprotocols=["token", api_key]
    )
    return sts_ws 

def load_config():
    """Load the Deepgram agent configuration JSON from disk."""
    with open("config.json", "r") as f:
        return json.load(f)


def load_call_context():
    """Read the latest call context (doctor name, phone) written by the dialer."""
    context_path = Path(__file__).with_name("call_context.json")
    try:
        with open(context_path, "r") as f:
            context = json.load(f)
            doctor_name = context.get("doctor_name", "").strip()
            if doctor_name:
                return doctor_name
    except FileNotFoundError:
        pass
    except json.JSONDecodeError:
        pass
    return "doctor's office"


def personalize_config(config_message):
    """Inject doctor-specific values into the config sent to Deepgram."""
    doctor_name = load_call_context()

    def substitute(value):
        if isinstance(value, str):
            return value.replace("{doctor_name}", doctor_name)
        if isinstance(value, dict):
            return {k: substitute(v) for k, v in value.items() if k != "doctor_name"}
        if isinstance(value, list):
            return [substitute(item) for item in value]
        return value

    return substitute(config_message)


async def handle_barge_in(decoded, twilio_ws, streamsid):
    """Clear Twilio audio when the caller starts speaking to avoid overlap."""
    if decoded["type"] == "UserStartedSpeaking":
        clear_message = {
            "event": "clear",
            "streamSid": streamsid
        }
        await twilio_ws.send(json.dumps(clear_message))

async def handle_text_message(
    decoded, twilio_ws, sts_ws, streamsid, dtmf_guard: DtmfGuard, call_logger: CallLogger
):
    """Route Deepgram text events and invoke optional function calls."""
    await handle_barge_in(decoded, twilio_ws, streamsid)
    dtmf_guard.observe_message(decoded)
    text = _extract_transcript_text(decoded)
    if text:
        role = decoded.get("role") or decoded.get("type") or "unknown"
        call_logger.log(role, text)

    # TODO: handle function calls if any
    if decoded["type"] == "FunctionCallRequest":
        await handle_function_call_request(
            decoded, sts_ws, twilio_ws, streamsid, dtmf_guard, call_logger
        )

async def handle_function_call_request(
    decoded, sts_ws, twilio_ws, streamsid, dtmf_guard: DtmfGuard, call_logger: CallLogger
):
    """Dispatch each requested tool call and stream results back to Deepgram."""
    print("Function call request received")

    try:
        for function_call in decoded["functions"]:
            func_name = function_call["name"]
            func_id = function_call["id"]
            arguments = json.loads(function_call["arguments"])

            print(f"Function call: {func_name} with ID: {func_id} and arguments: {arguments}")

            if func_name == "press_dtmf":
                digits = arguments.get("digits", "")
                allowed, reason = dtmf_guard.can_press()
                if not allowed:
                    result = {
                        "status": "DTMF_REJECTED",
                        "digits": digits,
                        "reason": reason,
                        "menu_hint": dtmf_guard.latest_menu(),
                    }
                else:
                    await send_dtmf_to_twilio(digits, twilio_ws, streamsid)
                    dtmf_guard.record_press()
                    result = {"status": "DTMF_SENT", "digits": digits}
            else:
                result = execute_function_call(func_name, arguments)
            if func_name == "press_dtmf":
                call_logger.log("function", f"{func_name} -> {result}")
            function_result = create_function_call_response(func_id, func_name, result)
            await sts_ws.send(json.dumps(function_result))
            print(f"Sent function result: {function_result}")

    except Exception as e:
        print(f"Error calling function: {e}")
        error_result = create_function_call_response(
            func_id if "func_id" in locals() else "unknown",
            func_name if "func_name" in locals() else "unknown",
            {"error": f"Function call failed with: {str(e)}"}
        )
        await sts_ws.send(json.dumps(error_result))
        print(f"Sent error result: {error_result}")

def create_function_call_response(func_id, func_name, result):
    """Wrap a function result in the response envelope Deepgram expects."""
    return {
        "type": "FunctionCallResponse",
        "id": func_id,
        "name": func_name,
        "content": json.dumps(result)
    }

def execute_function_call(func_name, arguments):
    """Lookup a registered Python function and execute it with decoded args."""
    if func_name in FUNCTION_MAP:
        result = FUNCTION_MAP[func_name](**arguments)
        print(f"Function call result: {result}")
        return result
    else: 
        result = {"error": f"Function {func_name} not found"}
        print(result)
        return result
    
async def sts_sender(sts_ws, audio_queue):
    """Pump outbound audio chunks from Twilio up to Deepgram."""
    print("STS Sender started")
    while True:
        chunk = await audio_queue.get()
        await sts_ws.send(chunk)

async def sts_receiver(sts_ws, twilio_ws, streamsid_queue, dtmf_guard: DtmfGuard, call_logger: CallLogger):
    """Listen for Deepgram responses and forward them (text or audio) to Twilio."""
    print("sts_receiver started")
    streamsid = await streamsid_queue.get() 
    
    async for message in sts_ws:
        if type(message) is str:
            print(f"Received message: {message}")
            decoded = json.loads(message) 
            await handle_text_message(decoded, twilio_ws, sts_ws, streamsid, dtmf_guard, call_logger)
            continue
        
        raw_mulaw = message 
        media_message = {
            "event": "media",
            "streamSid": streamsid,
            "media": {
                "payload": base64.b64encode(raw_mulaw).decode("ascii"),
            }
        }
        await twilio_ws.send(json.dumps(media_message))

async def twilio_receiver(twilio_ws, audio_queue, streamsid_queue, call_logger: CallLogger):
    """Consume Twilio media events and feed inbound audio into the Deepgram queue."""
    BUFFER_SIZE = 20 * 160
    inbuffer = bytearray(b"")

    try:
        async for message in twilio_ws:
            try:
                data = json.loads(message)
                event = data["event"]
                if event == "start":
                    print("Get our streamsid")
                    start = data["start"]
                    streamsid = start["streamSid"]
                    streamsid_queue.put_nowait(streamsid)
                elif event == "connected":
                    continue
                elif event == "media":
                    media = data["media"]
                    chunk = base64.b64decode(media["payload"])
                    if media["track"] == "inbound":
                        inbuffer.extend(chunk) 
                elif event == "stop":
                    break

                while len(inbuffer) >= BUFFER_SIZE:
                    chunk = inbuffer[:BUFFER_SIZE]
                    audio_queue.put_nowait(chunk)
                    inbuffer = inbuffer[BUFFER_SIZE:]

            except:
                break
    finally:
        call_logger.save()

async def twilio_handler(twilio_ws):
    """Wire up queues and run the three cooperating coroutines for a call."""
    audio_queue = asyncio.Queue()
    streamsid_queue = asyncio.Queue()
    dtmf_guard = DtmfGuard()
    doctor_name = load_call_context()
    call_logger = CallLogger(doctor_name)

    async with sts_connect() as sts_ws:
        config_message = personalize_config(load_config())
        print("Sent config:", json.dumps(config_message, indent=2))
        await sts_ws.send(json.dumps(config_message))

        await asyncio.wait(
            [
                asyncio.ensure_future(sts_sender(sts_ws, audio_queue)),
                asyncio.ensure_future(
                    sts_receiver(sts_ws, twilio_ws, streamsid_queue, dtmf_guard, call_logger)
                ),
                asyncio.ensure_future(
                    twilio_receiver(twilio_ws, audio_queue, streamsid_queue, call_logger)
                ),
            ]
        )
        await twilio_ws.close()

async def main():
    """Expose a websocket server Twilio can stream audio to on localhost:8000."""
    await websockets.serve(twilio_handler, "localhost", 8000) 
    print("Server is running on port 8000")
    await asyncio.Future() 

if __name__ == "__main__":
    asyncio.run(main()) 
