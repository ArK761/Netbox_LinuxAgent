"""Slovak / English texts written next to each other: t("sk", "en"). The language is set in the plugin settings."""


def t(sk, en):
    from .models import Settings

    return en if Settings.load().language == "en" else sk


def t_lazy(sk, en):
    from django.utils.functional import lazy

    return lazy(t, str)(sk, en)


def clock(x, us=None, seconds=False):
    """14:30, or 2:30 PM when the plugin settings say USA."""
    from .models import Settings

    us, tail = Settings.load().time_format == "us" if us is None else us, f":{x.second:02}" if seconds else ""
    return f"{x.hour % 12 or 12}:{x.minute:02}{tail} {'PM' if x.hour > 11 else 'AM'}" if us else f"{x.hour:02}:{x.minute:02}{tail}"


def date(x, us=None):
    from .models import Settings

    us = Settings.load().time_format == "us" if us is None else us
    return f"{x.month}/{x.day}/{x.year}" if us else f"{x.day:02}.{x.month:02}.{x.year}"


def stamp(x, seconds=False):
    """Date and time in the time zone of NetBox."""
    from django.utils import timezone

    x = timezone.localtime(x)
    return f"{date(x)} {clock(x, seconds=seconds)}"
