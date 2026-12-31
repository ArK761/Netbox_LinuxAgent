"""Slovak / English texts written next to each other: t("sk", "en"). The language is set in the plugin settings."""


def chosen():
    """(language, time format). Asked once for a page that is only shown: a page has thousands of words and each of them was a query (0.9.43)."""
    from netbox.context import current_request

    from .models import Settings

    request = current_request.get()
    keep = request is not None and request.method == "GET"  # nothing changes the settings meanwhile
    if keep and hasattr(request, "linux_agent_chosen"):
        return request.linux_agent_chosen
    st = Settings.load()
    if keep:
        request.linux_agent_chosen = st.language, st.time_format
    return st.language, st.time_format


def t(sk, en):
    return en if chosen()[0] == "en" else sk


def t_lazy(sk, en):
    from django.utils.functional import lazy

    return lazy(t, str)(sk, en)


def clock(x, us=None, seconds=False):
    """14:30, or 2:30 PM when the plugin settings say USA."""
    us, tail = chosen()[1] == "us" if us is None else us, f":{x.second:02}" if seconds else ""
    return f"{x.hour % 12 or 12}:{x.minute:02}{tail} {'PM' if x.hour > 11 else 'AM'}" if us else f"{x.hour:02}:{x.minute:02}{tail}"


def date(x, us=None):
    us = chosen()[1] == "us" if us is None else us
    return f"{x.month}/{x.day}/{x.year}" if us else f"{x.day:02}.{x.month:02}.{x.year}"


def stamp(x, seconds=False):
    """Date and time in the time zone of NetBox."""
    from django.utils import timezone

    x = timezone.localtime(x)
    return f"{date(x)} {clock(x, seconds=seconds)}"
