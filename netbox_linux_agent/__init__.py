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

    def ready(self):
        super().ready()
        from . import accounts, jobs  # noqa: F401  jobs = the daily cleanup

        if accounts.pin_installed():
            import warnings

            from django.db import connection

            with warnings.catch_warnings():  # UserPIN touches the database connection here, nothing is read
                warnings.simplefilter("ignore", RuntimeWarning)
                accounts.register_area()
            connection.close()


config = LinuxAgentConfig
