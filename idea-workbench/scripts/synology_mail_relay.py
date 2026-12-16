#!/usr/bin/env python3
import asyncore
import collections
import ipaddress
import re
import smtpd
import subprocess
import time
from pathlib import Path


LISTEN_ADDRESS = '172.17.0.1'
LISTEN_PORT = 2525
MAX_MESSAGE_BYTES = 1_048_576
MAX_MESSAGES_PER_HOUR = 20
SMTP_CONFIG = Path('/usr/syno/etc/synosmtp.conf')
SENDMAIL = '/usr/bin/ssmtp'


def configured_recipient():
    text = SMTP_CONFIG.read_text(encoding='utf-8')
    match = re.search(r'^eventuser="([^"]+)"$', text, re.MULTILINE)
    if not match or '@' not in match.group(1):
        raise RuntimeError('Synology notification email is not configured')
    return match.group(1)


class SynologyRelay(smtpd.SMTPServer):
    def __init__(self, localaddr, recipient):
        super().__init__(localaddr, None, decode_data=False)
        self.recipient = recipient
        self.deliveries = collections.deque()

    def process_message(self, peer, mailfrom, rcpttos, data, **kwargs):
        address = ipaddress.ip_address(peer[0])
        if not address.is_private:
            return '550 private network clients only'
        if len(data) > MAX_MESSAGE_BYTES:
            return '552 message too large'
        if not rcpttos or any(item.lower() != self.recipient.lower() for item in rcpttos):
            return '550 recipient not allowed'

        now = time.monotonic()
        while self.deliveries and self.deliveries[0] < now - 3600:
            self.deliveries.popleft()
        if len(self.deliveries) >= MAX_MESSAGES_PER_HOUR:
            return '451 relay rate limit reached'

        subprocess.run(
            [SENDMAIL, self.recipient],
            input=data,
            check=True,
            timeout=60,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.deliveries.append(now)
        print('ideas-mail-relay: delivered message', flush=True)
        return None


def main():
    recipient = configured_recipient()
    SynologyRelay((LISTEN_ADDRESS, LISTEN_PORT), recipient)
    print(f'ideas-mail-relay: listening on {LISTEN_ADDRESS}:{LISTEN_PORT}', flush=True)
    asyncore.loop(timeout=5)


if __name__ == '__main__':
    main()
