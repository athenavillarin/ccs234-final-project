# email notifications over smtp
import mimetypes
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

from utils import config

# seconds to wait for the mail server before giving up
TIMEOUT = 15


# the reason an email could not be sent, worded for the person using the app
class EmailError(Exception):
    pass


# True when the .env file has the minimum settings: a server and a recipient
def email_configured():
    return bool(config.SMTP_HOST and config.ALERT_EMAIL_TO)


# turns "a@x.com, b@y.com", a list or None into a clean list of addresses
def parse_recipients(to):
    if not to:
        to = config.ALERT_EMAIL_TO
    items = to.replace(";", ",").split(",") if isinstance(to, str) else list(to)
    recipients = [item.strip() for item in items if item and item.strip()]
    bad = [address for address in recipients if "@" not in address]
    if bad:
        raise EmailError(f"Not a valid email address: {', '.join(bad)}")
    return recipients


# builds the message; the subject is flattened to one line so it cannot inject extra headers
def build_message(subject, body, recipients, attachments):
    # the login name is used as sender when it is an address; otherwise mail goes from the recipient
    sender = config.SMTP_USER if "@" in config.SMTP_USER else recipients[0]
    message = EmailMessage()
    message["Subject"] = " ".join(str(subject).split())
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message.set_content(body)
    for attachment in attachments or []:
        path = Path(attachment)
        if not path.is_file():
            raise EmailError(f"Attachment not found: {path}")
        maintype, subtype = (mimetypes.guess_type(path.name)[0] or "application/octet-stream").split("/", 1)
        message.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)
    return message


# opens the connection and returns (server, encrypted); port 465 is encrypted from the start,
# other ports are upgraded with starttls when the server offers it
def open_connection():
    host, port = config.SMTP_HOST, config.SMTP_PORT
    context = ssl.create_default_context()
    if port == 465:
        return smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=context), True
    server = smtplib.SMTP(host, port, timeout=TIMEOUT)
    server.ehlo()
    if server.has_extn("starttls"):
        server.starttls(context=context)
        server.ehlo()
        return server, True
    return server, False


# sends an email using smtp settings from config, returns True on success;
# a failure raises EmailError with a readable reason, which run_in_background hands to on_error;
# attachments is an optional list of file paths, such as the reports
def send_email(subject, body, to=None, attachments=None):
    if not config.SMTP_HOST:
        raise EmailError("SMTP_HOST is not set in the .env file.")
    recipients = parse_recipients(to)
    if not recipients:
        raise EmailError("No recipient. Set ALERT_EMAIL_TO in the .env file.")
    message = build_message(subject, body, recipients, attachments)

    try:
        server, encrypted = open_connection()
        try:
            if config.SMTP_USER:
                # never send the password over a connection that is not encrypted
                if not encrypted:
                    raise EmailError("The mail server does not offer encryption, so the password was not sent. "
                                     "Use port 587 or 465.")
                server.login(config.SMTP_USER, config.SMTP_PASSWORD)
            server.send_message(message)
        finally:
            try:
                server.quit()
            except (smtplib.SMTPException, OSError):
                pass
    except EmailError:
        raise
    except smtplib.SMTPAuthenticationError:
        raise EmailError("The server rejected the login. Check SMTP_USER and SMTP_PASSWORD "
                         "(Gmail and Outlook need an app password).") from None
    except smtplib.SMTPRecipientsRefused:
        raise EmailError(f"The server refused the recipient address: {', '.join(recipients)}") from None
    except smtplib.SMTPSenderRefused:
        raise EmailError("The server refused the sender address. SMTP_USER must be an address the server allows.") from None
    except smtplib.SMTPServerDisconnected:
        raise EmailError("The mail server closed the connection. Check SMTP_PORT "
                         "(587 for STARTTLS, 465 for SSL) and the login details.") from None
    except smtplib.SMTPException as error:
        raise EmailError(f"The mail server returned an error: {error}") from None
    except ssl.SSLError as error:
        raise EmailError(f"The secure connection failed: {error}") from None
    except OSError as error:
        raise EmailError(f"Could not reach {config.SMTP_HOST}:{config.SMTP_PORT}: {error}") from None
    return True
