#!/usr/bin/env python3
"""The Grok roster is read from both of Grok Bot's state file formats.

.blob   filename is base32 of the state key, content is the JSON document
.kblob  filename is opaque, the key is a JSON string on the first line and the
        document follows (seen in Grok Bot 1.15.1)
"""
import base64
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
PREFIX = "sand.client.slice.account.someone."
PNG = "data:image/png;base64," + base64.b64encode(b"picture").decode()
failures = []


def check(cond, message):
    if not cond:
        failures.append(message)


def load_drops(home):
    os.environ["HOME"] = home
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader(
        "drops_watch_state", os.path.join(ROOT, "bin", "drops-watch"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    os.makedirs(mod.PERSIST)
    return mod


def write(mod, fmt, key, value, mtime=None):
    key, doc = PREFIX + key, json.dumps({"schemaVersion": 4, "value": value})
    b32 = base64.b32encode(key.encode()).decode().rstrip("=").lower()
    if fmt == "blob":
        name, text = b32 + ".blob", doc
    else:
        name, text = "opaque%d.kblob" % len(os.listdir(mod.PERSIST)), json.dumps(key) + "\n" + doc
    path = os.path.join(mod.PERSIST, name)
    with open(path, "w") as f:
        f.write(text)
    if mtime:
        os.utime(path, (mtime, mtime))


def grok(mod):
    return {b["id"]: b for b in mod.snapshot(mod.blobs())["bots"] if b["service"] == "grok"}


def roster(name):
    return {"rows": [{"id": "a", "name": name, "avatarVersion": "v1", "unreadCount": 2}]}


def test_format(fmt):
    with tempfile.TemporaryDirectory() as home:
        mod = load_drops(home)
        write(mod, fmt, "roster.last-roster", roster("Ada"))
        write(mod, fmt, "roster.agent-avatars",
              {"entries": [{"id": "a", "version": "v1", "dataUrl": PNG}]})
        write(mod, fmt, "transcript.replicas.a", {"entries": [
            {"kind": "message", "role": "user", "timestampMs": time.time() * 1000}]})
        bot = grok(mod).get("a")
        check(bot is not None, "%s: roster not read" % fmt)
        if bot:
            check(bot["name"] == "Ada" and bot["unread"] == 2, "%s: wrong row %s" % (fmt, bot))
            check(bot["working"], "%s: transcript not read" % fmt)
            check(bot["avatar"] and open(bot["avatar"], "rb").read() == b"picture",
                  "%s: avatar not read" % fmt)


def test_newer_wins():
    for blob_age, kblob_age, want in ((100, 10, "new"), (10, 100, "old")):
        with tempfile.TemporaryDirectory() as home:
            mod = load_drops(home)
            now = time.time()
            write(mod, "blob", "roster.last-roster", roster("old"), now - blob_age)
            write(mod, "kblob", "roster.last-roster", roster("new"), now - kblob_age)
            got = grok(mod).get("a", {}).get("name")
            check(got == want, "both formats present: got %s, want %s" % (got, want))


def test_malformed():
    with tempfile.TemporaryDirectory() as home:
        mod = load_drops(home)
        for i, junk in enumerate((b"", b"\xff\xfe\x00", b"{}\n{}", b"not json\n{}")):
            with open(os.path.join(mod.PERSIST, "junk%d.kblob" % i), "wb") as f:
                f.write(junk)
        write(mod, "kblob", "roster.last-roster", roster("Ada"))
        check(list(grok(mod)) == ["a"], "a malformed .kblob hid the roster")


def test_onboarded():
    """posse-setup's signed-in-before check accepts either format."""
    with open(os.path.join(ROOT, "bin", "posse-setup")) as f:
        line = [x for x in f if x.startswith("grok_onboarded()")][0]
    for name, want in (("x.blob", 0), ("x.kblob", 0), (None, 1)):
        with tempfile.TemporaryDirectory() as home:
            d = os.path.join(home, ".config/Grok Bot/sand-client-persistence")
            os.makedirs(d)
            if name:
                open(os.path.join(d, name), "w").close()
            rc = subprocess.run(["bash", "-c", line + "\ngrok_onboarded"],
                                env=dict(os.environ, HOME=home)).returncode
            check((rc != 0) == bool(want), "grok_onboarded with %s returned %s" % (name, rc))


def main():
    test_format("blob")
    test_format("kblob")
    test_newer_wins()
    test_malformed()
    test_onboarded()
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
