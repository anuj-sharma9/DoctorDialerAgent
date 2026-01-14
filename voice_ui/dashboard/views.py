from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from dialer import ensure_e164

from . import command_runner, log_reader, process_manager

MOCK_CLINICS = [
    {"name": "Test Clinic", "phone": "+1 (555) 010-0001", "status": "Unknown", "notes": "Awaiting call"},
    {"name": "Sample Pediatrics", "phone": "+1 (555) 010-0002", "status": "YES", "notes": "Taking new patients"},
]

MOCK_LOGS = [
    "[12:01:02] Start server button pressed.",
    "[12:01:05] Received message: FunctionCallRequest (add_clinic).",
    "[12:01:06] Function call result: {'status': 'YES'}",
]


def dashboard(request):
    """Landing page with controls for server, single call, CSV upload, and clinic table."""
    return render(
        request,
        "dashboard/index.html",
        {
            "call_logs": log_reader.latest_dialer_logs() or MOCK_LOGS,
        },
    )


def clinics(request):
    """Dedicated page for reviewing clinic records."""
    return render(
        request,
        "dashboard/clinics.html",
        {
            "clinics": log_reader.fetch_clinics() or MOCK_CLINICS,
        },
    )


@require_http_methods(["POST"])
def start_server(request):
    ok, info = process_manager.ensure_stack_running()
    if ok:
        messages.success(request, info)
    else:
        messages.error(request, info)
    print(f"[UI] Start server button pressed → {info}")
    return redirect(reverse("dashboard:home"))


@require_http_methods(["POST"])
def call_single(request):
    doctor = request.POST.get("doctor_name", "").strip() or "doctor's office"
    phone = request.POST.get("phone_number", "").strip()
    try:
        normalized_phone = ensure_e164(phone)
    except ValueError as exc:
        messages.error(request, f"Invalid phone number: {exc}")
        return redirect(reverse("dashboard:home"))

    pid = command_runner.enqueue_single_call(normalized_phone, doctor)
    messages.success(request, f"Dialer started for {doctor} ({normalized_phone}). PID {pid}.")
    print(f"[UI] Single call submitted: doctor={doctor}, phone={normalized_phone}, pid={pid}")
    return redirect(reverse("dashboard:home"))


@require_http_methods(["POST"])
def upload_csv(request):
    csv_file = request.FILES.get("clinic_csv")
    delay_raw = request.POST.get("delay_seconds", "0")
    try:
        delay_seconds = max(0.0, float(delay_raw))
    except ValueError:
        messages.error(request, "Delay must be a number.")
        return redirect(reverse("dashboard:home"))

    if not csv_file:
        messages.error(request, "Please choose a CSV file before uploading.")
        return redirect(reverse("dashboard:home"))

    try:
        temp_dir = settings.BASE_DIR / "uploads"
        temp_dir.mkdir(exist_ok=True)
        temp_path = temp_dir / f"clinics_{timezone.now().strftime('%Y%m%d_%H%M%S')}.csv"
        with temp_path.open("wb") as dest:
            for chunk in csv_file.chunks():
                dest.write(chunk)
    except Exception as exc:
        messages.error(request, f"Failed to store CSV: {exc}")
        return redirect(reverse("dashboard:home"))

    pid = command_runner.enqueue_csv_call(temp_path, delay_seconds)
    messages.success(
        request,
        f"CSV campaign started ({csv_file.name}) with {delay_seconds}s delay. PID {pid}.",
    )
    print(
        f"[UI] CSV uploaded: name={csv_file.name}, saved={temp_path}, delay={delay_seconds}, pid={pid}"
    )
    return redirect(reverse("dashboard:home"))


@require_http_methods(["POST"])
def refresh_clinics(request):
    messages.info(request, "Refresh clinics requested (stub).")
    print("[UI] Refresh clinics table requested")
    referer = request.META.get("HTTP_REFERER", "")
    target = "dashboard:clinics" if referer.endswith("/clinics/") else "dashboard:home"
    return redirect(reverse(target))


@require_http_methods(["POST"])
def refresh_logs(request):
    log_type = request.POST.get("log_type", "dialer")
    if log_type == "voice":
        messages.info(request, "Refreshing AI bot logs.")
    else:
        messages.info(request, "Refreshing call logs.")
    return redirect(reverse("dashboard:home"))


@require_http_methods(["POST"])
def delete_clinic(request):
    phone = request.POST.get("phone", "").strip()
    if not phone:
        messages.error(request, "Missing clinic phone number.")
        return redirect(reverse("dashboard:clinics"))

    if log_reader.delete_clinic(phone):
        messages.success(request, f"Deleted clinic record {phone}.")
    else:
        messages.error(request, f"Unable to delete clinic record {phone}.")
    return redirect(reverse("dashboard:clinics"))
