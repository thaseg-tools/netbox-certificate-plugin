from django.contrib.contenttypes.models import ContentType
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .cis import CI_TYPE_KEYS
from .models import CIAssignment


@receiver(post_delete, dispatch_uid='netbox_pki_cleanup_ci_assignments')
def cleanup_ci_assignments(sender, instance, **kwargs):
    """CIAssignment points at its CI generically, so the database can't cascade a CI's deletion
    to it — remove the assignments of a deleted Device/VM/Cluster/VDC/Container here instead."""
    if sender._meta.label_lower not in CI_TYPE_KEYS:
        return
    CIAssignment.objects.filter(ci_type=ContentType.objects.get_for_model(sender), ci_id=instance.pk).delete()
