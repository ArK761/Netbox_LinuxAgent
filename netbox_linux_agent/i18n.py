"""Slovak / English texts written next to each other: t("sk", "en"). The language is set in the plugin settings."""


def t(sk, en):
    from .models import Settings

    return en if Settings.load().language == "en" else sk


def t_lazy(sk, en):
    from django.utils.functional import lazy

    return lazy(t, str)(sk, en)
