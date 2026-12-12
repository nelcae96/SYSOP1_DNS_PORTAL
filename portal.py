import csv
import ipaddress
import json
from dataclasses import dataclass
from ipaddress import IPv4Address
import logging
import os
import re
import time
from collections import deque
from threading import Lock
from pathlib import Path
from urllib.parse import quote

import requests
from flask import Flask, flash, get_flashed_messages, redirect, render_template, request, url_for

config_path = Path('/etc/sysop1-dns/config.json')
if config_path.exists():
    for key, value in json.loads(config_path.read_text()).items():
        os.environ.setdefault(key, value)

STUDENTS = Path(__file__).resolve().with_name('students.csv')
mutation_lock = Lock()
rate_lock = Lock()
attempts = deque()
IAM = re.compile(r'[a-z-]{5}[0-9]{3}')
LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
MAIN = re.compile(rf'[a-z0-9][a-z0-9-]*-({IAM.pattern})')
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')

DOMAIN_ERROR = 'Invalid domain name. Your domain name must follow the pattern domainname-<iam>.extension (e.g. www.luxembourg-bruli123.lu). Replace <iam> with your own IAM.'
IAM_ERROR = 'Invalid IAM. Make sure you have entered your own IAM correctly in the domain name.'
IP_ERROR = 'Invalid IPv4 address. Please enter the IPv4 address of your Apache web server.'
ASSIGNMENT_ERROR = 'The IP address does not match your assigned web server. Please verify your web server\'s IP address.'
DUPLICATE_ERROR = 'This domain name is already registered.'
CONFLICT_ERROR = 'This domain name is already registered with a different IP address. Please contact your teacher.'
EMPTY_ERROR = 'Please enter a domain name and an IP address.'
RATE_ERROR = 'Too many requests. Please wait a moment before trying again.'
SERVER_ERROR = 'DNS registration failed. Please contact your teacher.'
SUCCESS = 'DNS entry successfully registered.'
SUCCESS_DETAIL = 'You can now use your domain name to access your web server, provided Apache is configured correctly.'

class Rejected(Exception):
    def __init__(self, message, *fields):
        super().__init__(message)
        self.fields = fields
class BackendError(Exception): pass
class PiHoleHTTPError(BackendError):
    def __init__(self, status, method, path):
        self.status = status
        super().__init__(f'Pi-hole HTTP {status} ({method} {path.split("/")[1]})')
class AuthenticationError(BackendError): pass

def parse(domain, ip):
    domain = domain.strip().lower()
    labels = domain.split('.')
    if len(domain) > 253 or len(labels) < 2 or not all(LABEL.fullmatch(x) for x in labels):
        raise Rejected(DOMAIN_ERROR, 'domain')
    m = MAIN.fullmatch(labels[-2])
    if not m or not re.fullmatch(r'[a-z][a-z0-9-]*', labels[-1]):
        raise Rejected(DOMAIN_ERROR, 'domain')
    return domain, ipv4(ip), m[1]

def ipv4(value):
    try: return str(ipaddress.IPv4Address(value.strip()))
    except ValueError: raise Rejected(IP_ERROR, 'ip') from None

@dataclass(frozen=True)
class Student:
    iam: str
    start: IPv4Address
    end: IPv4Address

    def contains(self, ip):
        return self.start <= IPv4Address(ip) <= self.end

    def validate(self, domain, ip):
        domain, ip, iam = parse(domain, ip)
        if iam != self.iam:
            raise Rejected(IAM_ERROR, 'domain')
        if not self.contains(ip):
            raise Rejected(ASSIGNMENT_ERROR, 'ip')
        return domain, ip

    def entries(self, hosts):
        entries = {}
        for record in hosts:
            parts = record.split()
            if len(parts) != 2:
                continue
            ip, domain = parts
            try:
                entries[record] = self.validate(domain.removesuffix('.'), ip)
            except Rejected:
                continue
        return entries


def student_assignments():
    students = {}
    try:
        with STUDENTS.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f, strict=True)
            legacy = reader.fieldnames == ['iam', 'ip_address']
            if not legacy and reader.fieldnames != ['iam', 'ip_start', 'ip_end']:
                raise ValueError('Expected iam,ip_start,ip_end header')
            for row in reader:
                iam = row['iam'].strip().lower()
                if not IAM.fullmatch(iam) or iam in students or None in row:
                    raise ValueError('Invalid or duplicate student assignment')
                start = IPv4Address(row['ip_address' if legacy else 'ip_start'].strip())
                end = start if legacy else IPv4Address(row['ip_end'].strip())
                if end < start:
                    raise ValueError('Reversed IP range')
                students[iam] = Student(iam, start, end)
        ordered = sorted(students.values(), key=lambda student: student.start)
        for previous, current in zip(ordered, ordered[1:]):
            if previous.end >= current.start:
                raise ValueError('Overlapping IP ranges')
    except (OSError, ValueError, AttributeError, csv.Error) as e:
        raise BackendError('Invalid student CSV') from e
    return ordered


def identify(client):
    try:
        address = IPv4Address(client)
    except ValueError:
        return None
    return next((student for student in student_assignments() if student.contains(address)), None)


class PiHole:
    def __init__(self, password=None):
        self.password = os.environ.get("PIHOLE_PASSWORD", "") if password is None else password
        self.base = 'http://127.0.0.1/api'
        self.http = requests.Session(); self.http.trust_env = False
    def call(self, method, path, **kwargs):
        try:
            r = self.http.request(method, self.base+path, timeout=(3,8), allow_redirects=False, **kwargs)
            if not 200 <= r.status_code < 300: raise PiHoleHTTPError(r.status_code, method, path)
            return r.json() if r.content else None
        except (requests.RequestException, ValueError) as e: raise BackendError('Pi-hole request failed') from e
    def __enter__(self):
        try:
            try:
                if self.password:
                    data = self.call('POST', '/auth', json={'password': self.password})
                else:
                    data = self.call('GET', '/auth')
            except PiHoleHTTPError as e:
                if e.status == 401:
                    raise AuthenticationError('Pi-hole rejected the password') from None
                raise
            session = data['session']
            if not session['valid']:
                raise AuthenticationError('Pi-hole rejected the password')
            # Pi-hole reports a valid, non-expiring session without a SID when auth is off.
            if not self.password and session['sid'] is None and session.get('validity') == -1:
                return self
            if not session['sid']:
                raise BackendError('Pi-hole did not return a session ID')
            self.http.headers['X-FTL-SID'] = session['sid']
            return self
        except Exception:
            self.http.close(); raise
    def __exit__(self,*args):
        try:
            if 'X-FTL-SID' in self.http.headers:
                self.call('DELETE', '/auth')
        except BackendError: logging.warning('Pi-hole session logout failed')
        finally: self.http.close()
    def config(self, key):
        data = self.call('GET','/config/dns/'+key)
        values = data['config']['dns'][key]
        if not isinstance(values,list) or not all(isinstance(x,str) for x in values): raise BackendError('Unexpected Pi-hole response')
        return values
    def hosts(self): return self.config('hosts')
    def add(self, entry):
        self.call('PUT', '/config/dns/hosts/' + quote(entry, safe=''))

    def remove(self, entry):
        self.call('DELETE', '/config/dns/hosts/' + quote(entry, safe=''))


def check_conflicts(api, hosts, domain, ip, original):
    duplicate = False
    for record in hosts:
        if record == original:
            continue
        parts = record.split()
        if domain in [name.rstrip('.').lower() for name in parts[1:]]:
            if parts[0] != ip:
                raise Rejected(CONFLICT_ERROR, 'domain')
            duplicate = True
    if duplicate or any(alias.split(',')[0].strip().rstrip('.').lower() == domain
                        for alias in api.config('cnameRecords')):
        raise Rejected(DUPLICATE_ERROR, 'domain')


def change(api, hosts, student, domain, ip, original):
    missing = [name for name, value in (('domain', domain), ('ip', ip)) if not value.strip()]
    if missing:
        raise Rejected(EMPTY_ERROR, *missing)
    domain, ip = student.validate(domain, ip)
    check_conflicts(api, hosts, domain, ip, original)
    replacement = f'{ip} {domain}'
    if original == replacement:
        return

    if not original:
        api.add(replacement)
        if replacement not in api.hosts():
            raise BackendError('DNS record not confirmed')
        return

    # Keep the original until the replacement has been confirmed.
    try:
        api.add(replacement)
    except PiHoleHTTPError:
        # A rejected PUT may belong to a concurrent teacher change.
        raise
    except BackendError:
        rollback_edit(api, original, replacement)
        raise

    try:
        if replacement not in api.hosts():
            raise BackendError('Replacement not confirmed')
        api.remove(original)
        updated = api.hosts()
        if original in updated or replacement not in updated:
            raise BackendError('Edit not confirmed')
    except BackendError:
        if rollback_edit(api, original, replacement):
            raise


def rollback_edit(api, original, replacement):
    """Return False if a lost response hid a successful edit."""
    for attempt in range(3):
        try:
            current = api.hosts()
            if original not in current:
                if replacement in current:
                    return False
                raise BackendError('Neither DNS record found')
            if replacement in current:
                api.remove(replacement)
                if replacement in api.hosts():
                    raise BackendError('Rollback not confirmed')
            return True
        except BackendError:
            if attempt == 2:
                logging.exception('Unable to verify DNS edit recovery')
                raise
            time.sleep(0.25)


def audit(client, domain, ip, result):
    logging.info('%s', json.dumps({'client':client,'domain':domain[:253], 'ip':ip[:64], 'result':result}))


def allowed(client):
    now = time.monotonic()
    with rate_lock:
        while attempts and attempts[0][0] <= now - 60:
            attempts.popleft()
        if len(attempts) >= 120 or sum(c == client for _, c in attempts) >= 10:
            return False
        attempts.append((now, client))
        return True

app = Flask(__name__)
# The single Gunicorn worker signs one-time feedback for the redirect after a write.
app.config.update(MAX_CONTENT_LENGTH=4096, SECRET_KEY=os.urandom(32),
                  SESSION_COOKIE_NAME='sysop1_feedback', SESSION_COOKIE_SAMESITE='Lax')


@app.after_request
def headers(response):
    response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Content-Security-Policy':"default-src 'none'; style-src 'self'; script-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",'Referrer-Policy':'same-origin'})
    return response

@app.route('/', methods=['GET', 'POST'])
def index():
    client = request.remote_addr or 'unknown'
    try:
        student = identify(client)
    except BackendError:
        logging.exception('Cannot load assignments')
        return render_template('index.html', blocked=SERVER_ERROR), 503
    if student is None:
        return render_template('index.html', blocked=(
            'Open the DNS portal from a machine using one of your assigned IP addresses.')), 403

    form = request.form
    action = form.get('action', 'register')
    domain, ip = form.get('domain', ''), form.get('ip', '')
    original = form.get('original', '')
    mode = 'edit' if action == 'save' else 'register'
    message, kind, status = '', '', 200
    fields = ()
    entries = {}
    post = request.method == 'POST'
    try:
        if post:
            if request.headers.get('Sec-Fetch-Site') in ('cross-site', 'same-site'):
                raise Rejected('Invalid request.')
            if request.origin and request.origin != request.host_url.rstrip('/'):
                raise Rejected('Invalid request.')
            if action not in ('edit', 'confirm') and not allowed(client):
                return render_template('index.html', domain=domain, ip=ip, mode=mode, original=original,
                                       message=RATE_ERROR, kind='error', entries={}), 429
        # The service runs one worker. Keep the read/check/write sequence together.
        with mutation_lock, PiHole() as api:
            hosts = api.hosts()
            entries = student.entries(hosts)
            if post:
                if action not in ('register', 'edit', 'save', 'confirm', 'delete'):
                    raise Rejected('Invalid request.')
                if action != 'register':
                    if original not in entries:
                        mode = 'register'
                        raise Rejected('This DNS entry is no longer available. Refresh the page.')
                    mode = 'edit' if action in ('edit', 'save') else 'confirm'
                else:
                    original = ''
                if action in ('edit', 'confirm'):
                    domain, ip = entries[original]
                else:
                    if action == 'delete':
                        domain, ip = entries[original]
                        api.remove(original)
                        hosts = api.hosts()
                        if original in hosts:
                            raise BackendError('Deletion not confirmed')
                        message = 'DNS entry successfully deleted.'
                    else:
                        change(api, hosts, student, domain, ip, original)
                        message = SUCCESS if action == 'register' else 'DNS entry successfully updated.'
                    audit(client, domain, ip, message)
                    flash(message)
                    return redirect(url_for('index'), code=303)
            else:
                messages = get_flashed_messages()
                if messages:
                    message, kind = messages[-1], 'success'
    except Rejected as e:
        message, kind, status, fields = str(e), 'error', 400, e.fields
    except Exception:
        logging.exception('DNS operation failed')
        message = SERVER_ERROR if action == 'register' else 'DNS operation failed. Refresh the page to check your entries.'
        kind, status = 'error', 503
        entries = {}
        if mode == 'confirm':
            mode, domain, ip = 'register', '', ''
        if not post:
            return render_template('index.html', blocked=message), status
    if post:
        audit(client, form.get('domain', '') or original, form.get('ip', ''), message or action)
    return render_template('index.html', message=message, kind=kind, mode=mode,
                           original=original, entries=entries, domain=domain, ip=ip,
                           fields=fields, success_detail=SUCCESS_DETAIL if message == SUCCESS else ''), status
