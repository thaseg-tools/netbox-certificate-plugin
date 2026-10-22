"""
Configuration items (CIs) a Certificate or Certificate Authority can be assigned to.

Assignments are stored generically (CIAssignment: content type + object id), so a CI type from
another plugin can be supported without this plugin's migrations depending on that plugin. Each
type below is offered only when its app is installed — Docker containers need netbox-docker-plugin
(https://github.com/SaaShup/netbox-docker-plugin); the rest are core NetBox.
"""

from dataclasses import dataclass

from django.apps import apps


@dataclass(frozen=True)
class CIType:
    app_label: str
    model_name: str
    label: str

    @property
    def key(self):
        """'app_label.model_name' — the ci_type value used by the REST API."""
        return f'{self.app_label}.{self.model_name}'

    @property
    def form_field(self):
        return f'assigned_{self.model_name}s'

    @property
    def model(self):
        return apps.get_model(self.app_label, self.model_name)

    @property
    def available(self):
        # get_model() raises LookupError when the app isn't installed (or has no such model).
        try:
            self.model
        except LookupError:
            return False
        return True


CI_TYPES = (
    CIType('dcim', 'device', 'Devices'),
    CIType('virtualization', 'virtualmachine', 'Virtual Machines'),
    CIType('virtualization', 'cluster', 'Virtual Clusters'),
    CIType('dcim', 'virtualdevicecontext', 'Virtual Device Contexts'),
    CIType('netbox_docker_plugin', 'container', 'Docker Containers'),
)

CI_TYPE_KEYS = frozenset(ci_type.key for ci_type in CI_TYPES)


def available_ci_types():
    return [ci_type for ci_type in CI_TYPES if ci_type.available]


def get_ci_type(key):
    """The available CIType for an 'app_label.model_name' key, or None."""
    for ci_type in available_ci_types():
        if ci_type.key == key:
            return ci_type
    return None


def set_assigned_cis(owner, objects):
    """Replace the CIs assigned to `owner` (a Certificate or CertificateAuthority) with `objects`."""
    from django.contrib.contenttypes.models import ContentType

    from .models import CIAssignment

    owner_field = CIAssignment.owner_field_for(owner)
    wanted = {(ContentType.objects.get_for_model(obj).pk, obj.pk) for obj in objects}
    existing = {(a.ci_type_id, a.ci_id): a for a in owner.ci_assignments.all()}

    stale = [a.pk for key, a in existing.items() if key not in wanted]
    if stale:
        CIAssignment.objects.filter(pk__in=stale).delete()
    CIAssignment.objects.bulk_create(
        CIAssignment(**{owner_field: owner}, ci_type_id=ct_id, ci_id=obj_id)
        for ct_id, obj_id in wanted
        if (ct_id, obj_id) not in existing
    )
