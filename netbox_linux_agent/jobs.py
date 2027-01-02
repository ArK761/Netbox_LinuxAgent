from netbox.jobs import JobRunner, system_job


@system_job(interval=60)
class Envelopes(JobRunner):
    """Mails about envelopes with the password of root that nobody has printed and confirmed; secrets under an old key are encrypted again."""

    class Meta:
        name = "Linux Agent: envelopes"

    def run(self, *args, **kwargs):
        from .backups import rekey
        from .envelope import remind
        from .models import Server
        from .plans import mail_due
        from .times import renew

        rekey()  # a new key of NetBox_UserPIN
        remind()
        renew()  # calendars of the accounts
        Server.forget_waiting()
        mail_due()  # a server that is silent now


@system_job(interval=1440)
class Cleanup(JobRunner):
    """Old PINs, unsent keys and data of persons who ended long ago."""

    class Meta:
        name = "Linux Agent: cleanup"

    def run(self, *args, **kwargs):
        from .persons import cleanup

        cleanup()
