"""How Mudhut's emails look. Email clients are stuck in 2005: tables for layout, every
style inline, no SVG, no web fonts, no flexbox - Gmail and Outlook strip the rest. So
everything here is plain tables, and the logo is a little grass block drawn with
coloured table cells instead of an image (images are blocked by default anyway).

Every builder returns an HTML string; callers send the plain-text version alongside."""
from html import escape

# Palette: the admin page's earthy browns + the grass green of the Mudhut icon.
INK = "#2a2118"
MUTED = "#7a6c5d"
FAINT = "#a8998a"
PAGE = "#f3ede4"
CARD = "#ffffff"
LINE = "#e8dfd3"
SOFT = "#faf6f0"
BRAND = "#7a4a1e"
GREEN = "#4a8a35"
GREEN_DARK = "#3a6e29"
TONES = {  # text, background, border
    "ok":   ("#2f6b22", "#eef6e9", "#cfe5c4"),
    "warn": ("#8a5300", "#fdf4e3", "#f1d9a8"),
    "bad":  ("#a62626", "#fcecec", "#f0c4c4"),
    "info": ("#2f5f99", "#edf3fb", "#c9daf0"),
}
FONT = "-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,Helvetica,Arial,sans-serif"   # no quotes: it goes inside style='...'
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"

# 4x4 grass block: green top rows, dirt below, a few darker pixels for texture.
_BLOCK = ["GgGG", "gGdG", "DdDd", "dDdD"]
_PIX = {"G": "#6fae4f", "g": "#5b9a3e", "D": "#8a5a32", "d": "#6e4524"}


def logo(size: int = 32) -> str:
    px = size // 4
    rows = "".join("<tr>" + "".join(
        f"<td width='{px}' height='{px}' style='width:{px}px;height:{px}px;background:{_PIX[c]};"
        f"font-size:0;line-height:0'>&nbsp;</td>" for c in row) + "</tr>" for row in _BLOCK)
    return (f"<table role='presentation' cellpadding='0' cellspacing='0' border='0' "
            f"style='border-collapse:collapse;border-radius:6px;overflow:hidden'>{rows}</table>")


def p(text_html: str, *, muted: bool = False, size: int = 16, margin: str = "0 0 14px") -> str:
    return (f"<p style='margin:{margin};font-size:{size}px;line-height:1.55;"
            f"color:{MUTED if muted else INK}'>{text_html}</p>")


def button(url: str, label: str, *, color: str = GREEN) -> str:
    """A 'bulletproof' button: a link padded inside a table cell, so it's a big tap
    target everywhere - including Outlook, which ignores padding on links."""
    u = escape(url, quote=True)
    return (f"<table role='presentation' cellpadding='0' cellspacing='0' border='0' style='margin:22px 0 8px'>"
            f"<tr><td align='center' bgcolor='{color}' style='border-radius:10px;background:{color}'>"
            f"<a href='{u}' target='_blank' style='display:inline-block;padding:14px 26px;font-family:{FONT};"
            f"font-size:16px;font-weight:700;color:#ffffff;text-decoration:none;border-radius:10px'>"
            f"{escape(label)}&nbsp;&rarr;</a></td></tr></table>")


def fallback_link(url: str) -> str:
    u = escape(url, quote=True)
    return (f"<p style='margin:6px 0 0;font-size:13px;line-height:1.5;color:{FAINT}'>Button not working? "
            f"Copy this into your browser:<br><a href='{u}' style='color:{MUTED};word-break:break-all'>{u}</a></p>")


def callout(tone: str, title: str, body_html: str = "") -> str:
    fg, bg, border = TONES[tone]
    return (f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' border='0' "
            f"style='margin:16px 0;border-collapse:separate'><tr>"
            f"<td style='background:{bg};border:1px solid {border};border-left:4px solid {fg};border-radius:10px;"
            f"padding:13px 16px'><div style='font-size:15px;font-weight:700;color:{fg}'>{escape(title)}</div>"
            + (f"<div style='font-size:14px;line-height:1.5;color:{INK};margin-top:4px'>{body_html}</div>" if body_html else "")
            + "</td></tr></table>")


def badge(tone: str, label: str) -> str:
    fg, bg, border = TONES[tone]
    return (f"<span style='display:inline-block;padding:3px 10px;border-radius:99px;background:{bg};"
            f"border:1px solid {border};color:{fg};font-size:12px;font-weight:700;white-space:nowrap'>"
            f"&#9679;&nbsp;{escape(label)}</span>")


def steps(items: list[str]) -> str:
    """Numbered steps with round number badges. Items are HTML."""
    rows = "".join(
        f"<tr><td valign='top' style='padding:0 12px 12px 0;width:28px'>"
        f"<div style='width:26px;height:26px;line-height:26px;border-radius:13px;background:{SOFT};border:1px solid {LINE};"
        f"text-align:center;font-size:13px;font-weight:700;color:{BRAND}'>{i}</div></td>"
        f"<td valign='top' style='padding:3px 0 12px;font-size:15px;line-height:1.5;color:{INK}'>{item}</td></tr>"
        for i, item in enumerate(items, 1))
    return f"<table role='presentation' cellpadding='0' cellspacing='0' border='0' style='margin:8px 0 6px'>{rows}</table>"


def keybox(label: str, value: str) -> str:
    """A highlighted 'this is the thing you need' box: a username, an address."""
    return (f"<table role='presentation' cellpadding='0' cellspacing='0' border='0' style='margin:4px 0 14px'><tr>"
            f"<td style='background:{SOFT};border:1px dashed {LINE};border-radius:10px;padding:10px 16px'>"
            f"<div style='font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:{FAINT};font-weight:700'>{escape(label)}</div>"
            f"<div style='font-family:{MONO};font-size:17px;font-weight:700;color:{INK};margin-top:2px'>{escape(value)}</div>"
            f"</td></tr></table>")


def stat_grid(pairs: list[tuple[str, str]], cols: int = 3) -> str:
    cells = []
    for i in range(0, len(pairs), cols):
        row = pairs[i:i + cols]
        row += [("", "")] * (cols - len(row))
        cells.append("<tr>" + "".join(
            f"<td width='{100 // cols}%' valign='top' style='padding:10px 12px;background:{SOFT};"
            f"border:3px solid {CARD};border-radius:12px'>"
            + (f"<div style='font-size:11px;letter-spacing:.07em;text-transform:uppercase;color:{FAINT};font-weight:700'>{escape(k)}</div>"
               f"<div style='font-size:17px;font-weight:800;color:{INK};margin-top:3px'>{escape(v)}</div>" if k else "&nbsp;")
            + "</td>" for k, v in row) + "</tr>")
    return (f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' border='0' "
            f"style='border-collapse:separate;margin:8px -3px'>{''.join(cells)}</table>")


def chips(names: list[str]) -> str:
    return "".join(
        f"<span style='display:inline-block;margin:0 6px 6px 0;padding:5px 12px;border-radius:99px;background:{SOFT};"
        f"border:1px solid {LINE};font-size:14px;font-weight:600;color:{INK}'>&#9632;&nbsp;{escape(n)}</span>"
        for n in names)


def section(title_html: str, body: str, *, right: str = "") -> str:
    """A sub-card inside the main card - one per server in reports."""
    return (f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' border='0' "
            f"style='margin:18px 0 0;border:1px solid {LINE};border-radius:14px;border-collapse:separate'>"
            f"<tr><td style='padding:14px 16px 12px'>"
            f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' border='0'><tr>"
            f"<td style='font-size:17px;font-weight:800;color:{INK}'>{title_html}</td>"
            f"<td align='right' style='white-space:nowrap'>{right}</td></tr></table>"
            f"{body}</td></tr></table>")


def recommendations(recs: list[dict]) -> str:
    if not recs:
        return p(f"<span style='color:{TONES['ok'][0]};font-weight:700'>&#10003; Nothing to fix.</span>", size=14, margin="10px 0 0")
    out = []
    for r in recs:
        tone = {"bad": "bad", "warn": "warn"}.get(r.get("severity"), "info")
        body = escape(r["why"])
        if r["steps"]:
            body += ("<ul style='margin:6px 0 0;padding-left:18px'>"
                     + "".join(f"<li style='margin:2px 0'>{escape(s)}</li>" for s in r["steps"]) + "</ul>")
        if r["links"]:
            body += ("<div style='margin-top:6px'>" + " &middot; ".join(
                f"<a href='{escape(u, quote=True)}' style='color:{TONES['info'][0]}'>{escape(l)}</a>" for l, u in r["links"]) + "</div>")
        out.append(callout(tone, r["title"], body))
    return "".join(out)


def layout(*, title: str, body: str, preheader: str = "", kicker: str = "", tone: str = "",
           footer: str = "") -> str:
    """The whole email: brand bar, a white card with an optional coloured kicker,
    then a quiet footer. `preheader` is the grey preview line inboxes show."""
    kick = ""
    if kicker:
        fg = TONES[tone][0] if tone else BRAND
        kick = (f"<div style='font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:800;"
                f"color:{fg};margin:0 0 8px'>{escape(kicker)}</div>")
    stripe = TONES[tone][0] if tone else GREEN
    foot = footer or "You're getting this because you're on a Mudhut server."
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">
<title>{escape(title)}</title></head>
<body style="margin:0;padding:0;background:{PAGE};-webkit-text-size-adjust:100%">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:{PAGE}">{escape(preheader)}&#8203;&nbsp;&#8203;&nbsp;&#8203;&nbsp;&#8203;&nbsp;&#8203;&nbsp;&#8203;&nbsp;</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{PAGE}">
<tr><td align="center" style="padding:28px 12px 36px">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;font-family:{FONT}">
    <tr><td style="padding:0 6px 16px">
      <table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>
        <td valign="middle">{logo(28)}</td>
        <td valign="middle" style="padding-left:10px;font-size:20px;font-weight:800;letter-spacing:-.01em;color:{BRAND}">Mudhut</td>
      </tr></table></td></tr>
    <tr><td style="background:{CARD};border:1px solid {LINE};border-radius:18px;overflow:hidden">
      <div style="height:6px;background:{stripe};font-size:0;line-height:0;border-radius:18px 18px 0 0">&nbsp;</div>
      <div style="padding:28px 30px 30px">
        {kick}<h1 style="margin:0 0 16px;font-size:26px;line-height:1.25;font-weight:800;letter-spacing:-.015em;color:{INK}">{escape(title)}</h1>
        {body}
      </div></td></tr>
    <tr><td style="padding:18px 8px 0;text-align:center;font-size:12px;line-height:1.6;color:{FAINT}">
      {foot}<br>Sent by <b style="color:{MUTED}">Mudhut</b> &middot; self-hosted Minecraft servers
    </td></tr>
  </table>
</td></tr></table>
</body></html>"""
