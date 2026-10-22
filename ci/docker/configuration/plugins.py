PLUGINS = [
    # Optional integration: lets Docker containers be assigned to certificates/CAs as CIs.
    "netbox_docker_plugin",
    "netbox_pki",
]

PLUGINS_CONFIG = {
    "netbox_pki": {},
}
