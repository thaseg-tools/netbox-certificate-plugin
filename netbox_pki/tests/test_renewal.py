from datetime import date, timedelta

from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from extras.models import Tag
from users.models import User

from netbox_pki.choices import CertificateStatusChoices as Status
from netbox_pki.choices import ProtocolTypeChoices
from netbox_pki.cis import set_assigned_cis
from netbox_pki.models import Certificate, CertificateAuthority, Protocol


class CertificateMaterialRulesTestCase(TestCase):
    """Which statuses require the certificate and the private key (Certificate.clean())."""

    @classmethod
    def setUpTestData(cls):
        protocol = Protocol.objects.create(
            name='manual-protocol',
            type=ProtocolTypeChoices.TYPE_SCEP,
            scep_url='https://scep.example.com',
            scep_ca_fingerprint='ab:cd:ef',
            scep_challenge_secret_ref='vault://scep/secret',
            scep_encryption_algorithm='aes256',
            scep_digest_algorithm='sha256',
            scep_renewal_mode='renewal',
        )
        cls.ca = CertificateAuthority.objects.create(name='ca-1', protocol=protocol, expiration='1_year')

    def _errors(self, status, certificate='', private_key=''):
        cert = Certificate(
            cn='x.example.com', ca=self.ca, status=status, certificate=certificate, private_key=private_key
        )
        try:
            cert.full_clean()
        except ValidationError as e:
            return set(e.message_dict)
        return set()

    def test_nothing_required_while_requested_renew_or_error(self):
        for status in (Status.STATUS_AUTOMATIC_REQUESTED, Status.STATUS_AUTOMATIC_RENEW, Status.STATUS_AUTOMATIC_ERROR):
            with self.subTest(status=status):
                self.assertEqual(self._errors(status), set())

    def test_csr_requires_only_the_private_key(self):
        self.assertEqual(self._errors(Status.STATUS_AUTOMATIC_CSR), {'private_key'})
        self.assertEqual(self._errors(Status.STATUS_AUTOMATIC_CSR, private_key='vault://k'), set())

    def test_issued_statuses_require_both(self):
        for status in (Status.STATUS_AUTOMATIC_CREATED, Status.STATUS_MANUAL, Status.STATUS_REVOKED):
            with self.subTest(status=status):
                self.assertEqual(self._errors(status), {'certificate', 'private_key'})
                self.assertEqual(self._errors(status, certificate='-----BEGIN', private_key='vault://k'), set())

    def test_duplicate_cn_is_allowed(self):
        for _ in range(2):
            Certificate.objects.create(
                cn='same.example.com', ca=self.ca, certificate='-----BEGIN', private_key='vault://k'
            )
        self.assertEqual(Certificate.objects.filter(cn='same.example.com').count(), 2)


class RenewalActionsTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        protocol = Protocol.objects.create(
            name='manual-protocol',
            type=ProtocolTypeChoices.TYPE_SCEP,
            scep_url='https://scep.example.com',
            scep_ca_fingerprint='ab:cd:ef',
            scep_challenge_secret_ref='vault://scep/secret',
            scep_encryption_algorithm='aes256',
            scep_digest_algorithm='sha256',
            scep_renewal_mode='renewal',
        )
        cls.ca = CertificateAuthority.objects.create(
            name='ca-1', cn='CA One', protocol=protocol, expiration='1_year', private_key='vault://ca-key'
        )
        cls.cert = Certificate.objects.create(
            cn='web.example.com',
            ca=cls.ca,
            status=Status.STATUS_AUTOMATIC_CREATED,
            expiration='1_year',
            certificate='-----BEGIN CERTIFICATE-----',
            private_key='vault://certs/web',
            csr='-----BEGIN CERTIFICATE REQUEST-----',
            alt='web.example.com, www.example.com',
            description='Web server',
            created_date=date.today() - timedelta(days=300),
            expiration_date=date.today() + timedelta(days=65),
        )
        cls.tag = Tag.objects.create(name='Prod', slug='prod')
        cls.cert.tags.add(cls.tag)
        site = Site.objects.create(name='Site 1', slug='site-1')
        device_type = DeviceType.objects.create(
            manufacturer=Manufacturer.objects.create(name='Vendor', slug='vendor'), model='Box', slug='box'
        )
        role = DeviceRole.objects.create(name='Server', slug='server')
        cls.device = Device.objects.create(name='srv-01', site=site, device_type=device_type, role=role)
        set_assigned_cis(cls.cert, [cls.device])

    def setUp(self):
        self.client.force_login(User.objects.create_superuser(username='admin-user', password='x'))

    def test_renew_sets_status(self):
        response = self.client.post(reverse('plugins:netbox_pki:certificate_renew', args=[self.cert.pk]))
        self.assertRedirects(response, self.cert.get_absolute_url(), fetch_redirect_response=False)
        self.cert.refresh_from_db()
        self.assertEqual(self.cert.status, Status.STATUS_AUTOMATIC_RENEW)

    def test_renew_ca(self):
        self.client.post(reverse('plugins:netbox_pki:certificateauthority_renew', args=[self.ca.pk]))
        self.ca.refresh_from_db()
        self.assertEqual(self.ca.status, Status.STATUS_AUTOMATIC_RENEW)

    def test_create_new_with_new_key(self):
        response = self.client.post(reverse('plugins:netbox_pki:certificate_create_new_key', args=[self.cert.pk]))
        new = Certificate.objects.exclude(pk=self.cert.pk).get()
        self.assertRedirects(response, new.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual(new.status, Status.STATUS_AUTOMATIC_REQUESTED)
        self.assertEqual(
            (new.cn, new.ca, new.alt, new.description), (self.cert.cn, self.ca, self.cert.alt, 'Web server')
        )
        self.assertEqual((new.certificate, new.private_key, new.csr), ('', '', ''))
        # A new certificate: fresh dates from its own duration, not the predecessor's.
        self.assertEqual(new.created_date, date.today())
        self.assertEqual(new.expiration_date, date.today() + timedelta(days=365))
        self.assertEqual(list(new.tags.all()), [self.tag])
        self.assertEqual(new.assigned_cis, [self.device])
        # The original is untouched.
        self.cert.refresh_from_db()
        self.assertEqual(self.cert.status, Status.STATUS_AUTOMATIC_CREATED)

    def test_create_new_with_same_key(self):
        self.client.post(reverse('plugins:netbox_pki:certificate_create_same_key', args=[self.cert.pk]))
        new = Certificate.objects.exclude(pk=self.cert.pk).get()
        self.assertEqual(new.status, Status.STATUS_AUTOMATIC_REQUESTED)
        self.assertEqual(new.certificate, '')
        self.assertEqual((new.private_key, new.csr), (self.cert.private_key, self.cert.csr))

    def test_create_new_ca(self):
        self.client.post(reverse('plugins:netbox_pki:certificateauthority_create_new_key', args=[self.ca.pk]))
        new = CertificateAuthority.objects.exclude(pk=self.ca.pk).get()
        self.assertEqual((new.name, new.cn, new.status), ('ca-1', 'CA One', Status.STATUS_AUTOMATIC_REQUESTED))
        self.assertEqual(new.private_key, '')

    def test_actions_need_permissions(self):
        self.client.force_login(User.objects.create_user(username='viewer', password='x'))
        response = self.client.post(reverse('plugins:netbox_pki:certificate_renew', args=[self.cert.pk]))
        self.assertEqual(response.status_code, 404)
        response = self.client.post(reverse('plugins:netbox_pki:certificate_create_new_key', args=[self.cert.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Certificate.objects.count(), 1)

    def test_get_is_not_allowed(self):
        response = self.client.get(reverse('plugins:netbox_pki:certificate_renew', args=[self.cert.pk]))
        self.assertEqual(response.status_code, 405)

    def test_buttons_on_detail_pages(self):
        for obj in (self.cert, self.ca):
            with self.subTest(obj=obj):
                response = self.client.get(obj.get_absolute_url())
                self.assertEqual(response.status_code, 200)
                for label in (
                    'Renew &amp; Replace',
                    'Create New with new Private Key',
                    'Create New with same Private Key',
                ):
                    self.assertContains(response, label)
