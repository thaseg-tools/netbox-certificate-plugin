from datetime import timedelta

from django.contrib.contenttypes.fields import GenericForeignKey
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from netbox.models import NetBoxModel

from .choices import (
    DURATION_DAYS,
    AcmeChallengeTypeChoices,
    CAExpirationChoices,
    CertificateExpirationChoices,
    CertificateStatusChoices,
    DefaultCertExpirationChoices,
    EnvironmentChoices,
    ProtocolTypeChoices,
    ScepDigestAlgorithmChoices,
    ScepEncryptionAlgorithmChoices,
    ScepRenewalModeChoices,
)
from .cis import set_assigned_cis


class AssignedCIsMixin:
    """Shared by Certificate and CertificateAuthority: the CIs (see cis.py) they're assigned to."""

    @property
    def assigned_cis(self):
        # Uses the prefetch cache when the queryset did prefetch_related('ci_assignments__ci');
        # skips assignments whose CI no longer resolves (e.g. its plugin was uninstalled).
        return [assignment.ci for assignment in self.ci_assignments.all() if assignment.ci is not None]


class RenewalMixin:
    """Shared by Certificate and CertificateAuthority: the "Renew & Replace" and "Create New …" actions
    on their detail pages (see object_actions.py / views.py)."""

    # Never copied to a successor: identity/bookkeeping, the issued material, and the dates — the
    # successor is a new certificate, so save() derives fresh dates from its expiration duration.
    SUCCESSOR_EXCLUDED_FIELDS = frozenset(
        ('id', 'created', 'last_updated', 'status', 'certificate', 'created_date', 'expiration_date')
    )
    # Also dropped when a new private key will be generated: the CSR was signed with the old key.
    NEW_KEY_EXCLUDED_FIELDS = frozenset(('private_key', 'csr'))

    def mark_for_renewal(self):
        """Set the status to Automatic - Renew (change-logged)."""
        self.snapshot()
        self.status = CertificateStatusChoices.STATUS_AUTOMATIC_RENEW
        self.full_clean()
        self.save()

    def create_successor(self, keep_private_key):
        """Create and return a copy of this object with status Automatic - Requested, without the
        certificate (and, unless keep_private_key, without the private key and CSR). Tags, custom
        fields and assigned CIs are copied too."""
        excluded = self.SUCCESSOR_EXCLUDED_FIELDS
        if not keep_private_key:
            excluded = excluded | self.NEW_KEY_EXCLUDED_FIELDS
        values = {
            field.attname: getattr(self, field.attname)
            for field in self._meta.concrete_fields
            if field.name not in excluded
        }
        successor = type(self)(**values, status=CertificateStatusChoices.STATUS_AUTOMATIC_REQUESTED)
        successor.full_clean()
        successor.save()
        successor.tags.set(self.tags.all())
        set_assigned_cis(successor, self.assigned_cis)
        return successor


class Protocol(NetBoxModel):
    name = models.CharField(
        max_length=100,
        unique=True,
        help_text='Custom name for this Certificate Management Protocol',
    )
    type = models.CharField(
        max_length=20,
        choices=ProtocolTypeChoices,
        default=ProtocolTypeChoices.TYPE_ACME,
        verbose_name='Service type',
    )

    # --- ACME (mandatory when type == ACME) ---
    acme_directory_url = models.URLField(
        blank=True,
        verbose_name='Directory URL',
        help_text='e.g. https://acme-v02.api.letsencrypt.org/directory',
    )
    acme_challenge_type = models.CharField(
        max_length=20,
        choices=AcmeChallengeTypeChoices,
        blank=True,
    )
    acme_account_key_ref = models.CharField(
        max_length=500,
        blank=True,
        verbose_name='Account key reference',
        help_text='Vault URL for key',
    )
    # mandatory if acme_challenge_type == dns-01
    acme_dns_provider = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='DNS provider plugin',
        help_text='e.g. rfc2136, cloudflare',
    )
    acme_dns_credential_ref = models.CharField(
        max_length=500,
        blank=True,
        verbose_name='DNS credential reference',
    )
    # mandatory if acme_eab_required is True
    acme_eab_kid = models.CharField(max_length=200, blank=True, verbose_name='EAB Key Identifier')
    acme_eab_hmac_ref = models.CharField(max_length=500, blank=True, verbose_name='EAB HMAC key reference')

    # ACME extras
    acme_account_url = models.URLField(
        blank=True,
        verbose_name='Account URL (kid)',
        help_text='Populated after registration',
    )
    acme_contact_email = models.CharField(max_length=254, blank=True, verbose_name='Contact e-mail')
    acme_tos_agreed = models.BooleanField(default=False, verbose_name='Terms of service accepted')
    acme_tos_agreed_at = models.DateTimeField(blank=True, null=True, verbose_name='Terms accepted at')
    acme_eab_required = models.BooleanField(default=False, verbose_name='External Account Binding required')
    acme_preferred_chain = models.CharField(max_length=200, blank=True, verbose_name='Preferred issuer chain')
    acme_profile = models.CharField(max_length=100, blank=True, verbose_name='Certificate profile')

    # --- SCEP (mandatory when type == SCEP) ---
    scep_url = models.URLField(blank=True, verbose_name='SCEP endpoint URL')
    scep_ca_fingerprint = models.CharField(
        max_length=200,
        blank=True,
        verbose_name='CA certificate fingerprint (SHA-256)',
    )
    scep_challenge_secret_ref = models.CharField(
        max_length=500,
        blank=True,
        verbose_name='Challenge password reference',
    )
    scep_encryption_algorithm = models.CharField(
        max_length=20,
        choices=ScepEncryptionAlgorithmChoices,
        blank=True,
    )
    scep_digest_algorithm = models.CharField(
        max_length=20,
        choices=ScepDigestAlgorithmChoices,
        blank=True,
    )
    scep_renewal_mode = models.CharField(
        max_length=20,
        choices=ScepRenewalModeChoices,
        blank=True,
    )

    # SCEP extras
    scep_ca_identifier = models.CharField(
        max_length=200,
        blank=True,
        verbose_name='CA identifier',
        help_text='For GetCACert?message=<id>',
    )
    scep_capabilities = models.JSONField(
        blank=True,
        null=True,
        verbose_name='Cached GetCACaps response',
    )
    scep_poll_interval = models.PositiveIntegerField(
        blank=True,
        null=True,
        verbose_name='Poll interval (s)',
        help_text='Manual-approval CAs',
    )
    scep_max_poll_attempts = models.PositiveIntegerField(blank=True, null=True, verbose_name='Max poll attempts')
    scep_ra_cert_ref = models.CharField(max_length=500, blank=True, verbose_name='RA certificate reference')

    # --- Common transport/operational options (all types) ---
    environment = models.CharField(max_length=20, choices=EnvironmentChoices, blank=True)
    tls_trust_anchor = models.CharField(max_length=500, blank=True, verbose_name='Transport TLS trust anchor')
    tls_verify = models.BooleanField(default=True, verbose_name='Verify server TLS certificate')
    http_proxy = models.CharField(max_length=200, blank=True, verbose_name='HTTP proxy')
    timeout_seconds = models.PositiveIntegerField(default=30, verbose_name='Request timeout')
    retry_count = models.PositiveIntegerField(default=3, verbose_name='Retry attempts')

    description = models.CharField(max_length=200, blank=True)
    comments = models.TextField(blank=True)

    clone_fields = ['type', 'environment', 'tls_verify', 'timeout_seconds', 'retry_count']

    class Meta:
        ordering = ('name',)
        verbose_name = 'Protocol'
        verbose_name_plural = 'Protocols'

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('plugins:netbox_pki:protocol', args=[self.pk])

    def get_type_color(self):
        return ProtocolTypeChoices.colors.get(self.type)

    def get_environment_color(self):
        return EnvironmentChoices.colors.get(self.environment)

    def clean(self):
        super().clean()
        errors = {}

        if self.type == ProtocolTypeChoices.TYPE_ACME:
            for field in ('acme_directory_url', 'acme_challenge_type', 'acme_account_key_ref'):
                if not getattr(self, field):
                    errors[field] = 'Required when protocol type is ACME.'
            if self.acme_challenge_type == AcmeChallengeTypeChoices.CHALLENGE_DNS01:
                for field in ('acme_dns_provider', 'acme_dns_credential_ref'):
                    if not getattr(self, field):
                        errors[field] = 'Required when the ACME challenge type is dns-01.'
            if self.acme_eab_required:
                for field in ('acme_eab_kid', 'acme_eab_hmac_ref'):
                    if not getattr(self, field):
                        errors[field] = 'Required when External Account Binding is required.'

        elif self.type == ProtocolTypeChoices.TYPE_SCEP:
            for field in (
                'scep_url',
                'scep_ca_fingerprint',
                'scep_challenge_secret_ref',
                'scep_encryption_algorithm',
                'scep_digest_algorithm',
                'scep_renewal_mode',
            ):
                if not getattr(self, field):
                    errors[field] = 'Required when protocol type is SCEP.'

        if errors:
            raise ValidationError(errors)


class Requestor(NetBoxModel):
    name = models.CharField(
        max_length=200,
        unique=True,
        verbose_name='Requestor name',
        help_text='Name of the entity or team requesting this certificate (e.g. Firewall Team or Security team)',
    )
    contact = models.ManyToManyField(
        to='tenancy.Contact',
        related_name='pki_requestors',
        blank=True,
        verbose_name='Contact users',
    )
    contact_group = models.ManyToManyField(
        to='tenancy.ContactGroup',
        related_name='pki_requestors',
        blank=True,
        verbose_name='Contact user groups',
    )
    description = models.CharField(max_length=200, blank=True)
    comments = models.TextField(blank=True)

    clone_fields = ['contact', 'contact_group']

    class Meta:
        ordering = ('name',)
        verbose_name = 'Requestor'
        verbose_name_plural = 'Requestors'

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('plugins:netbox_pki:requestor', args=[self.pk])


class CertificateAuthority(AssignedCIsMixin, RenewalMixin, NetBoxModel):
    name = models.CharField(max_length=200, verbose_name='CA Name')
    status = models.CharField(
        max_length=30,
        choices=CertificateStatusChoices,
        default=CertificateStatusChoices.STATUS_MANUAL,
        verbose_name='Certificate Status',
    )
    protocol = models.ForeignKey(
        to='netbox_pki.Protocol',
        on_delete=models.PROTECT,
        related_name='certificate_authorities',
        verbose_name='Certificate Management Protocol',
    )

    expiration = models.CharField(
        max_length=20,
        choices=CAExpirationChoices,
        blank=True,
        verbose_name='CA Expiration time',
        help_text="If a parent CA is chosen, expiration cannot be later than the parent CA's expiration",
    )
    created_date = models.DateField(
        blank=True,
        null=True,
        verbose_name='Certificate creation date',
        help_text='Defaults to the current date',
    )
    expiration_date = models.DateField(
        blank=True,
        null=True,
        verbose_name='Certificate expiration date',
        help_text='Defaults to created date + expiration time',
    )
    certificate = models.TextField(blank=True)
    private_key = models.CharField(max_length=500, blank=True, verbose_name='Vault URL to Private Key')
    # Not unique: a CA renewed via "Create New …" coexists with its predecessor under the same CN.
    cn = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        verbose_name='CN',
        help_text='Common Name',
    )
    csr = models.TextField(
        blank=True,
        verbose_name='Certificate Signing Request',
        help_text='Only allowed when a parent CA is chosen',
    )
    crl_distribution_points = models.CharField(
        max_length=2000,
        blank=True,
        verbose_name='CRL Distribution Points',
        help_text=(
            'Optional. One or more URLs where this CA publishes its Certificate Revocation List (CRL). '
            'Enter a single URL, or several separated by commas '
            '(e.g. http://crl1.example.com/ca.crl, http://crl2.example.com/ca.crl). '
            'Each URL must be one word without spaces.'
        ),
    )
    default_cert_expiration = models.CharField(
        max_length=20,
        choices=DefaultCertExpirationChoices,
        blank=True,
        verbose_name='Default Certificate Expiration time',
    )
    parent_ca = models.ForeignKey(
        to='self',
        on_delete=models.PROTECT,
        related_name='child_cas',
        blank=True,
        null=True,
        verbose_name='Parent Certificate Authority',
    )
    requestor = models.ForeignKey(
        to='netbox_pki.Requestor',
        on_delete=models.SET_NULL,
        related_name='certificate_authorities',
        blank=True,
        null=True,
        verbose_name='Requesting entity/department/team',
    )
    description = models.CharField(max_length=200, blank=True)
    comments = models.TextField(blank=True)

    clone_fields = ['status', 'protocol', 'expiration', 'default_cert_expiration', 'parent_ca', 'requestor']

    class Meta:
        ordering = ('name',)
        verbose_name = 'Certificate Authority'
        verbose_name_plural = 'Certificate Authorities'

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('plugins:netbox_pki:certificateauthority', args=[self.pk])

    def get_status_color(self):
        return CertificateStatusChoices.colors.get(self.status)

    @property
    def crl_distribution_points_list(self):
        """The CRL Distribution Points as a list of URLs."""
        return [url.strip() for url in self.crl_distribution_points.split(',') if url.strip()]

    def clean(self):
        super().clean()
        errors = {}

        if self.crl_distribution_points:
            urls = [url.strip() for url in self.crl_distribution_points.split(',')]
            if any(not url for url in urls):
                errors['crl_distribution_points'] = 'Remove the empty entry (check for extra commas).'
            elif any(len(url.split()) > 1 for url in urls):
                errors['crl_distribution_points'] = 'URLs must not contain spaces; separate several URLs with commas.'
            else:
                # Store in one consistent format: "url1, url2".
                self.crl_distribution_points = ', '.join(urls)

        if self.csr and not self.parent_ca_id:
            errors['csr'] = 'A CSR can only be set when a parent CA is chosen.'

        if self.parent_ca_id and self.pk and self.parent_ca_id == self.pk:
            errors['parent_ca'] = 'A CA cannot be its own parent.'

        if self.parent_ca_id and self.expiration_date and self.parent_ca.expiration_date:
            if self.expiration_date > self.parent_ca.expiration_date:
                errors['expiration_date'] = "Expiration date cannot be later than the parent CA's expiration date."

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.created_date:
            self.created_date = timezone.now().date()
        if not self.expiration_date and self.expiration in DURATION_DAYS:
            self.expiration_date = self.created_date + timedelta(days=DURATION_DAYS[self.expiration])
        super().save(*args, **kwargs)


class Certificate(AssignedCIsMixin, RenewalMixin, NetBoxModel):
    # Not unique: a renewed certificate coexists with its predecessor under the same CN.
    cn = models.CharField(max_length=255, verbose_name='CN', help_text='Common Name')
    ca = models.ForeignKey(
        to='netbox_pki.CertificateAuthority',
        on_delete=models.PROTECT,
        related_name='certificates',
        verbose_name='Certificate Authority',
    )
    expiration = models.CharField(
        max_length=20,
        choices=CertificateExpirationChoices,
        default=CertificateExpirationChoices.EXPIRATION_AUTOMATIC,
        verbose_name='Expiration time',
        help_text='If Automatic, the expiration is taken from the chosen CA',
    )
    status = models.CharField(
        max_length=30,
        choices=CertificateStatusChoices,
        default=CertificateStatusChoices.STATUS_MANUAL,
        verbose_name='Certificate Status',
    )
    # Required depending on status — see clean().
    certificate = models.TextField(
        blank=True,
        help_text='Not required while the status is Automatic - Requested, CSR, Renew or Error',
    )
    private_key = models.CharField(
        max_length=500,
        blank=True,
        verbose_name='Vault URL to Private Key',
        help_text='Not required while the status is Automatic - Requested, Renew or Error',
    )

    requestor = models.ForeignKey(
        to='netbox_pki.Requestor',
        on_delete=models.SET_NULL,
        related_name='certificates',
        blank=True,
        null=True,
        verbose_name='Requesting entity/department/team',
    )
    tenant = models.ForeignKey(
        to='tenancy.Tenant',
        on_delete=models.SET_NULL,
        related_name='pki_certificates',
        blank=True,
        null=True,
    )
    created_date = models.DateField(
        blank=True,
        null=True,
        verbose_name='Certificate Creation Date',
        help_text='Defaults to the current date',
    )
    expiration_date = models.DateField(
        blank=True,
        null=True,
        verbose_name='Certificate Expiration Date',
        help_text='Defaults to created date + expiration time',
    )
    alt = models.CharField(
        max_length=2000,
        blank=True,
        verbose_name='Alternative Names',
        help_text='One or more names separated by commas (e.g. alt1, alt2)',
    )
    csr = models.TextField(blank=True, verbose_name='Certificate Signing Request')
    description = models.CharField(max_length=200, blank=True)
    comments = models.TextField(blank=True)

    clone_fields = ['ca', 'expiration', 'status', 'requestor', 'tenant']

    class Meta:
        ordering = ('cn', 'pk')
        verbose_name = 'Certificate'
        verbose_name_plural = 'Certificates'

    def clean(self):
        super().clean()
        errors = {}
        if not self.certificate and self.status not in CertificateStatusChoices.CERTIFICATE_OPTIONAL:
            errors['certificate'] = (
                'Required unless the status is Automatic - Requested, Automatic - CSR, Automatic - Renew or '
                'Automatic - Error.'
            )
        if not self.private_key and self.status not in CertificateStatusChoices.PRIVATE_KEY_OPTIONAL:
            errors['private_key'] = (
                'Required unless the status is Automatic - Requested, Automatic - Renew or Automatic - Error.'
            )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return self.cn

    def get_absolute_url(self):
        return reverse('plugins:netbox_pki:certificate', args=[self.pk])

    def get_status_color(self):
        return CertificateStatusChoices.colors.get(self.status)

    @property
    def days_remaining(self):
        """Days until expiration_date (negative once expired), or None if no date is set."""
        if self.expiration_date is None:
            return None
        return (self.expiration_date - timezone.localdate()).days

    def save(self, *args, **kwargs):
        if not self.created_date:
            self.created_date = timezone.now().date()
        if not self.expiration_date:
            duration = self.expiration
            if duration == CertificateExpirationChoices.EXPIRATION_AUTOMATIC and self.ca_id:
                duration = self.ca.expiration
            if duration in DURATION_DAYS:
                self.expiration_date = self.created_date + timedelta(days=DURATION_DAYS[duration])
        super().save(*args, **kwargs)


class CIAssignment(models.Model):
    """Links one Certificate or Certificate Authority (exactly one of the two) to one CI.

    The CI is referenced generically (content type + id) so CI types from other plugins — e.g.
    netbox-docker-plugin's Container — can be assigned without a migration dependency on them;
    see cis.py for the supported types. Deleting a CI removes its assignments (signals.py).
    """

    certificate = models.ForeignKey(
        to='netbox_pki.Certificate',
        on_delete=models.CASCADE,
        related_name='ci_assignments',
        blank=True,
        null=True,
    )
    certificate_authority = models.ForeignKey(
        to='netbox_pki.CertificateAuthority',
        on_delete=models.CASCADE,
        related_name='ci_assignments',
        blank=True,
        null=True,
    )
    ci_type = models.ForeignKey(
        to='contenttypes.ContentType',
        on_delete=models.CASCADE,
        related_name='+',
    )
    ci_id = models.PositiveBigIntegerField()
    ci = GenericForeignKey(ct_field='ci_type', fk_field='ci_id')

    class Meta:
        ordering = ('ci_type', 'ci_id')
        verbose_name = 'CI Assignment'
        verbose_name_plural = 'CI Assignments'
        indexes = (models.Index(fields=('ci_type', 'ci_id'), name='netbox_pki_ciassign_ci_idx'),)
        constraints = (
            models.CheckConstraint(
                condition=Q(certificate__isnull=False, certificate_authority__isnull=True)
                | Q(certificate__isnull=True, certificate_authority__isnull=False),
                name='netbox_pki_ciassignment_one_owner',
            ),
            models.UniqueConstraint(
                fields=('certificate', 'ci_type', 'ci_id'),
                condition=Q(certificate__isnull=False),
                name='netbox_pki_ciassignment_unique_certificate_ci',
            ),
            models.UniqueConstraint(
                fields=('certificate_authority', 'ci_type', 'ci_id'),
                condition=Q(certificate_authority__isnull=False),
                name='netbox_pki_ciassignment_unique_ca_ci',
            ),
        )

    def __str__(self):
        return f'{self.certificate or self.certificate_authority} → {self.ci}'

    @staticmethod
    def owner_field_for(owner):
        return 'certificate' if isinstance(owner, Certificate) else 'certificate_authority'
