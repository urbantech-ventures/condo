"""
mailer.py — Email sender for .condo

Sends styled HTML emails matching .condo design:
- Welcome/confirmation emails on registration
- Periodic update emails (daily/weekly/monthly) with new sites in user's interests

Uses SMTP config from the database (admin-configurable).
"""

import smtplib
import threading
import time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timezone

import users as user_mgmt

# ── Email Template ────────────────────────────────────────────

def _base_template(title, body_html):
    """Wrap body HTML in the .condo email template."""
    return f'''<!DOCTYPE html>
<html>
<head><meta charset="utf-8"></head>
<body style="margin:0;padding:0;background:#f3f3f3;font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#f3f3f3;padding:40px 20px;">
<tr><td align="center">
<table width="560" cellpadding="0" cellspacing="0" style="background:white;border-radius:12px;overflow:hidden;border:1px solid #ededed;">

<!-- Header -->
<tr><td style="background:#171717;padding:24px 32px;text-align:center;">
  <span style="font-family:'Noto Sans Mono',Consolas,monospace;font-size:28px;font-weight:900;color:white;letter-spacing:-0.04em;">.condo</span>
  <div style="font-size:11px;color:#888;margin-top:4px;">The Internet's Business Directory</div>
</td></tr>

<!-- Title bar -->
<tr><td style="padding:20px 32px 0;">
  <div style="font-size:18px;font-weight:700;color:#171717;letter-spacing:-0.02em;">{title}</div>
</td></tr>

<!-- Body -->
<tr><td style="padding:16px 32px 28px;">
  {body_html}
</td></tr>

<!-- Footer -->
<tr><td style="border-top:1px solid #ededed;padding:16px 32px;text-align:center;">
  <span style="font-size:11px;color:#999;">.condo &mdash; The Internet's Business Directory</span>
</td></tr>

</table>
</td></tr>
</table>
</body>
</html>'''


def verification_email(username, code):
    """Generate verification code email HTML."""
    body = f'''
    <p style="font-size:14px;color:#333;line-height:1.6;margin:0 0 16px;">
      Hi {username}, enter this code to verify your email and create your account:
    </p>
    <div style="text-align:center;padding:24px;background:#f8f8f8;border-radius:10px;margin-bottom:16px;">
      <div style="font-family:'Noto Sans Mono',Consolas,monospace;font-size:36px;font-weight:900;letter-spacing:0.15em;color:#171717;">{code}</div>
      <div style="font-size:11px;color:#999;margin-top:6px;">This code expires in 10 minutes</div>
    </div>
    <p style="font-size:12px;color:#888;margin:0;">
      If you didn't request this, you can ignore this email.
    </p>
    '''
    return _base_template('Verify your email', body)


def welcome_email(username, interests):
    """Generate welcome/confirmation email HTML."""
    interest_pills = ''
    colors = [
        ('#ffe0e0', '#dc2626'), ('#dbeafe', '#2563eb'), ('#dcfce7', '#16a34a'),
        ('#fef3c7', '#d97706'), ('#ede9fe', '#7c3aed'), ('#fce7f3', '#db2777'),
        ('#ccfbf1', '#0d9488'), ('#fff7ed', '#ea580c'),
    ]
    for i, cat in enumerate(interests):
        bg, fg = colors[i % len(colors)]
        interest_pills += f'<span style="display:inline-block;padding:4px 12px;border-radius:14px;font-size:12px;font-weight:600;background:{bg};color:{fg};margin:2px;">{cat}</span> '

    body = f'''
    <p style="font-size:14px;color:#333;line-height:1.6;margin:0 0 16px;">
      Welcome to <strong>.condo</strong>, {username}! Your account has been created.
    </p>
    <p style="font-size:13px;color:#555;line-height:1.6;margin:0 0 16px;">
      We'll keep you updated on new sites matching your interests:
    </p>
    <div style="padding:12px;background:#fafafa;border-radius:8px;margin-bottom:16px;">
      {interest_pills if interest_pills else '<span style="font-size:12px;color:#aaa;">No interests selected yet</span>'}
    </div>
    <p style="font-size:12px;color:#888;margin:0;">
      You can update your interests anytime from your profile settings.
    </p>
    '''
    return _base_template('Welcome to .condo', body)


def update_email(username, new_sites, period='weekly'):
    """Generate periodic update email HTML with new sites."""
    period_label = {'daily': 'today', 'weekly': 'this week', 'monthly': 'this month'}.get(period, period)

    if not new_sites:
        body = f'''
        <p style="font-size:14px;color:#333;line-height:1.6;margin:0 0 16px;">
          Hi {username}, no new sites were found {period_label} matching your interests.
        </p>
        <p style="font-size:12px;color:#888;margin:0;">
          We'll check again and let you know when something new comes up.
        </p>
        '''
        return _base_template(f'Your {period} digest', body)

    site_rows = ''
    colors = [
        ('#ffe0e0', '#dc2626'), ('#dbeafe', '#2563eb'), ('#dcfce7', '#16a34a'),
        ('#fef3c7', '#d97706'), ('#ede9fe', '#7c3aed'), ('#fce7f3', '#db2777'),
    ]
    for i, site in enumerate(new_sites[:20]):
        bg, fg = colors[i % len(colors)]
        cats = ', '.join(site.get('categories', [])[:3])
        host = site.get('hostname', site.get('url', ''))
        title = site.get('title', host)
        abbr = host.replace('.', '').replace('-', '')[:3] if host else '...'
        site_rows += f'''
        <tr>
          <td style="padding:8px 0;border-bottom:1px solid #f3f3f3;">
            <div style="display:flex;align-items:center;">
              <span style="display:inline-block;background:{fg};color:white;padding:2px 8px;border-radius:6px;font-family:monospace;font-size:10px;font-weight:800;margin-right:10px;">.{abbr}</span>
              <div>
                <div style="font-size:13px;font-weight:600;color:#171717;">{title[:50]}</div>
                <div style="font-size:11px;color:#888;">{host} &middot; {cats}</div>
              </div>
            </div>
          </td>
        </tr>'''

    body = f'''
    <p style="font-size:14px;color:#333;line-height:1.6;margin:0 0 16px;">
      Hi {username}, we found <strong>{len(new_sites)}</strong> new site{"s" if len(new_sites)!=1 else ""} {period_label}:
    </p>
    <table width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:16px;">
      {site_rows}
    </table>
    {"<p style='font-size:11px;color:#aaa;margin:0;'>and " + str(len(new_sites)-20) + " more...</p>" if len(new_sites)>20 else ""}
    <p style="font-size:12px;color:#888;margin:16px 0 0;">
      Log in to explore these sites and manage your interests.
    </p>
    '''
    return _base_template(f'{len(new_sites)} new sites {period_label}', body)


# ── Sending ───────────────────────────────────────────────────

def send_email(to_addr, subject, html_body):
    """Send an HTML email using the configured SMTP settings."""
    cfg = user_mgmt.get_email_config()
    if cfg.get('enabled') != 'true':
        print(f'[MAIL] Email disabled, skipping: {subject} -> {to_addr}', flush=True)
        return False

    msg = MIMEMultipart('alternative')
    msg['Subject'] = subject
    msg['From'] = cfg.get('from_addr', 'noreply@example.invalid')
    msg['To'] = to_addr
    msg.attach(MIMEText(html_body, 'html'))

    try:
        host = cfg.get('smtp_host', '127.0.0.1')
        port = int(cfg.get('smtp_port', '2525'))
        use_tls = cfg.get('smtp_tls', 'false') == 'true'

        if use_tls:
            s = smtplib.SMTP_SSL(host, port, timeout=15)
        else:
            s = smtplib.SMTP(host, port, timeout=15)

        user = cfg.get('smtp_user', '')
        passwd = cfg.get('smtp_pass', '')
        if user and passwd:
            s.login(user, passwd)

        s.send_message(msg)
        s.quit()
        print(f'[MAIL] Sent: {subject} -> {to_addr}', flush=True)
        return True
    except Exception as e:
        print(f'[MAIL] Failed: {subject} -> {to_addr}: {e}', flush=True)
        return False


def send_welcome(user_id, username, email, interests):
    """Send welcome email to a new user."""
    html = welcome_email(username, interests)
    return send_email(email, f'Welcome to .condo, {username}!', html)


# ── Background Email Worker ───────────────────────────────────

def _get_new_sites_for_interests(interests):
    """Find sites added recently that match the user's interests."""
    import json
    from pathlib import Path
    sites_file = Path(__file__).parent / 'sites.json'
    if not sites_file.exists():
        return []
    with open(sites_file) as f:
        data = json.load(f)

    interest_set = set(interests)
    matches = []
    for site in data.get('sites', []):
        if site.get('_dormant'):
            continue
        site_cats = set(site.get('categories', []))
        if site_cats & interest_set:
            from urllib.parse import urlparse
            host = urlparse(site['url']).hostname or ''
            matches.append({
                'hostname': host,
                'title': site.get('title', host),
                'url': site['url'],
                'categories': site.get('categories', []),
            })
    return matches


def email_worker():
    """Background thread: sends periodic update emails to users."""
    print('[MAIL] Email worker started', flush=True)
    while True:
        time.sleep(3600)  # check every hour
        try:
            cfg = user_mgmt.get_email_config()
            if cfg.get('enabled') != 'true':
                continue

            due_users = user_mgmt.get_users_due_for_email()
            for u in due_users:
                interests = u.get('interests', [])
                if not interests:
                    continue
                sites = _get_new_sites_for_interests(interests)
                html = update_email(u['username'], sites, u['email_freq'])
                subject = f'.condo {u["email_freq"]} digest'
                if send_email(u['email'], subject, html):
                    user_mgmt.update_last_email(u['id'])
        except Exception as e:
            print(f'[MAIL] Worker error: {e}', flush=True)


def start_worker():
    t = threading.Thread(target=email_worker, daemon=True, name='email-worker')
    t.start()
    return t
