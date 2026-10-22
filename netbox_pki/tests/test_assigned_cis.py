from unittest import mock, skipUnless

from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient
from users.models import User
from virtualization.models import Cluster, ClusterType, VirtualMachine

from netbox_pki.choices import ProtocolTypeChoices
from netbox_pki.cis import CIType, available_ci_types, set_assigned_cis
from netbox_pki.forms import CertificateForm
from netbox_pki.models import Certificate, CertificateAuthority, CIAssignment, Protocol

DOCKER_PLUGIN = CIType('netbox_docker_plugin', 'container', 'Docker Containers')


class AssignedCIsTestCase(TestCase):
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
        cls.cert = Certificate.objects.create(
            cn='web.example.com',
            ca=cls.ca,
            certificate='-----BEGIN CERTIFICATE-----',
            private_key='vault://certs/web',
        )
        site = Site.objects.create(name='Site 1', slug='site-1')
        manufacturer = Manufacturer.objects.create(name='Vendor', slug='vendor')
        device_type = DeviceType.objects.create(manufacturer=manufacturer, model='Box', slug='box')
        role = DeviceRole.objects.create(name='Server', slug='server')
        cls.device = Device.objects.create(name='srv-01', site=site, device_type=device_type, role=role)
        cluster_type = ClusterType.objects.create(name='VMware', slug='vmware')
        cls.cluster = Cluster.objects.create(name='cluster-1', type=cluster_type)
        cls.vm = VirtualMachine.objects.create(name='vm-01', cluster=cls.cluster)

    def test_core_ci_types_available_and_docker_only_when_installed(self):
        keys = {ci_type.key for ci_type in available_ci_types()}
        self.assertTrue(
            {'dcim.device', 'virtualization.virtualmachine', 'virtualization.cluster', 'dcim.virtualdevicecontext'}
            <= keys
        )
        self.assertEqual('netbox_docker_plugin.container' in keys, DOCKER_PLUGIN.available)

    @skipUnless(DOCKER_PLUGIN.available, 'netbox-docker-plugin is not installed')
    def test_docker_container_can_be_assigned(self):
        # netbox-docker-plugin is installed in the CI image (ci/docker/plugin_requirements.txt).
        from netbox_docker_plugin.models import Container, Host, Image, Registry

        host = Host.objects.create(name='docker-01', endpoint='http://docker-01.example.com:1880')
        registry = Registry.objects.create(host=host, name='demo', serveraddress='https://registry.example.com/v2/')
        image = Image.objects.create(host=host, registry=registry, name='nginx', version='1.27', ImageID='sha256:abc')
        container = Container.objects.create(host=host, image=image, name='web-proxy')

        self.assertIn('assigned_containers', CertificateForm().fields)
        set_assigned_cis(self.cert, [container, self.device])
        self.assertEqual(set(self.cert.assigned_cis), {container, self.device})

        client = APIClient()
        client.force_authenticate(User.objects.create_superuser(username='docker-admin', password='x'))
        response = client.get(reverse('plugins-api:netbox_pki-api:certificate-detail', args=[self.cert.pk]))
        self.assertIn(
            {'ci_type': 'netbox_docker_plugin.container', 'ci_id': container.pk},
            [{k: ci[k] for k in ('ci_type', 'ci_id')} for ci in response.json()['assigned_cis']],
        )

    def test_unavailable_ci_type_is_hidden(self):
        with mock.patch('django.apps.apps.get_model', side_effect=LookupError):
            self.assertEqual(available_ci_types(), [])

    def test_set_assigned_cis_replaces_the_list(self):
        set_assigned_cis(self.cert, [self.device, self.vm])
        self.assertEqual(set(self.cert.assigned_cis), {self.device, self.vm})
        set_assigned_cis(self.cert, [self.vm, self.cluster])
        self.assertEqual(set(self.cert.assigned_cis), {self.vm, self.cluster})
        self.assertEqual(CIAssignment.objects.filter(certificate=self.cert).count(), 2)

    def test_ca_and_certificate_assignments_are_separate(self):
        set_assigned_cis(self.ca, [self.device])
        set_assigned_cis(self.cert, [self.vm])
        self.assertEqual(self.ca.assigned_cis, [self.device])
        self.assertEqual(self.cert.assigned_cis, [self.vm])

    def test_deleting_a_ci_removes_its_assignments(self):
        set_assigned_cis(self.cert, [self.device, self.vm])
        self.vm.delete()
        self.assertEqual(self.cert.assigned_cis, [self.device])

    def test_form_saves_and_loads_assigned_cis(self):
        form = CertificateForm(
            instance=self.cert,
            data={
                'cn': self.cert.cn,
                'ca': self.ca.pk,
                'expiration': self.cert.expiration,
                'status': self.cert.status,
                'certificate': self.cert.certificate,
                'private_key': self.cert.private_key,
                'assigned_devices': [self.device.pk],
                'assigned_virtualmachines': [self.vm.pk],
            },
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(set(self.cert.assigned_cis), {self.device, self.vm})
        reloaded = CertificateForm(instance=Certificate.objects.get(pk=self.cert.pk))
        self.assertEqual(reloaded.initial['assigned_devices'], [self.device.pk])

    def test_api_reads_and_writes_assigned_cis(self):
        user = User.objects.create_superuser(username='api-admin', password='x')
        client = APIClient()
        client.force_authenticate(user)
        url = reverse('plugins-api:netbox_pki-api:certificate-detail', args=[self.cert.pk])
        response = client.patch(
            url,
            {'assigned_cis': [{'ci_type': 'dcim.device', 'ci_id': self.device.pk}]},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['assigned_cis'][0]['display'], 'srv-01')
        self.assertEqual(self.cert.assigned_cis, [self.device])

        response = client.patch(url, {'assigned_cis': [{'ci_type': 'dcim.site', 'ci_id': 1}]}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_certificate_list_shows_assigned_cis(self):
        set_assigned_cis(self.cert, [self.device])
        user = User.objects.create_superuser(username='list-admin', password='x')
        self.client.force_login(user)
        response = self.client.get(reverse('plugins:netbox_pki:certificate_list'))
        self.assertContains(response, 'Assigned CIs')
        self.assertContains(response, self.device.get_absolute_url())
