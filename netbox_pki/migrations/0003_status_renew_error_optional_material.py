from django.db import migrations, models

STATUS_CHOICES = [
    ('automatic-requested', 'Automatic - Requested'),
    ('automatic-csr', 'Automatic - CSR'),
    ('automatic-created', 'Automatic - Created'),
    ('automatic-renew', 'Automatic - Renew'),
    ('automatic-error', 'Automatic - Error'),
    ('manual', 'Manual'),
    ('revoked', 'Revoked'),
]


class Migration(migrations.Migration):
    """New Automatic - Renew / Automatic - Error statuses; the certificate and private key are no
    longer required at the database level (Certificate.clean() requires them depending on status);
    CNs are no longer unique, so a renewed certificate/CA can coexist with its predecessor."""

    dependencies = [
        ('netbox_pki', '0002_ciassignment'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='certificate',
            options={'ordering': ('cn', 'pk'), 'verbose_name': 'Certificate', 'verbose_name_plural': 'Certificates'},
        ),
        migrations.AlterField(
            model_name='certificate',
            name='cn',
            field=models.CharField(help_text='Common Name', max_length=255, verbose_name='CN'),
        ),
        migrations.AlterField(
            model_name='certificate',
            name='certificate',
            field=models.TextField(
                blank=True,
                help_text='Not required while the status is Automatic - Requested, CSR, Renew or Error',
            ),
        ),
        migrations.AlterField(
            model_name='certificate',
            name='private_key',
            field=models.CharField(
                blank=True,
                help_text='Not required while the status is Automatic - Requested, Renew or Error',
                max_length=500,
                verbose_name='Vault URL to Private Key',
            ),
        ),
        migrations.AlterField(
            model_name='certificate',
            name='status',
            field=models.CharField(
                choices=STATUS_CHOICES, default='manual', max_length=30, verbose_name='Certificate Status'
            ),
        ),
        migrations.AlterField(
            model_name='certificateauthority',
            name='cn',
            field=models.CharField(blank=True, help_text='Common Name', max_length=255, null=True, verbose_name='CN'),
        ),
        migrations.AlterField(
            model_name='certificateauthority',
            name='status',
            field=models.CharField(
                choices=STATUS_CHOICES, default='manual', max_length=30, verbose_name='Certificate Status'
            ),
        ),
    ]
