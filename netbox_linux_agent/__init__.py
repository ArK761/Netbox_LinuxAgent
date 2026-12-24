from netbox.plugins import PluginConfig

from .version import __version__


class LinuxAgentConfig(PluginConfig):
    name = "netbox_linux_agent"
    verbose_name = "Linux Agent"
    description = "Packages, updates, software and users of Linux servers"
    version = __version__
    author = "ArK761"
    base_url = "linux-agent"
    min_version = "4.7.0"


config = LinuxAgentConfig
