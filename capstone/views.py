"""Hosted routes for the existing analysis engine and private history."""

import csv
import hashlib
import json
import hmac
from time import time

from django.contrib.auth import login, logout
from django.contrib.auth import get_user_model
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.cache import cache
from django.db import DatabaseError, connection, transaction
from django.http import FileResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from capstone.forecast_demo import END_DAY, dashboard, observed_batch
from capstone.models import ForecastBatch, PilotQueue, SavedAnalysis
from import_external import parse_timestamp
from object_forecast import HISTORY_DAYS
from web_app import ASSETS, BENCHMARK, FILES, MAX_BODY, SAMPLE, analyze, suggest_window


def response(value, status=200):
    reply = JsonResponse(value, status=status)
    reply.headers["Cache-Control"] = "no-store"
    return reply


def csrf_failure(request, reason=""):
    return response({"message": "Your session changed or expired. Reload the page and retry."}, 403)


def json_body(request):
    if request.content_type != "application/json":
        raise ValueError("Send a JSON request.")
    if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BODY:
        raise ValueError("The upload is larger than 16 MiB.")
    value = json.loads(request.body)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object.")
    return value


def rate_limited(scope, identifier, limit, seconds):
    digest = hashlib.sha256(identifier.encode("utf-8")).hexdigest()
    key = f"{scope}:{int(time()) // seconds}:{digest}"
    if cache.add(key, 1, timeout=seconds):
        return False
    try:
        return cache.incr(key) > limit
    except ValueError:
        return not cache.add(key, 1, timeout=seconds)


@require_GET
@ensure_csrf_cookie
def index(request):
    reply = asset(request, "index.html")
    reply.headers["Cache-Control"] = "no-store"
    reply.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )
    return reply


@require_GET
def asset(request, filename):
    types = {"index.html": "text/html", "app.css": "text/css", "app.js": "text/javascript"}
    return FileResponse((ASSETS / filename).open("rb"), content_type=f"{types[filename]}; charset=utf-8")


@require_GET
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        return response({"status": "database unavailable"}, 503)
    return response({"status": "ok"})


@require_GET
def session(request):
    username = request.user.get_username() if request.user.is_authenticated else None
    data = {"username": username}
    if settings.ARCHIVAL_PILOT_OWNER and username == settings.ARCHIVAL_PILOT_OWNER:
        data["pilot_access"] = True
    return response(data)


@require_http_methods(["GET", "POST"])
def forecast_lab(request):
    user = request.user
    saved = user.is_authenticated
    if request.method == "POST":
        if not saved:
            return response({"message": "Sign in to replay and save each batch."}, 401)
        try:
            expected = json_body(request)["cutoff"]
            if type(expected) is not int or not HISTORY_DAYS <= expected < END_DAY:
                raise ValueError
        except (ValueError, KeyError, TypeError, UnicodeError):
            return response({"message": "Invalid replay position."}, 400)
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=user.pk)
            latest = ForecastBatch.objects.filter(owner=user).order_by("-day").values_list("day", flat=True).first()
            cutoff = latest + 1 if latest is not None else HISTORY_DAYS
            if cutoff != expected:
                return response({"message": "The replay has moved. Refresh to see the latest batch."}, 409)
            days = range(0, cutoff + 1) if latest is None else [cutoff]
            ForecastBatch.objects.bulk_create([
                ForecastBatch(owner=user, day=day, observations=observed_batch(day)) for day in days
            ])
    batches = list(ForecastBatch.objects.filter(owner=user).order_by("day").values_list("day", "observations")) if saved else []
    if not batches:
        batches = [(day, observed_batch(day)) for day in range(HISTORY_DAYS)]
    return response(dashboard(batches, batches[-1][0] + 1, saved))


@csrf_exempt
@require_POST
def pilot_publish(request):
    token = settings.ARCHIVAL_PILOT_TOKEN
    sent = request.headers.get("X-Archival-Pilot-Token", "")
    if len(token) < 32 or not hmac.compare_digest(token.encode(), sent.encode()):
        return response({"message": "Pilot publication is unavailable."}, 403)
    owner = get_user_model().objects.filter(username=settings.ARCHIVAL_PILOT_OWNER, is_active=True).first()
    if owner is None:
        return response({"message": "Configure an active pilot owner."}, 503)
    try:
        report = json_body(request)
        if report["review_only"] is not True or not isinstance(report["recommendations"], list):
            raise ValueError("Expected a review-only queue")
        parse_timestamp(report["generated_at"])
        parse_timestamp(report["window"]["end"])
    except (ValueError, KeyError, TypeError, UnicodeError):
        return response({"message": "Invalid review queue."}, 400)
    PilotQueue.objects.update_or_create(owner=owner, defaults={"report": report})
    return response({"saved": True})


@require_GET
def pilot_queue(request):
    if not request.user.is_authenticated or request.user.get_username() != settings.ARCHIVAL_PILOT_OWNER:
        return response({"message": "Pilot queue is private."}, 404)
    queue = PilotQueue.objects.filter(owner=request.user).first()
    if queue is None:
        return response({"message": "No review queue has been published yet."}, 404)
    return response(queue.report)


@require_POST
def account(request, action):
    if action == "logout":
        logout(request)
        return response({"username": None})
    try:
        payload = json_body(request)
    except (ValueError, UnicodeError) as error:
        return response({"message": str(error)}, 400)
    handle = payload.get("username", "")
    if not isinstance(handle, str) or not 0 < len(handle.strip()) <= 150:
        message = "Enter a username of 1–150 characters."
        return response({"message": message, "errors": {"username": [message]}}, 400)
    if action == "register":
        if rate_limited("register", request.META.get("REMOTE_ADDR", ""), 10, 300):
            return response({"message": "Too many registration attempts. Try again in a few minutes."}, 429)
        for field in ("password1", "password2"):
            value = payload.get(field)
            if not isinstance(value, str) or len(value) > 128:
                message = "Enter a password of at most 128 characters."
                return response({"message": message, "errors": {field: [message]}}, 400)
        form = UserCreationForm(data=payload)
    else:
        if rate_limited("login", handle.strip().casefold(), 12, 300):
            return response({"message": "Too many sign-in attempts. Try again in a few minutes."}, 429)
        form = AuthenticationForm(request, data=payload)
    if not form.is_valid():
        errors = {field: list(messages) for field, messages in form.errors.items()}
        return response({"message": "Check the highlighted fields.", "errors": errors}, 400)
    user = form.save() if action == "register" else form.get_user()
    login(request, user)
    return response({"username": user.get_username()})


@require_POST
def sample(request):
    payload = {filename: (SAMPLE / filename).read_text(encoding="utf-8-sig") for filename in FILES.values()}
    payload.update(window_start="2026-11-01T00:00:00Z", window_end="2026-12-01T00:00:00Z")
    status, result = analyze(payload)
    return response(result, status)


@require_POST
def window_suggestion(request):
    if not request.user.is_authenticated:
        return response({"message": "Sign in to upload your CSV files."}, 401)
    try:
        payload = json_body(request)
    except (ValueError, UnicodeError) as error:
        return response({"message": str(error)}, 400)
    return response({"suggestion": suggest_window(payload)})


@require_POST
def upload(request):
    if not request.user.is_authenticated:
        return response({"message": "Sign in to analyze your own CSV files."}, 401)
    if rate_limited("upload", str(request.user.pk), 20, 300):
        return response({"message": "Too many uploads. Try again in a few minutes."}, 429)
    try:
        payload = json_body(request)
        title = payload.get("analysis_name", "")
        if not isinstance(title, str) or len(title.strip()) > 100:
            raise ValueError("Analysis names must be at most 100 characters.")
    except (ValueError, UnicodeError) as error:
        return response({"message": str(error)}, 400)
    status, result = analyze(payload)
    if status == 200:
        saved = SavedAnalysis.objects.create(
            owner=request.user,
            name=title.strip() or f"Analysis {result['window']['start'][:10]}",
            result=result,
        )
        result = {**result, "analysis_id": str(saved.id)}
    return response(result, status)


@require_GET
def history(request):
    if not request.user.is_authenticated:
        return response({"message": "Sign in to view your saved analyses."}, 401)
    rows = SavedAnalysis.objects.filter(owner=request.user).values("id", "name", "created_at")
    return response({"analyses": list(rows)})


@require_http_methods(["GET", "DELETE"])
def saved_analysis(request, analysis_id):
    if not request.user.is_authenticated:
        return response({"message": "Sign in to view saved analyses."}, 401)
    saved = SavedAnalysis.objects.filter(owner=request.user, pk=analysis_id).first()
    if saved is None:
        return response({"message": "Analysis not found."}, 404)
    if request.method == "DELETE":
        saved.delete()
        return response({"deleted": True})
    return response({**saved.result, "analysis_id": str(saved.id)})


@require_GET
def benchmark(request):
    try:
        with BENCHMARK.open(newline="", encoding="utf-8") as source:
            rows = [row for row in csv.DictReader(source) if row["scenario"] != "all"]
    except FileNotFoundError:
        return response({"message": "Generate the synthetic benchmark using the README command."}, 404)
    return response({"rows": rows})
