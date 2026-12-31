"""Mails of the plugin. The mail server is set on the page Mail, without it the one of NetBox_UserPIN is used. Only over a verified TLS connection."""
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from django.views.decorators.debug import sensitive_variables

from . import audit
from .i18n import t
from .models import Settings


class MailError(Exception):
    pass


AAD = b"netbox_linux_agent:mail"


def pin_mail():
    """The mail settings of NetBox_UserPIN in our names; {} = not set there. The password is still encrypted for UserPIN."""
    from netbox_user_pin import service

    st = service.get_settings()
    if not (st.smtp_server and st.mail_from_address):
        return {}
    return {"mail_server": st.smtp_server, "mail_port": st.smtp_port, "mail_security": st.smtp_security, "mail_from": st.mail_from_address, "mail_name": st.mail_from_name,
            "mail_user": st.smtp_username if st.smtp_auth else "", "secret": st.smtp_password if st.smtp_auth else ""}


@sensitive_variables()
def current():
    """What is used now: the page Mail of the plugin, otherwise NetBox_UserPIN."""
    st = Settings.load()
    if st.mail_server:
        return {k: getattr(st, k) for k in ("mail_server", "mail_port", "mail_security", "mail_from", "mail_name", "mail_user")} | {"secret": st.mail_password, "own": True}
    return pin_mail()


def encrypt(password):
    from netbox_user_pin import crypto

    return crypto.encrypt(password, AAD) if password else ""


@sensitive_variables()
def take_over(st):
    """Copy the settings of NetBox_UserPIN, the password too (encrypted again for us). Returns why not."""
    from netbox_user_pin import crypto, mail

    found = pin_mail()
    if not found:
        return t("V UserPIN mailový server nastavený nie je.", "The mail server is not set in UserPIN.")
    try:
        st.mail_password = encrypt(mail.decrypt_password(found.pop("secret")))
    except crypto.DecryptionError:
        return t("Heslo z UserPIN sa nedá rozšifrovať, zadaj ho tu.", "The password of UserPIN cannot be decrypted, enter it here.")
    if found["mail_security"] not in ("starttls", "ssl"):
        found["mail_security"] = "starttls"
    for k, v in found.items():
        setattr(st, k, v)
    st.save()
    return ""


def problem():
    """Why a PIN or a key cannot be mailed ("" = it can)."""
    st = current()
    if not st:
        return t("Mailový server nie je nastavený (Linux Agent, Mail).", "The mail server is not set (Linux Agent, Mail).")
    if st["mail_security"] not in ("starttls", "ssl"):
        return t("Mailový server v UserPIN nemá zapnuté šifrovanie, bez neho sa nič nepošle. Nastav ho v Linux Agent, Mail.",
                 "The mail server in UserPIN has no encryption, nothing is sent without it. Set it in Linux Agent, Mail.")
    return ""


@sensitive_variables()
def send(to, subject, body, attachments=(), server=None, person=None):
    """attachments = [(file name, text)]. Raises MailError with a text for the administrator. What went out is in the audit (owner, 0.9.43): to whom
    and the subject, never the text. server, person = whose audit it belongs to."""
    from netbox.context import current_request

    deliver(to, subject, body, attachments)
    request = current_request.get()
    audit.log("mail_sent", server, request if request is not None and request.user.is_authenticated else None, f"{' '.join(subject.split())} → {to}", person=person)


@sensitive_variables()
def deliver(to, subject, body, attachments=()):
    if why := problem():
        raise MailError(why)
    from netbox_user_pin import crypto, mail

    st, context, connection = current(), ssl.create_default_context(), None
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = " ".join(subject.split()), formataddr((st["mail_name"], st["mail_from"])), to
    m["Message-ID"] = make_msgid(domain=st["mail_from"].rsplit("@", 1)[-1])
    m.set_content(body)
    for name, text in attachments:
        m.add_attachment(text.encode(), maintype="application", subtype="octet-stream", filename=name)
    try:
        if st["mail_security"] == "ssl":
            connection = smtplib.SMTP_SSL(st["mail_server"], st["mail_port"], timeout=10, context=context)
        else:
            connection = smtplib.SMTP(st["mail_server"], st["mail_port"], timeout=10)
            connection.starttls(context=context)  # refuses to go on without TLS
        if st["mail_user"]:
            connection.login(st["mail_user"], crypto.decrypt(st["secret"], AAD) if st.get("own") else mail.decrypt_password(st["secret"]))
        connection.send_message(m)
    except (OSError, ValueError, smtplib.SMTPException, crypto.DecryptionError) as e:
        raise MailError(t("Mail sa nepodarilo odoslať: ", "The mail could not be sent: ") + f"{type(e).__name__}: {e}"[:300])
    finally:
        if connection is not None:
            try:
                connection.quit()
            except (OSError, smtplib.SMTPException):
                pass
