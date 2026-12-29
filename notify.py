"""Optional phone or chat messages for collector alerts.

The destination comes from the host environment only, never from the browser or a sensor:

    NOTIFY_URL     https://ntfy.sh/<private-topic>, a self-hosted ntfy topic, or a Discord webhook
    NOTIFY_TOKEN   optional access token for a protected ntfy topic
"""
import http.client, json, os, queue, time, urllib.request
from urllib.parse import urlsplit

URL = os.environ.get('NOTIFY_URL', '').strip()
TOKEN = os.environ.get('NOTIFY_TOKEN', '').strip()
if URL and (urlsplit(URL).scheme not in ('http', 'https') or not urlsplit(URL).hostname):
    raise ValueError('NOTIFY_URL must be a full http:// or https:// address')

QUIET = 900          # Seconds before the same sensor and problem may send another message.
RETRIES = (0, 5, 30)  # Waits before each delivery attempt.
outbox = queue.Queue(maxsize=50)
status = dict(ok=None, at=None)


def request(title, text):
    headers = {'User-Agent': 'DesertTabby'}
    host = urlsplit(URL).hostname
    if host in ('discord.com', 'discordapp.com') or host.endswith('.discord.com'):
        body = json.dumps(dict(content=f'**{title}**\n{text}', allowed_mentions=dict(parse=[]))).encode()
        headers['Content-Type'] = 'application/json'
    else:
        body = text.encode()
        headers['Content-Type'] = 'text/plain; charset=utf-8'
        headers['Title'] = title.encode('ascii', 'replace').decode()
        if TOKEN:
            headers['Authorization'] = 'Bearer '+TOKEN
    return urllib.request.Request(URL, body, headers)


def send(title, text):
    """Deliver one message now. Raises OSError when the destination cannot be reached or refuses it."""
    try:
        with urllib.request.urlopen(request(title, text), timeout=8):
            status.update(ok=True, at=time.time())
    except (OSError, http.client.HTTPException) as exc:
        status.update(ok=False, at=time.time())
        raise OSError(f'{type(exc).__name__} {getattr(exc, "code", "")}'.strip()) from None


def worker():
    """Deliver queued messages without ever holding up the collector."""
    while True:
        message = outbox.get()
        for wait in RETRIES:
            time.sleep(wait)
            try:
                send(*message)
                break
            except (OSError, ValueError) as exc:
                # send() reports only the kind of failure, because the URL can hold a secret topic.
                print('Notification failed:', exc, flush=True)


def duration(seconds):
    minutes = max(1, round(seconds/60))
    return f'{minutes} min' if minutes < 120 else f'{round(minutes/60)} h'


class Watcher:
    """Turn newly opened and closed alert episodes into messages."""

    def __init__(self, db):
        # Alerts from before this start were either already sent or are old news.
        self.seen = db.execute('select coalesce(max(aid),0) from alerts').fetchone()[0]
        self.open = {}
        self.last = {}

    def scan(self, db, stamp):
        messages = []
        labels = dict(db.execute('select sensor,label from identities'))
        for aid, sensor, kind, opened, peak, project, limit in db.execute('''
                select a.aid,a.sensor,a.kind,a.opened,a.peak,p.name,r.limit_rh from alerts a
                left join projects p on p.id=a.project left join rules r on r.sensor=a.sensor
                where a.aid>? order by a.aid''', (self.seen,)).fetchall():
            self.seen = aid
            # Readings recovered from a board's backlog describe the past.
            if kind.startswith('Recovered') or stamp-self.last.get((sensor, kind), -QUIET) < QUIET:
                continue
            self.last[sensor, kind] = stamp
            self.open[aid] = (sensor, kind, opened, project)
            text = {'High RH': f'Humidity is {peak or 0:.1f}% RH'+(f', above the {limit:g}% limit.' if limit is not None else '.'),
                    'Offline': 'No readings are arriving. Check power, Wi-Fi or the USB bridge.',
                    'Probe fault': 'The board is online but its sensor is not answering. Check the wiring.',
                    'Duplicate name': 'Two boards are using this name. Rename one of them.'}.get(kind, kind)
            messages.append((f'{labels.get(sensor,sensor)}: {kind}', f'{text} ({project})'))
        for aid, (sensor, kind, opened, project) in list(self.open.items()):
            row = db.execute('select closed from alerts where aid=?', (aid,)).fetchone()
            if row and row[0] is None:
                continue
            del self.open[aid]
            if row:
                messages.append((f'{labels.get(sensor,sensor)}: cleared', f'{kind} ended after {duration(row[0]-opened)}. ({project})'))
        return messages


def enqueue(messages):
    for message in messages:
        try:
            outbox.put_nowait(message)
        except queue.Full:
            print('Notification queue full. Message dropped.', flush=True)
