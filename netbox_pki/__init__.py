from netbox.plugins import PluginConfig


class NetBoxPKIConfig(PluginConfig):
    name = 'netbox_pki'
    verbose_name = 'PKI'
    description = (
        'Manage Certificate Authorities, Certificates, Requestors and enrollment Protocols directly in NetBox.'
    )
    version = '1.0.1'
    author = 'ThaseG'
    author_email = ''
    base_url = 'pki'
    min_version = '4.0.0'
    max_version = '4.99'
    default_settings = {}

    def ready(self):
        super().ready()
        from . import signals  # noqa: F401 — registers the CI-assignment cleanup receiver


config = NetBoxPKIConfig
