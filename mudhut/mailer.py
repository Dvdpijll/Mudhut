"""Email through any SMTP server (your own mail server, Gmail app password, Brevo, ...)."""
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid


class MailError(Exception):
    pass


def send(cfg: dict, to: list[str], subject: str, text: str, html: str = "") -> None:
    """cfg: smtp_host, smtp_port, smtp_security (starttls|ssl|none), smtp_username, smtp_password, smtp_from."""
    if not cfg.get("smtp_host") or not cfg.get("smtp_from") or not to:
        raise MailError("email isn't set up - fill in the SMTP server, From and To")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["smtp_from"]
    msg["To"] = ", ".join(to)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=cfg["smtp_from"].rsplit("@", 1)[-1].strip(">") or None)
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    port = int(cfg.get("smtp_port") or 587)
    security = cfg.get("smtp_security") or "starttls"
    try:
        if security == "ssl":
            server = smtplib.SMTP_SSL(cfg["smtp_host"], port, timeout=20, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(cfg["smtp_host"], port, timeout=20)
        with server:
            if security == "starttls":
                server.starttls(context=ssl.create_default_context())
            if cfg.get("smtp_username"):
                server.login(cfg["smtp_username"], cfg.get("smtp_password") or "")
            server.send_message(msg)
    except (OSError, smtplib.SMTPException) as e:
        raise MailError(f"couldn't send: {e}") from e
