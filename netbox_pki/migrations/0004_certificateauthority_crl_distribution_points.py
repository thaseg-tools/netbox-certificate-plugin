from django.db import migrations, models


class Migration(migrations.Migration):
    """Optional CRL Distribution Points (one or more comma-separated URLs) on Certificate Authorities."""

    dependencies = [
        ('netbox_pki', '0003_status_renew_error_optional_material'),
    ]

    operations = [
        migrations.AddField(
            model_name='certificateauthority',
            name='crl_distribution_points',
            field=models.CharField(
                blank=True,
                help_text=(
            'Optional. One or more URLs where this CA publishes its Certificate Revocation List (CRL). '
            'Enter a single URL, or several separated by commas '
            '(e.g. http://crl1.example.com/ca.crl, http://crl2.example.com/ca.crl). '
            'Each URL must be one word without spaces.'
        ),
                max_length=2000,
                verbose_name='CRL Distribution Points',
            ),
        ),
    ]
