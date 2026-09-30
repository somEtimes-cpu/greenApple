class ProvisioningStateConflict(Exception):
    """Stored state cannot be safely completed."""


class ProvisioningUnavailable(Exception):
    """Provisioning cannot currently be confirmed; retry is safe."""
