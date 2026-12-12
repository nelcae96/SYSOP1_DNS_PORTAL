#!/bin/bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run with sudo'; exit 1; }
cd -- "$(dirname -- "$0")"
if [[ $(pwd -P) != /opt/sysop1-dns ]]; then
  echo 'Place the project in /opt/sysop1-dns, then run: cd /opt/sysop1-dns && sudo bash install.sh' >&2
  exit 1
fi
apt-get update
apt-get install -y python3-venv
id sysopdns >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin sysopdns
# Run directly from the installed project directory, without a second code or CSV copy.
chown root:root /opt/sysop1-dns portal.py requirements.txt install.sh uninstall.sh sysop1-dns.service
chmod 755 /opt/sysop1-dns
chmod 644 portal.py requirements.txt install.sh uninstall.sh sysop1-dns.service
chown -R root:root templates static
chmod 755 templates static
chmod 644 templates/index.html static/style.css static/form.js
rm -f static/bootstrap.min.css static/BOOTSTRAP-LICENSE.txt
python3 -m venv /opt/sysop1-dns/venv
/opt/sysop1-dns/venv/bin/pip install -r /opt/sysop1-dns/requirements.txt
install -d -o root -g sysopdns -m 750 /etc/sysop1-dns
# Validate the stored or newly entered password before saving it.
/opt/sysop1-dns/venv/bin/python - <<'PY'
import getpass
import json
import os
import sys
import tempfile
import time
import warnings
from pathlib import Path

try:
    from portal import PiHole, AuthenticationError, BackendError, PiHoleHTTPError
except Exception:
    sys.exit('Unable to load the portal configuration. Check /etc/sysop1-dns/config.json and rerun install.sh.')

path = Path('/etc/sysop1-dns/config.json')
try:
    password = json.loads(path.read_text())['PIHOLE_PASSWORD'] if path.exists() else None
    if password is not None and not isinstance(password, str):
        raise ValueError('Invalid password configuration')
except (OSError, ValueError, KeyError, TypeError):
    sys.exit('Unable to read the stored Pi-hole password. Check /etc/sysop1-dns/config.json and rerun install.sh.')

stored = password is not None
# Check for passwordless access before prompting on a new installation.
if not stored:
    password = ''
while True:
    if password is None:
        print('Enter the password you normally use to log into the Pi-hole web interface.', flush=True)
        print('Press Enter if no password is set. Input is hidden while typing.', flush=True)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                password = getpass.getpass('Pi-hole web interface password: ')
        except (KeyboardInterrupt, EOFError, getpass.GetPassWarning):
            sys.exit('\nInstallation cancelled. Run install.sh again to continue.')
    try:
        with PiHole(password=password) as p:
            p.hosts()
            p.config('cnameRecords')
    except AuthenticationError:
        if password == '':
            stored = False
            password = None
            continue
        if stored:
            print('The saved Pi-hole password was rejected. Please enter it again.', file=sys.stderr)
        else:
            print('Incorrect Pi-hole password. Please try again.', file=sys.stderr)
        stored = False
        password = None
        try:
            time.sleep(2)  # Avoid the short cooldown after a failed Pi-hole login.
        except KeyboardInterrupt:
            sys.exit('\nInstallation cancelled. Run install.sh again to continue.')
        continue
    except PiHoleHTTPError as e:
        if e.status == 429:
            sys.exit('Pi-hole temporarily limits authentication requests. Wait briefly, then rerun install.sh.')
        sys.exit(f'Pi-hole API check failed (HTTP {e.status}). Check Pi-hole and rerun install.sh.')
    except (BackendError, KeyError, TypeError, ValueError):
        sys.exit('Could not complete the Pi-hole API check. Check that Pi-hole v6 is running on this server, then rerun install.sh.')
    except KeyboardInterrupt:
        sys.exit('\nInstallation cancelled. Run install.sh again to continue.')
    break

if not stored:
    # Write atomically, with restrictive permissions, only after successful validation.
    fd, temporary = tempfile.mkstemp(prefix='.config-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump({'PIHOLE_PASSWORD': password}, f)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
print('Pi-hole password accepted. API check passed.' if password else 'Pi-hole API check passed without a password.')
PY
chown root:sysopdns /etc/sysop1-dns /etc/sysop1-dns/config.json
chmod 750 /etc/sysop1-dns
chmod 640 /etc/sysop1-dns/config.json
install -m 644 sysop1-dns.service /etc/systemd/system/sysop1-dns.service
if [[ ! -f /opt/sysop1-dns/students.csv ]]; then
  if [[ -f /etc/sysop1-dns/students.csv ]]; then
    install -o root -g sysopdns -m 640 /etc/sysop1-dns/students.csv /opt/sysop1-dns/students.csv
    echo 'Existing student assignments migrated from /etc/sysop1-dns/students.csv (old file retained as backup).'
  else
    printf 'iam,ip_start,ip_end\n' > /opt/sysop1-dns/students.csv
  fi
fi
chown root:sysopdns /opt/sysop1-dns/students.csv
chmod 640 /opt/sysop1-dns/students.csv
cd /opt/sysop1-dns
runuser -u sysopdns -- /opt/sysop1-dns/venv/bin/python - <<'PY_CHECK'
import sys
try:
    from portal import student_assignments
    student_assignments()
except Exception:
    sys.exit('Unable to read the portal configuration or student CSV. Check file permissions and students.csv.')
PY_CHECK
systemctl daemon-reload
systemctl enable --now sysop1-dns
systemctl restart sysop1-dns
echo 'Student assignments: /opt/sysop1-dns/students.csv'
echo 'Edit with: sudo nano /opt/sysop1-dns/students.csv'
echo 'Student portal: http://<server-ip>:8080/'
