import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import portal

class PiHoleAuthTests(unittest.TestCase):
    def test_passwordless(self):
        api = portal.PiHole(password='')
        session = dict(valid=True, sid=None, validity=-1)
        with patch.object(api, 'call', return_value={'session': session}) as call:
            with api:
                self.assertNotIn('X-FTL-SID', api.http.headers)
            call.assert_called_once_with('GET', '/auth')

    def test_password_required(self):
        api = portal.PiHole(password='')
        with patch.object(api, 'call', side_effect=portal.PiHoleHTTPError(401, 'GET', '/auth')):
            with self.assertRaises(portal.AuthenticationError):
                with api:
                    self.fail('Protected API accepted an empty password')

    def test_password_session(self):
        api = portal.PiHole(password='example')
        with patch.object(api, 'call', return_value={'session': dict(valid=True, sid='test')}) as call:
            with api:
                call.assert_called_once_with('POST', '/auth', json={'password': 'example'})
                self.assertEqual(api.http.headers['X-FTL-SID'], 'test')
            call.assert_called_with('DELETE', '/auth')


class LayoutTests(unittest.TestCase):
    def test_csv_beside_portal(self):
        self.assertEqual(portal.STUDENTS, Path(portal.__file__).resolve().with_name("students.csv"))

class FakePi:
    entries=[]
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def hosts(self): return self.entries[:]
    def config(self, key): return self.aliases
    def remove(self, record): self.entries.remove(record)
    def add(self,r): self.entries.append(r)

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.csv=Path(self.tmp.name)/'students.csv'; self.csv.write_text('iam,ip_address\nabcde123,192.168.10.21\n')
        self.patch=patch.object(portal,'STUDENTS',self.csv);self.patch.start();self.addCleanup(self.patch.stop)
        portal.attempts.clear()
        FakePi.entries=[]
        FakePi.aliases=[]
        self.client = portal.app.test_client()
        self.client.environ_base['REMOTE_ADDR'] = '192.168.10.21'
        self.api=patch.object(portal,'PiHole',FakePi);self.api.start();self.addCleanup(self.api.stop)
    def register(self, domain, ip):
        student = portal.identify(self.client.environ_base['REMOTE_ADDR'])
        portal.change(FakePi(), FakePi.entries, student, domain, ip, '')

    def test_valid(self):
        for d in ('steam-abcde123.com','www.contact.luxembourg-abcde123.lu','a-abcde123.net'):
            self.register(d,'192.168.10.21')
        self.assertEqual(len(FakePi.entries),3)
    def test_invalid(self):
        for d in ('steam.com','steam-abcde12.com','steam-abcde1234.com','x-abcde123..lu','*.x-abcde123.lu','x-abcde123.lu.evil','x-abcde123.lu/hi'):
            with self.assertRaises(portal.Rejected):self.register(d,'192.168.10.21')
        with self.assertRaises(portal.Rejected):self.register('x-abcde123.lu','192.168.10.22')
        with self.assertRaises(portal.Rejected):self.register('x-zzzzz123.lu','192.168.10.21')
    def test_conflict(self):
        FakePi.entries=['192.168.10.99 x-abcde123.lu']
        with self.assertRaises(portal.Rejected):self.register('x-abcde123.lu','192.168.10.21')
    def test_gui_deletion_allows_reregistration(self):
        self.register('x-abcde123.lu','192.168.10.21')
        FakePi.entries.clear()
        self.register('x-abcde123.lu','192.168.10.21')
        self.assertEqual(len(FakePi.entries),1)
    def test_csv_changes_apply_immediately(self):
        self.csv.write_text('iam,ip_address\nabcde123,192.168.10.25\n')
        self.assertEqual(self.client.get('/').status_code, 403)
        self.client.environ_base['REMOTE_ADDR'] = '192.168.10.25'
        self.register('x-abcde123.lu','192.168.10.25')
    def test_frontend_assets(self):
        c = self.client
        page = c.get('/')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'/static/style.css', page.data)
        self.assertIn(b'/static/form.js', page.data)
        self.assertNotIn(b'bootstrap', page.data)
        self.assertIn("style-src 'self'", page.headers['Content-Security-Policy'])
        self.assertIn("script-src 'self'", page.headers['Content-Security-Policy'])
        self.assertNotIn(b'placeholder=', page.data)
        self.assertNotIn(b'bruli123', page.data)
        self.assertNotIn(b'aria-invalid=', page.data)
        self.assertEqual(page.data.count(b'value=""'), 2)
        for path in ('/static/style.css', '/static/form.js'):
            asset = c.get(path)
            self.addCleanup(asset.close)
            self.assertEqual(asset.status_code, 200)

    def check_error(self, domain, ip, message, field=None, status=400):
        from html import escape
        page = self.client.post('/', data={'domain':domain, 'ip':ip})
        self.assertEqual(page.status_code, status)
        self.assertIn(b'class="feedback error"', page.data)
        self.assertIn(message.replace('&', '&amp;').replace('<','&lt;').replace('>','&gt;').replace("'",'&#39;').encode(), page.data)
        for name, value in (('domain',domain), ('ip',ip)):
            self.assertIn(f'name="{name}" value="{escape(value, quote=True).replace("&#x27;", "&#39;").replace("&quot;", "&#34;")}"'.encode(), page.data)
        self.assertEqual(page.data.count(b'aria-invalid="true"'), int(field is not None))
        if field:
            self.assertRegex(page.get_data(as_text=True), rf'name="{field}"[^>]*aria-invalid="true"')

    def test_validation_feedback(self):
        self.check_error('wrong', '192.168.10.21', portal.DOMAIN_ERROR, 'domain')
        self.check_error('x-zzzzz123.lu', '192.168.10.21', portal.IAM_ERROR, 'domain')
        self.check_error('x-abcde123.lu', 'not-an-ip', portal.IP_ERROR, 'ip')
        self.check_error('x-abcde123.lu', '192.168.10.22', portal.ASSIGNMENT_ERROR, 'ip')
        self.check_error('', '192.168.10.21', portal.EMPTY_ERROR, 'domain')
        self.check_error('x-abcde123.lu', '', portal.EMPTY_ERROR, 'ip')
        self.check_error('<script>alert("x")</script>', '192.168.10.21', portal.DOMAIN_ERROR, 'domain')

    def test_duplicate_feedback(self):
        FakePi.entries = ['192.168.10.21 x-abcde123.lu']
        self.check_error('x-abcde123.lu','192.168.10.21',portal.DUPLICATE_ERROR,'domain')
        FakePi.entries = ['192.168.10.22 x-abcde123.lu']
        self.check_error('x-abcde123.lu','192.168.10.21',portal.CONFLICT_ERROR,'domain')
        self.assertEqual(FakePi.entries,['192.168.10.22 x-abcde123.lu'])

    def test_rate_limit_preserves_values(self):
        with patch.object(portal, 'allowed', return_value=False):
            self.check_error('x-abcde123.lu','192.168.10.21',portal.RATE_ERROR,status=429)

    def test_backend_error_preserves_values(self):
        with patch.object(portal, 'change', side_effect=portal.BackendError('test')):
            self.check_error('x-abcde123.lu','192.168.10.21',portal.SERVER_ERROR,status=503)

    def test_success_clears_fields(self):
        page = self.client.post('/',follow_redirects=True,data={'domain':'www.x-abcde123.lu','ip':'192.168.10.21'})
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'class="feedback success"',page.data)
        self.assertIn(portal.SUCCESS.encode(),page.data)
        self.assertIn(portal.SUCCESS_DETAIL.encode(),page.data)
        self.assertEqual(page.data.count(b'value=""'),2)
        self.assertEqual(FakePi.entries,['192.168.10.21 www.x-abcde123.lu'])
    def test_web(self):
        c=self.client;self.assertEqual(c.get('/admin').status_code,404)
        self.assertEqual(c.post('/',data={'domain':'www.x-abcde123.com','ip':'192.168.10.21'}).status_code,303)
        self.assertEqual(c.post('/',data={'domain':'www.x-abcde123.com','ip':'192.168.10.21'}).status_code,400)
        self.assertEqual(FakePi.entries,['192.168.10.21 www.x-abcde123.com'])

    def ranges(self):
        self.csv.write_text('iam,ip_start,ip_end\nabcde123,192.168.10.21,192.168.10.23\n'
                            'fghij456,192.168.10.24,192.168.10.26\n')

    def test_ranges(self):
        self.ranges()
        for address in ('21', '22', '23'):
            self.assertEqual(portal.identify('192.168.10.' + address).iam, 'abcde123')
        self.assertEqual(portal.identify('192.168.10.24').iam, 'fghij456')
        for row in ('fghij456,192.168.10.23,192.168.10.28', 'fghij456,192.168.10.29,192.168.10.28',
                    'abcde123,192.168.10.24,192.168.10.25', 'fghij456,,192.168.10.26'):
            self.ranges()
            self.csv.write_text(self.csv.read_text().split('fghij456')[0] + row)
            with self.assertRaises(portal.BackendError):
                portal.student_assignments()

    def test_hyphenated_iam(self):
        self.csv.write_text('iam,ip_start,ip_end\nAB-CD123,192.168.10.21,192.168.10.23\n')
        ip = '192.168.10.22'
        domain = 'www.my-site-ab-cd123.lu'
        response = self.client.post('/', data=dict(domain=domain, ip=ip))
        self.assertEqual(response.status_code, 303)
        self.assertIn(domain.encode(), self.client.get('/').data)
        self.check_error('site-ab-ce123.lu', ip, portal.IAM_ERROR, 'domain')
        self.check_error('site-ab-cde123.lu', ip, portal.DOMAIN_ERROR, 'domain')
        self.assertEqual(FakePi.entries, [f'{ip} {domain}'])

    def test_registration_from_another_assigned_machine(self):
        self.ranges()
        self.client.environ_base['REMOTE_ADDR'] = '192.168.10.23'
        self.check_error('site-fghij456.lu', '192.168.10.24', portal.IAM_ERROR, 'domain')
        self.check_error('site-abcde123.lu', '192.168.10.24', portal.ASSIGNMENT_ERROR, 'ip')
        response = self.client.post('/', data=dict(domain='site-abcde123.lu', ip='192.168.10.21'))
        self.assertEqual(response.status_code, 303)
        self.assertEqual(FakePi.entries, ['192.168.10.21 site-abcde123.lu'])
        FakePi.entries.clear()
        self.assertNotIn(b'site-abcde123.lu', self.client.get('/').data)

    def test_browser_form_origin(self):
        origin = 'http://192.168.10.1:8080'
        page = self.client.get('/', base_url=origin)
        # no-referrer makes browsers send Origin: null on form POSTs.
        self.assertEqual(page.headers['Referrer-Policy'], 'same-origin')
        data = dict(domain='site-abcde123.lu', ip='192.168.10.21')
        for other in ('null', 'http://192.168.10.1:8081'):
            rejected = self.client.post('/', base_url=origin, headers={'Origin': other}, data=data)
            self.assertEqual(rejected.status_code, 400)
            self.assertIn(b'Invalid request.', rejected.data)
        self.assertEqual(FakePi.entries, [])
        accepted = self.client.post('/', base_url=origin, headers={'Origin': origin}, data=data)
        self.assertEqual(accepted.status_code, 303)
        self.assertEqual(FakePi.entries, ['192.168.10.21 site-abcde123.lu'])

    def test_outside_network(self):
        self.ranges()
        self.client.environ_base['REMOTE_ADDR'] = '192.168.10.30'
        for method in (self.client.get, self.client.post):
            response = method('/', headers={'X-Forwarded-For': '192.168.10.21'})
            self.assertEqual(response.status_code, 403)
            self.assertIn(b'from a machine', response.data)
            self.assertNotIn(b'<form', response.data)
        self.assertEqual(FakePi.entries, [])

    def test_management(self):
        self.ranges()
        original = '192.168.10.23 teacher-abcde123.lu'
        hidden = ['192.168.10.24 other-fghij456.lu', '192.168.10.25 shared-abcde123.lu',
                  '192.168.10.21 other-fghij456.lu', '192.168.10.21 grouped-abcde123.lu alias.lu']
        FakePi.entries = hidden + [original]
        page = self.client.get('/')
        self.assertIn(original.encode(), page.data)
        for record in hidden:
            self.assertNotIn(record.split()[1].encode(), page.data)
            portal.attempts.clear()
            for action in ('save', 'delete'):
                response = self.client.post('/', data=dict(action=action, original=record,
                                                           domain='new-abcde123.lu', ip='192.168.10.22'))
                self.assertEqual(response.status_code, 400)
        edit = self.client.post('/', data=dict(action='edit', original=original))
        self.assertIn(b'value="teacher-abcde123.lu"', edit.data)
        self.assertIn(b'Save changes', edit.data)
        for domain, ip in [('new-fghij456.lu','192.168.10.22'), ('new-abcde123.lu','192.168.10.24'),
                           ('shared-abcde123.lu','192.168.10.22')]:
            result = self.client.post('/', data=dict(action='save', original=original, domain=domain, ip=ip))
            self.assertEqual(result.status_code, 400)
            self.assertIn(b'Save changes', result.data)
        self.assertEqual(FakePi.entries, hidden + [original])
        saved = self.client.post('/', data=dict(action='save', original=original,
                                                domain='new-abcde123.lu', ip='192.168.10.22'))
        self.assertEqual(saved.status_code, 303)
        new = '192.168.10.22 new-abcde123.lu'
        self.assertEqual(FakePi.entries, hidden + [new])
        self.assertEqual(self.client.post('/', data=dict(action='delete', original=original)).status_code, 400)
        confirm = self.client.post('/', data=dict(action='confirm', original=new))
        self.assertIn(b'Confirm deletion', confirm.data)
        self.assertIn(new, FakePi.entries)
        self.assertEqual(self.client.post('/', data=dict(action='delete', original=new)).status_code, 303)
        self.assertEqual(FakePi.entries, hidden)

    def test_ip_only_change_and_rollback(self):
        self.ranges()
        original = '192.168.10.21 x-abcde123.lu'
        FakePi.entries = [original]
        data = dict(action='save', original=original, domain='x-abcde123.lu', ip='192.168.10.23')
        def fail_original(record):
            if record == original:
                raise portal.BackendError()
            FakePi.entries.remove(record)

        with patch.object(FakePi, 'remove', side_effect=fail_original) as remove:
            self.assertEqual(self.client.post('/', data=data).status_code, 503)
            remove.assert_called_with('192.168.10.23 x-abcde123.lu')
        self.assertEqual(FakePi.entries, [original])
        self.assertEqual(self.client.post('/', data=data).status_code, 303)
        self.assertEqual(FakePi.entries, ['192.168.10.23 x-abcde123.lu'])

    def test_refresh_after_writes(self):
        original = '192.168.10.21 first-abcde123.lu'
        replacement = '192.168.10.21 second-abcde123.lu'
        for data in [
            dict(domain='first-abcde123.lu', ip='192.168.10.21'),
            dict(action='save', original=original, domain='second-abcde123.lu', ip='192.168.10.21'),
            dict(action='delete', original=replacement),
        ]:
            response = self.client.post('/', data=data, follow_redirects=True)
            self.assertEqual(response.history[0].status_code, 303)
            self.assertEqual(response.request.method, 'GET')
            self.assertIn(b'feedback success', response.data)
            if data.get('action') == 'delete':
                FakePi.entries.append(replacement)
            before = FakePi.entries.copy()
            refresh = self.client.get(response.request.path)
            self.assertNotIn(b'feedback success', refresh.data)
            self.assertEqual(FakePi.entries, before)

    def test_cancelled_actions_do_not_consume_write_limit(self):
        original = '192.168.10.21 x-abcde123.lu'
        FakePi.entries = [original]
        for action in ['edit', 'confirm'] * 6:
            response = self.client.post('/', data=dict(action=action, original=original))
            self.assertEqual(response.status_code, 200)
            self.client.get('/')
        self.assertEqual(len(portal.attempts), 0)
        data = dict(action='delete', original=original)
        self.assertEqual(self.client.post('/', data=data).status_code, 303)
        self.assertEqual(len(portal.attempts), 1)

    def test_interrupted_edit(self):
        original = '192.168.10.21 old-abcde123.lu'
        replacement = '192.168.10.21 new-abcde123.lu'
        data = dict(action='save', original=original, domain='new-abcde123.lu', ip='192.168.10.21')
        FakePi.entries = [original]
        reads = [[original], portal.BackendError(), portal.BackendError(),
                 [original, replacement], [original]]
        with patch.object(FakePi, 'hosts', side_effect=reads):
            self.assertEqual(self.client.post('/', data=data).status_code, 503)
        self.assertEqual(FakePi.entries, [original])

        def lost_put_response(record):
            FakePi.entries.append(record)
            raise portal.BackendError()

        with patch.object(FakePi, 'add', side_effect=lost_put_response):
            self.assertEqual(self.client.post('/', data=data).status_code, 503)
        self.assertEqual(FakePi.entries, [original])

        def lost_delete_response(record):
            FakePi.entries.remove(record)
            raise portal.BackendError()

        with patch.object(FakePi, 'remove', side_effect=lost_delete_response):
            self.assertEqual(self.client.post('/', data=data).status_code, 303)
        self.assertEqual(FakePi.entries, [replacement])

    def test_cname_conflict(self):
        FakePi.aliases = ['X-abcde123.lu.,example.org']
        self.check_error('x-abcde123.lu', '192.168.10.21', portal.DUPLICATE_ERROR, 'domain')


if __name__ == '__main__':
    unittest.main()
