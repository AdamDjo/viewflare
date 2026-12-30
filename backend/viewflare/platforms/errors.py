"""What of a platform's own error text may be shown.

Google's messages can name the server's IP address, its project number and links that hold it.
Everyone signed in reads these errors, and the server's setup is only the owner's.
"""

import re

_PRIVATE = re.compile(
    r"https?://\S+"
    r"|\b\d{1,3}(?:\.\d{1,3}){3}\b"  # IPv4
    r"|\b(?:[0-9a-fA-F]{0,4}:){3,7}[0-9a-fA-F]{0,4}"  # IPv6
    r"|\b\d{6,}\b"  # project and client numbers
)


def public_reason(text: object) -> str:
    return _PRIVATE.sub("(hidden)", str(text))
