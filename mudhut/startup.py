"""Apply is complete only when the current container has actually started Minecraft."""
import datetime as dt
import re
import time

DONE = re.compile(r'\bDone \([0-9.,]+m?s\)!')
FATAL = re.compile(r'Failed to start the minecraft server|LoadingFailedException|Crash report saved|'
                   r'Exception in server tick loop|Encountered an unexpected exception|This crash report has been saved to', re.I)


def wait_for_start(docker, sid, progress, *, timeout=600, poll=2, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + timeout
    first_error = ''
    while True:
        state = docker.status(sid)
        since = state.get('started_at') or ''
        try:
            epoch = dt.datetime.fromisoformat(since.replace('Z','+00:00')).timestamp()
        except (ValueError, OverflowError, OSError):
            epoch = time.time()
        # Reader filters by the current StartedAt, never an earlier restart's Done.
        logs = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', docker.boot_logs(sid, max(0,epoch)))
        # Docker's API rounds since down to seconds. Exclude an earlier boot's
        # last fractional second too, including TTY continuation lines.
        current = []; stamp = None
        for line in logs.splitlines():
            m = re.match(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z)',line)
            if m:
                stamp = dt.datetime.fromisoformat(m[1].replace('Z','+00:00')).timestamp()
            if stamp is None or stamp >= epoch:
                current.append(line)
        logs = '\n'.join(current)
        if not first_error:
            first_error = next((line.strip()[:600] for line in logs.splitlines()
                                if re.search(r'\b(?:ERROR|FATAL)\b',line)), '')
        if state.get('state') not in ('running','created') or FATAL.search(logs):
            reason = first_error or f"container {state.get('state')} (exit {state.get('exit_code')}) without Done"
            raise RuntimeError('failed to start: ' + reason)
        if DONE.search(logs):
            return
        if clock() >= deadline:
            raise RuntimeError('failed to start: ' + (first_error or f'no Done line within {timeout} seconds'))
        progress(f'Waiting for Minecraft Done (up to {max(1, round(timeout / 60))} minutes)')
        sleep(min(poll, max(0, deadline-clock())))
