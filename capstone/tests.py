import json

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

from capstone.models import ForecastBatch, SavedAnalysis
from web_app import FILES, SAMPLE


def payload():
    return {
        **{filename: (SAMPLE / filename).read_text(encoding="utf-8") for filename in FILES.values()},
        "window_start": "2026-11-01T00:00:00Z", "window_end": "2026-12-01T00:00:00Z",
        "analysis_name": "November sample",
    }


class PersistentSiteTests(TestCase):
    def test_forecast_preview_and_incremental_private_replay(self):
        path = "/api/forecast-lab"
        first = self.public.get(path).json()
        self.assertEqual(first["mode"], "synthetic_replay")
        self.assertEqual(first["cutoff"], 28)
        self.assertEqual(self.post(self.public, path, {"cutoff": 28}).status_code, 401)
        self.assertFalse(ForecastBatch.objects.exists())
        next_day = self.post(self.owner, path, {"cutoff": 28})
        self.assertEqual(next_day.status_code, 200)
        self.assertEqual(next_day.json()["cutoff"], 29)
        self.assertEqual(self.owner.get(path).json(), next_day.json())
        self.assertEqual(self.other.get(path).json()["cutoff"], 28)
        self.assertEqual(self.post(self.owner, path, {"cutoff": 28}).status_code, 409)
        self.assertEqual(ForecastBatch.objects.count(), 29)
        later = self.post(self.owner, path, {"cutoff": 29}).json()
        rows = {row["object_id"]: row for row in later["recommendations"]}
        before = {row["object_id"]: row for row in first["recommendations"]}
        self.assertIsNone(rows["legacy/untracked"]["review"]["forecast"])
        self.assertGreater(rows["exports/analytics"]["review"]["forecast"]["weekly_reads"][-1],
                           before["exports/analytics"]["review"]["forecast"]["weekly_reads"][-1])

    @override_settings(ARCHIVAL_PILOT_OWNER="owner", ARCHIVAL_PILOT_TOKEN="fixture-token-" * 4)
    def test_queue_publication_and_owner_access(self):
        report = {"review_only": True, "generated_at": "2026-12-01T12:00:00Z",
                  "window": {"end": "2026-12-01T00:00:00Z"}, "recommendations": []}
        route = "/api/pilot/publish"
        self.assertEqual(self.public.post(route, report, content_type="application/json").status_code, 403)
        posted = self.public.post(route, report, content_type="application/json",
                                  HTTP_X_ARCHIVAL_PILOT_TOKEN="fixture-token-" * 4)
        self.assertEqual(posted.status_code, 200)
        self.assertEqual(self.public.get("/api/pilot/queue").status_code, 404)
        self.assertEqual(self.other.get("/api/pilot/queue").status_code, 404)
        self.assertEqual(self.owner.get("/api/pilot/queue").json(), report)

    def setUp(self):
        host = {"HTTP_HOST": "localhost"}
        self.public = Client(enforce_csrf_checks=True, **host)
        self.owner = Client(enforce_csrf_checks=True, **host)
        self.other = Client(enforce_csrf_checks=True, **host)
        self.owner.force_login(get_user_model().objects.create_user("owner"))
        self.other.force_login(get_user_model().objects.create_user("other"))
        for client in (self.public, self.owner, self.other):
            self.assertEqual(client.get("/").status_code, 200)

    def post(self, client, route, data):
        return client.post(route, json.dumps(data), content_type="application/json",
                           HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)

    def test_public_sample_and_private_persistence(self):
        sample = self.post(self.public, "/api/sample", {})
        self.assertEqual(sample.status_code, 200)
        self.assertFalse(SavedAnalysis.objects.exists())
        self.assertEqual(self.post(self.public, "/api/analyze", payload()).status_code, 401)
        created = self.post(self.owner, "/api/analyze", payload())
        self.assertEqual(created.status_code, 200)
        saved = SavedAnalysis.objects.get()
        self.assertEqual(saved.result, sample.json())
        self.assertEqual(saved.name, "November sample")
        self.assertNotIn("inventory.csv", saved.result)
        route = f"/api/history/{saved.id}"
        self.assertEqual(self.owner.get(route).json()["analysis_id"], str(saved.id))
        self.assertEqual(self.owner.get("/api/history").json()["analyses"][0]["name"], saved.name)
        self.assertEqual(self.other.get("/api/history").json(), {"analyses": []})
        self.assertEqual(self.other.get(route).status_code, 404)
        self.assertEqual(self.other.delete(route, HTTP_X_CSRFTOKEN=self.other.cookies["csrftoken"].value).status_code, 404)
        self.assertEqual(self.owner.delete(route, HTTP_X_CSRFTOKEN=self.owner.cookies["csrftoken"].value).status_code, 200)
        self.assertFalse(SavedAnalysis.objects.exists())

    def test_csrf_login_and_logout(self):
        self.assertEqual(self.public.post("/api/sample").status_code, 403)
        password = "Drift-lantern-stone-846"
        registered = self.post(self.public, "/api/account/register", {
            "username": "reader", "password1": password, "password2": password,
        })
        self.assertEqual(registered.status_code, 200)
        self.assertEqual(self.public.get("/api/session").json(), {"username": "reader"})
        self.assertEqual(self.post(self.public, "/api/account/logout", {}).status_code, 200)
        self.assertIsNone(self.public.get("/api/session").json()["username"])
        self.assertEqual(self.post(self.public, "/api/account/login", {
            "username": "reader", "password": password,
        }).status_code, 200)

    def test_validation_and_database_health(self):
        broken = payload()
        broken["access-events.csv"] = broken["access-events.csv"].replace("2026-11-10", "2026-13-10")
        invalid = self.post(self.owner, "/api/analyze", broken)
        self.assertEqual(invalid.status_code, 422)
        error = invalid.json()["errors"][0]
        self.assertEqual((error["file"], error["row"]), ("access-events.csv", 2))
        self.assertFalse(SavedAnalysis.objects.exists())
        self.assertEqual(self.public.get("/healthz").json(), {"status": "ok"})

    def test_date_suggestion_requires_sign_in_and_does_not_save_analysis(self):
        files = {"inventory.csv": payload()["inventory.csv"]}
        route = "/api/suggest-window"
        self.assertEqual(self.post(self.public, route, files).status_code, 401)
        suggested = self.post(self.owner, route, files)
        self.assertEqual(suggested.status_code, 200)
        self.assertEqual(suggested.json()["suggestion"], {
            "start_date": "2026-11-01", "last_date": "2026-11-30", "source": "shared_coverage",
        })
        self.assertFalse(SavedAnalysis.objects.exists())

    def test_signup_reports_password_rules_by_field(self):
        cases = [
            ("short", "short", "password2", "12"),
            ("12345678901234", "12345678901234", "password2", "numeric"),
            ("Drift-lantern-stone-846", "Different-passphrase-927", "password2", "match"),
            ("x" * 129, "x" * 129, "password1", "128"),
        ]
        for password, confirmation, field, expected in cases:
            with self.subTest(expected=expected):
                rejected = self.post(self.public, "/api/account/register", {
                    "username": "demoreader", "password1": password, "password2": confirmation,
                })
                self.assertEqual(rejected.status_code, 400)
                self.assertIn(expected, " ".join(rejected.json()["errors"][field]))
        self.assertFalse(get_user_model().objects.filter(username="demoreader").exists())
