"""Kirim email: Resend (HTTPS) kalau RESEND_API_KEY diisi, atau SMTP biasa (mis. Gmail dengan sandi aplikasi)."""
import os, json, ssl, smtplib, urllib.request
from email.message import EmailMessage


def mail_ready():
    return bool(os.getenv("RESEND_API_KEY", "").strip() or (os.getenv("SMTP_HOST", "").strip() and os.getenv("MAIL_FROM", "").strip()))


def send_mail(to, subject, text, html=None):
    """True kalau berhasil dikirim."""
    frm, key = os.getenv("MAIL_FROM", "NOVA WAWA <onboarding@resend.dev>").strip(), os.getenv("RESEND_API_KEY", "").strip()
    try:
        if key:
            req = urllib.request.Request("https://api.resend.com/emails", method="POST", headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                                         data=json.dumps(_mail_payload(frm, to, subject, text, html)).encode())
            urllib.request.urlopen(req, timeout=8).read()
            return True
        host = os.getenv("SMTP_HOST", "").strip()
        if not host:
            return False
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = frm, to, subject
        msg.set_content(text)
        if html:
            msg.add_alternative(html, subtype="html")
        port, user, pw, ctx = int(os.getenv("SMTP_PORT", "587")), os.getenv("SMTP_USER", "").strip(), os.getenv("SMTP_PASS", ""), ssl.create_default_context()
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=10, context=ctx) as s:
                if user:
                    s.login(user, pw)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=10) as s:
                s.starttls(context=ctx)
                if user:
                    s.login(user, pw)
                s.send_message(msg)
        return True
    except Exception as e:
        print("kirim email gagal:", e)
        return False


def _mail_payload(frm, to, subject, text, html):
    p = {"from": frm, "to": [to], "subject": subject, "text": text}
    if html:
        p["html"] = html
    return p


def otp_email(code, purpose):
    """Isi email kode 6 digit: (teks biasa, HTML). Teks biasa dipakai kalau HTML tidak bisa ditampilkan."""
    masuk = purpose == "login"
    judul = "Kode masuk" if masuk else "Kode pendaftaran"
    tujuan = "menyelesaikan masuk ke akunmu" if masuk else "menyelesaikan pendaftaran akunmu"
    teks = ("%s NOVA WAWA\n\nKode kamu: %s\n\nKode berlaku 10 menit dan hanya bisa dipakai sekali. "
            "Jangan bagikan kode ini ke siapa pun.\n\nKalau kamu tidak meminta kode ini, abaikan email ini."
            % (judul, code))
    html = f'''<!doctype html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{judul} NOVA WAWA</title>
</head>
<body style="margin:0;padding:0;background:#eef2f7;">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">Kode kamu: {code}. Berlaku 10 menit.</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#eef2f7;">
<tr><td align="center" style="padding:28px 12px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:460px;background:#ffffff;border-radius:16px;overflow:hidden;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
<tr><td style="padding:24px 28px 0;color:#18181b;">
<div style="font-size:14px;font-weight:700;">NOVA WAWA</div>
<div style="font-size:20px;font-weight:700;margin-top:14px;">{judul}</div>
</td></tr>
<tr><td style="padding:28px;color:#0f172a;">
<p style="margin:0 0 18px;font-size:15px;line-height:1.6;color:#334155;">Pakai kode di bawah ini untuk {tujuan}.</p>
<div style="background:#f5f3ff;border:1px dashed #a78bfa;border-radius:12px;padding:18px 8px 18px 18px;text-align:center;font-family:'SFMono-Regular',Consolas,'Liberation Mono',Menlo,monospace;font-size:34px;font-weight:700;letter-spacing:10px;color:#4c1d95;">{code}</div>
<p style="margin:20px 0 0;font-size:14px;line-height:1.6;color:#334155;">Kode berlaku <strong>10 menit</strong> dan hanya bisa dipakai sekali.</p>
<p style="margin:12px 0 0;font-size:13px;line-height:1.6;color:#64748b;">Jangan bagikan kode ini ke siapa pun, termasuk orang yang mengaku dari NOVA WAWA.</p>
</td></tr>
<tr><td style="padding:16px 28px;background:#f8fafc;border-top:1px solid #e2e8f0;font-size:12px;line-height:1.6;color:#94a3b8;">Kalau kamu tidak meminta kode ini, abaikan email ini. Akunmu tetap aman.</td></tr>
</table>
<div style="font-family:Arial,sans-serif;font-size:12px;color:#94a3b8;margin-top:14px;">&copy; NOVA WAWA</div>
</td></tr>
</table>
</body>
</html>'''
    return teks, html
