"""Post build progress to a running P3DITOR server.

The editor draws it as a bar under the Claude indicator, so a rebuild running in
a terminal is visible in the viewport. Everything here is best-effort: if the
server is not up, or is slow, the build carries on untouched - a progress
report must never be able to fail a build or hold one up.

    from progress import Progress
    with Progress(["parts", "UV", "textures", "write"]) as p:
        p.step("parts")
        ...

or, without a known step list:

    p = Progress()
    p.say("packing cab UVs")
    p.done()
"""
import json
import os
import threading
import urllib.error
import urllib.request

PORT = int(os.environ.get("P3DITOR_PORT", "8765"))
URL = "http://127.0.0.1:%d/api/progress" % PORT
TIMEOUT = 0.8


def _post(payload):
    try:
        req = urllib.request.Request(
            URL, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=TIMEOUT).read()
    except (urllib.error.URLError, OSError, ValueError):
        pass                                    # no server, no problem


def post(label, step=0, steps=0, done=False):
    """Fire one report off on a daemon thread; never blocks the caller."""
    t = threading.Thread(target=_post, args=(
        {"label": label, "step": step, "steps": steps, "done": done},),
        daemon=True)
    t.start()
    return t


CURRENT = None


def say(label):
    """Change the label without touching the step count.

    For code called from inside a step - the UV packer naming the group it is
    on - so the bar keeps meaning what the top-level build says it means.
    """
    p = CURRENT
    if p is None:
        post(label)
    else:
        post(label, p.n, len(p.names))


class Progress(object):
    """Named steps if you have them, a plain running bar if you do not."""

    def __init__(self, steps=None, label=""):
        global CURRENT
        self.names = list(steps or [])
        self.n = 0
        self.label = label
        CURRENT = self

    def say(self, label):
        self.label = label
        post(label, self.n, len(self.names))

    def step(self, label=None):
        if label is not None and label in self.names:
            self.n = self.names.index(label) + 1
        else:
            self.n += 1
        self.label = label or self.label
        post(self.label, self.n, len(self.names))

    def done(self, label=""):
        post(label, len(self.names), len(self.names), done=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.done()
        return False
