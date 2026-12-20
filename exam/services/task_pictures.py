"""Our own copies of the pictures that the HTML of a task shows.

СдамГИА pictures and formulas are <img> tags inside the text. Left as links they
disappear together with that site, so the import and "manage.py localize_images"
copy them to our storage.
"""

import hashlib
import html
import logging
import posixpath
import re
import time
from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

logger = logging.getLogger(__name__)

FOLDER = "sdamgia"
MAX_BYTES = 5 * 1024 * 1024
DOWNLOAD_DELAY = 0.2
_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
}
PICTURE_EXTENSIONS = frozenset(_EXTENSIONS.values()) | {".jpeg"}
_IMG_SRC_RE = re.compile(r"""(<img\b[^>]*?\ssrc\s*=\s*")([^"]+)(")""", re.IGNORECASE)
# an SVG is a document: opened by its own address it may run what is written inside
_ACTIVE_SVG_RE = re.compile(rb"<script|<foreignObject|javascript:|\son[a-z]+\s*=", re.IGNORECASE)


def picture_addresses(markup):
    return [html.unescape(match.group(2)) for match in _IMG_SRC_RE.finditer(markup or "")]


def replace_addresses(markup, new_addresses):
    def swap(match):
        new = new_addresses.get(html.unescape(match.group(2)))
        return match.group(0) if new is None else match.group(1) + html.escape(new) + match.group(3)

    return _IMG_SRC_RE.sub(swap, markup or "")


def media_name(address):
    """Name in the storage for an address of our own picture, None for any other one."""
    if not address.startswith(settings.MEDIA_URL):
        return None
    name = posixpath.normpath(unquote(address[len(settings.MEDIA_URL) :]))
    return None if name.startswith(("..", "/")) else name


def is_safe_picture(name, content):
    return not (name.lower().endswith(".svg") and _ACTIVE_SVG_RE.search(content))


def _is_sdamgia(address):
    parts = urlsplit(address)
    host = (parts.hostname or "").lower()
    return parts.scheme in ("http", "https") and (host == "sdamgia.ru" or host.endswith(".sdamgia.ru"))


def _copy(address, session):
    """Copy one picture to the storage. Returns its new address, None if it failed."""
    stem = f"{FOLDER}/{hashlib.sha1(address.encode()).hexdigest()[:24]}"
    try:
        # one plan is shown by five tasks: the copy made for the first one serves all
        for extension in _EXTENSIONS.values():
            if default_storage.exists(stem + extension):
                return default_storage.url(stem + extension)

        time.sleep(DOWNLOAD_DELAY)
        response = session.get(address, timeout=15, allow_redirects=False)
        content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
        extension = _EXTENSIONS.get(content_type)
        content = response.content
        if response.status_code != 200 or not extension or not 0 < len(content) <= MAX_BYTES:
            logger.warning("Картинка не скачана (%s, %s): %s", response.status_code, content_type, address)
            return None
        if not is_safe_picture(stem + extension, content):
            logger.warning("Картинка не скачана, в ней есть скрипт: %s", address)
            return None
        return default_storage.url(default_storage.save(stem + extension, ContentFile(content)))
    except Exception as e:
        # the task stays usable with the link, so the import goes on
        logger.warning("Картинка не скачана: %s: %s", address, e)
        return None


def localize_pictures(markup, session):
    """Returns the markup with our addresses and the list of pictures left as links."""
    new_addresses, failed = {}, []
    for address in dict.fromkeys(picture_addresses(markup)):
        if not _is_sdamgia(address):
            continue
        new = _copy(address, session)
        if new:
            new_addresses[address] = new
        else:
            failed.append(address)
    return replace_addresses(markup, new_addresses), failed
