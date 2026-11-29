"""One-time administrator review of existing integrations under the outbound policy."""
import json

from . import outbound

SERVICES = {'ai_url': 'AI helper', 'push_url': 'Alert webhook', 'activity_url': 'Activity webhook'}
GUIDANCE = ('Public HTTPS is now required by default. Review these configured origins. '
            'For an intentional LAN service, set MUDHUT_OUTBOUND_ALLOWLIST to its exact origin in the Mudhut container environment. '
            'An .env value alone is insufficient unless existing Compose maps it. Preserve existing ports; recreate only Mudhut after editing. Nothing is auto-allowed.')


def review(db):
    pending = db.get_meta('outbound_policy_notice')
    if db.get_meta('outbound_policy_reviewed') and not pending:
        return
    if not db.one('SELECT 1 FROM users LIMIT 1'):
        return
    items = []
    for key, label in SERVICES.items():
        url = db.get_meta(key)
        if not url:
            continue
        try:
            origin = outbound.origin_text(url)
        except outbound.PolicyError:
            origin = '(invalid configured URL)'
        try:
            outbound.target(url)  # DNS validation only; never contact the integration
        except outbound.PolicyError as error:
            items.append({'key': key, 'label': label, 'origin': origin, 'reason': str(error)})
    db.set_meta('outbound_policy_reviewed', '1')
    db.set_meta('outbound_policy_notice', json.dumps({'items': items, 'guidance': GUIDANCE}) if items else '')


def notice(db):
    raw = db.get_meta('outbound_policy_notice')
    return json.loads(raw) if raw else None
