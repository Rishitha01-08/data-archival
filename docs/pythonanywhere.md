# Free demo on PythonAnywhere

Use the free Beginner account for reviews and conference demos. It provides one
web worker and a one-month web app expiry. Check the expiry date in the Web tab
before each event. Keep a local demo available if the hosted app is unavailable.

## Prepare the PythonAnywhere console

1. Sign up for the free Beginner plan at https://www.pythonanywhere.com/pricing/.
2. In your dashboard, open **Consoles > Bash**. Run the commands below. Replace
   `YOUR_PUBLIC_HOST` with the exact hostname shown in your PythonAnywhere
   dashboard, such as `yourname.pythonanywhere.com`. Use Python 3.12 in both
   the console environment and the Web tab.

```bash
cd "$HOME"
git clone https://github.com/Rishitha01-08/data-archival.git
cd data-archival
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-web.txt
umask 077
mkdir -p "$HOME/.archival-lab"
test -s "$HOME/.archival-lab/secret" || python -c 'import secrets; print(secrets.token_urlsafe(64))' > "$HOME/.archival-lab/secret"
export ARCHIVAL_ENV=production
export ARCHIVAL_HOSTS=YOUR_PUBLIC_HOST
export ARCHIVAL_SQLITE_PATH="$HOME/.archival-lab/archival.sqlite3"
export ARCHIVAL_SECRET_SEED="$(cat "$HOME/.archival-lab/secret")"
python manage.py migrate --noinput
python manage.py createcachetable
python benchmark_s3_replay.py
```

The SQLite file and secret are stored outside the repository. Reuse the same
secret on updates so existing login sessions remain valid. If the benchmark
runs into the console quota, generate it locally and upload just
`output/policy-benchmark/summary.csv` to the same path on PythonAnywhere.

## Configure the web app

1. Open the **Web** tab, click **Add a new web app**, then choose **Manual
   configuration** and **Python 3.12**.
2. Set **Virtualenv** to `/home/YOUR_USERNAME/data-archival/.venv`.
3. Under **Security**, turn on **Force HTTPS**. The app relies on PythonAnywhere
   to redirect HTTP to HTTPS and uses secure session and CSRF cookies.
4. Open the **WSGI configuration file** link in the **Web** tab. Replace its
   contents with the snippet below, using your username and exact public host.

```python
import os
import sys
from pathlib import Path

home = Path("/home/YOUR_USERNAME")
sys.path.insert(0, str(home / "data-archival"))
private = home / ".archival-lab"
os.environ["ARCHIVAL_ENV"] = "production"
os.environ["ARCHIVAL_HOSTS"] = "YOUR_PUBLIC_HOST"
os.environ["ARCHIVAL_SQLITE_PATH"] = str(private / "archival.sqlite3")
os.environ["ARCHIVAL_SECRET_SEED"] = (private / "secret").read_text().strip()

from capstone.wsgi import application
```

5. Save the WSGI file and click **Reload** in the **Web** tab. Open the HTTPS
   URL shown there, then check `/healthz`, the bundled sample, and Compare
   policies. Test saving and reopening a synthetic analysis. In a private
   browser window, sign in as a second account and verify that the first
   account's analysis is inaccessible.

For a later code update, open Bash, enter the repository, run `git pull`, and
rerun the console setup commands starting with virtual environment activation.
Then use **Reload** in the Web tab.

[PythonAnywhere free plan limits](https://help.pythonanywhere.com/pages/FreeAccountsFeatures) |
[Existing Django project setup](https://help.pythonanywhere.com/pages/DeployExistingDjangoProject/) |
[Force HTTPS](https://help.pythonanywhere.com/pages/ForcingHTTPS)
