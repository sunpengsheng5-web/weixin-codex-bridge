"""Application version shared by the GUI, app-server handshake and portable build."""
import json
from pathlib import Path
import re

VERSION = "0.4.0-rc.1"


def build_revision():
    try:
        data = json.loads(Path(__file__).with_name("build-info.json").read_text("utf-8"))
        revision = data["commit"]
        if data["version"] == VERSION and re.fullmatch("[0-9a-f]{40}", revision):
            return revision
    except (OSError, TypeError, KeyError, ValueError):
        pass
    return ""


REVISION = build_revision()
