import csv
import ipaddress
import json
import logging
import os
import re
import time
from collections import deque
from threading import Lock
from pathlib import Path
from urllib.parse import quote

import requests
from flask import Flask, request, render_template

config_path = Path('/etc/sysop1-dns/config.json')
if config_path.exists():
    for key, value in json.loads(config_path.read_text()).items():
        os.environ.setdefault(key, value)

STUDENTS = Path(__file__).resolve().with_name('students.csv')
mutation_lock = Lock()
rate_lock = Lock()
attempts = deque()
IAM = re.compile(r'[a-z]{5}[0-9]{3}')
LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
MAIN = re.compile(r'[a-z0-9][a-z0-9-]*-([a-z]{5}[0-9]{3})')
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

def student_assignments():
    assignments = {}
    used_ips = set()
    try:
        with STUDENTS.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != ['iam', 'ip_address']:
                raise ValueError('Expected iam,ip_address header')
            for row in reader:
                iam = row['iam'].strip().lower()
                ip = ipv4(row['ip_address'])
                if not IAM.fullmatch(iam) or iam in assignments or ip in used_ips or None in row:
                    raise ValueError('Invalid or duplicate student assignment')
                assignments[iam] = ip
                used_ips.add(ip)
    except (OSError, ValueError, Rejected, AttributeError, csv.Error) as e:
        raise BackendError('Invalid student CSV') from e
    return assignments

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
                data = self.call('POST', '/auth', json={'password': self.password})
            except PiHoleHTTPError as e:
                if e.status == 401:
                    raise AuthenticationError('Pi-hole rejected the password') from None
                raise
            session = data['session']
            if not session['valid']:
                raise AuthenticationError('Pi-hole rejected the password')
            if not session['sid']:
                raise BackendError('Pi-hole did not return a session ID')
            self.http.headers['X-FTL-SID'] = session['sid']
            return self
        except Exception:
            self.http.close(); raise
    def __exit__(self,*args):
        try: self.call('DELETE','/auth')
        except BackendError: logging.warning('Pi-hole session logout failed')
        finally: self.http.close()
    def config(self, key):
        data = self.call('GET','/config/dns/'+key)
        values = data['config']['dns'][key]
        if not isinstance(values,list) or not all(isinstance(x,str) for x in values): raise BackendError('Unexpected Pi-hole response')
        return values
    def hosts(self): return self.config('hosts')
    def conflicts(self, domain):
        return [s for s in self.hosts() if domain in [x.rstrip('.').lower() for x in s.split()[1:]]] + [s for s in self.config('cnameRecords') if s.split(',')[0].strip().rstrip('.').lower()==domain]
    def add(self, entry): self.call('PUT','/config/dns/hosts/'+quote(entry,safe=''))

def register(domain, ip):
    domain, ip, iam = parse(domain, ip)
    # One Gunicorn worker; serialize portal writes across its threads.
    with mutation_lock:
        assigned = student_assignments().get(iam)
        if assigned is None:
            raise Rejected(IAM_ERROR, 'domain')
        if assigned != ip:
            raise Rejected(ASSIGNMENT_ERROR, 'ip')
        with PiHole() as p:
            conflicts = p.conflicts(domain)
            if conflicts:
                # Host entries begin with an IP; CNAME entries do not.
                for record in conflicts:
                    parts = record.split()
                    if len(parts) < 2:
                        continue
                    try:
                        existing_ip = ipaddress.ip_address(parts[0])
                    except ValueError:
                        continue
                    if str(existing_ip) != ip:
                        raise Rejected(CONFLICT_ERROR, 'domain')
                raise Rejected(DUPLICATE_ERROR, 'domain')
            p.add(f'{ip} {domain}')
            if f'{ip} {domain}' not in p.hosts():
                raise BackendError('DNS record not confirmed')
    return SUCCESS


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
app.config['MAX_CONTENT_LENGTH']=4096


@app.after_request
def headers(response):
    response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Content-Security-Policy':"default-src 'none'; style-src 'self'; script-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",'Referrer-Policy':'no-referrer'})
    return response

@app.route('/', methods=['GET', 'POST'])
def index():
    message, kind, status = '', '', 200
    domain, ip = '', ''
    fields = ()
    if request.method == 'POST':
        domain = request.form.get('domain', '')
        ip = request.form.get('ip', '')
        client = request.remote_addr or 'unknown'
        try:
            if request.headers.get('Sec-Fetch-Site') in ('cross-site', 'same-site'):
                raise Rejected('Invalid request.')
            if not allowed(client):
                logging.warning('Rate limit: %s', client)
                message, kind, status = RATE_ERROR, 'error', 429
            else:
                missing = tuple(name for name, value in (('domain', domain), ('ip', ip)) if not value.strip())
                if missing:
                    raise Rejected(EMPTY_ERROR, *missing)
                message = register(domain, ip)
                kind = 'success'
        except Rejected as e:
            message, kind, status, fields = str(e), 'error', 400, e.fields
        except Exception:
            logging.exception('Registration failed')
            message, kind, status = SERVER_ERROR, 'error', 503
        try:
            audit(client, domain, ip, message)
        except Exception:
            logging.exception('Audit failed')
        if kind == 'success':
            domain, ip = '', ''
    return render_template('index.html', message=message, kind=kind,
                           domain=domain, ip=ip, fields=fields,
                           success_detail=SUCCESS_DETAIL), status
