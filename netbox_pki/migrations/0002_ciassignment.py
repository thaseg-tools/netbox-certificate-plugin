import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('contenttypes', '0002_remove_content_type_name'),
        ('netbox_pki', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='CIAssignment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ci_id', models.PositiveBigIntegerField()),
                ('certificate', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='ci_assignments', to='netbox_pki.certificate')),
                ('certificate_authority', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='ci_assignments', to='netbox_pki.certificateauthority')),
                ('ci_type', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='contenttypes.contenttype')),
            ],
            options={
                'verbose_name': 'CI Assignment',
                'verbose_name_plural': 'CI Assignments',
                'ordering': ('ci_type', 'ci_id'),
                'indexes': [models.Index(fields=['ci_type', 'ci_id'], name='netbox_pki_ciassign_ci_idx')],
                'constraints': [
                    models.CheckConstraint(condition=models.Q(models.Q(('certificate__isnull', False), ('certificate_authority__isnull', True)), models.Q(('certificate__isnull', True), ('certificate_authority__isnull', False)), _connector='OR'), name='netbox_pki_ciassignment_one_owner'),
                    models.UniqueConstraint(condition=models.Q(('certificate__isnull', False)), fields=('certificate', 'ci_type', 'ci_id'), name='netbox_pki_ciassignment_unique_certificate_ci'),
                    models.UniqueConstraint(condition=models.Q(('certificate_authority__isnull', False)), fields=('certificate_authority', 'ci_type', 'ci_id'), name='netbox_pki_ciassignment_unique_ca_ci'),
                ],
            },
        ),
    ]
