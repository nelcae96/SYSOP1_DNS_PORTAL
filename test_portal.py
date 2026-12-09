import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import portal

class LayoutTests(unittest.TestCase):
    def test_csv_beside_portal(self):
        self.assertEqual(portal.STUDENTS, Path(portal.__file__).resolve().with_name("students.csv"))

class FakePi:
    entries=[]
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def hosts(self): return self.entries[:]
    def conflicts(self,d): return [r for r in self.entries if d in r.split()[1:]]
    def add(self,r): self.entries.append(r)

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.csv=Path(self.tmp.name)/'students.csv'; self.csv.write_text('iam,ip_address\nabcde123,192.168.10.21\n')
        self.patch=patch.object(portal,'STUDENTS',self.csv);self.patch.start();self.addCleanup(self.patch.stop)
        portal.attempts.clear()
        FakePi.entries=[]
        self.api=patch.object(portal,'PiHole',FakePi);self.api.start();self.addCleanup(self.api.stop)
    def test_valid(self):
        for d in ('steam-abcde123.com','www.contact.luxembourg-abcde123.lu','a-abcde123.net'):
            portal.register(d,'192.168.10.21')
        self.assertEqual(len(FakePi.entries),3)
    def test_invalid(self):
        for d in ('steam.com','steam-abcde12.com','steam-abcde1234.com','x-abcde123..lu','*.x-abcde123.lu','x-abcde123.lu.evil','x-abcde123.lu/hi'):
            with self.assertRaises(portal.Rejected):portal.register(d,'192.168.10.21')
        with self.assertRaises(portal.Rejected):portal.register('x-abcde123.lu','192.168.10.22')
        with self.assertRaises(portal.Rejected):portal.register('x-zzzzz123.lu','192.168.10.21')
    def test_conflict(self):
        FakePi.entries=['192.168.10.99 x-abcde123.lu']
        with self.assertRaises(portal.Rejected):portal.register('x-abcde123.lu','192.168.10.21')
    def test_gui_deletion_allows_reregistration(self):
        portal.register('x-abcde123.lu','192.168.10.21')
        FakePi.entries.clear()
        portal.register('x-abcde123.lu','192.168.10.21')
        self.assertEqual(len(FakePi.entries),1)
    def test_csv_changes_apply_immediately(self):
        self.csv.write_text('iam,ip_address\nabcde123,192.168.10.25\n')
        with self.assertRaises(portal.Rejected): portal.register('x-abcde123.lu','192.168.10.21')
        portal.register('x-abcde123.lu','192.168.10.25')
    def test_frontend_assets(self):
        c = portal.app.test_client()
        page = c.get('/')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'/static/style.css', page.data)
        self.assertIn(b'/static/form.js', page.data)
        self.assertNotIn(b'bootstrap', page.data)
        self.assertIn(b"style-src 'self'", page.headers['Content-Security-Policy'])
        self.assertIn(b"script-src 'self'", page.headers['Content-Security-Policy'])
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
        page = portal.app.test_client().post('/', data={'domain':domain, 'ip':ip})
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
        with patch.object(portal, 'register', side_effect=portal.BackendError('test')):
            self.check_error('x-abcde123.lu','192.168.10.21',portal.SERVER_ERROR,status=503)

    def test_success_clears_fields(self):
        page = portal.app.test_client().post('/',data={'domain':'www.x-abcde123.lu','ip':'192.168.10.21'})
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'class="feedback success"',page.data)
        self.assertIn(portal.SUCCESS.encode(),page.data)
        self.assertIn(portal.SUCCESS_DETAIL.encode(),page.data)
        self.assertEqual(page.data.count(b'value=""'),2)
        self.assertEqual(FakePi.entries,['192.168.10.21 www.x-abcde123.lu'])
    def test_web(self):
        c=portal.app.test_client();self.assertEqual(c.get('/admin').status_code,404)
        self.assertEqual(c.post('/',data={'domain':'www.x-abcde123.com','ip':'192.168.10.21'}).status_code,200)
        self.assertEqual(c.post('/',data={'domain':'www.x-abcde123.com','ip':'192.168.10.21'}).status_code,400)
        self.assertEqual(FakePi.entries,['192.168.10.21 www.x-abcde123.com'])
if __name__=='__main__':unittest.main()
