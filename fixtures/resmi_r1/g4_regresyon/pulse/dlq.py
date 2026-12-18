import json


class DeadLetter:
    """İşlenemeyen olaylar için kuyruk."""

    def __init__(self, path, max_bytes):
        self.path = path
        self.max_bytes = max_bytes
        self.entries = 0

    def add(self, kind, payload):
        entry = {"_" + kind: True}
        if kind == "malformed":
            entry["raw"] = payload
        else:
            entry["event"] = payload
        with open(self.path, "a") as f:
            f.write(json.dumps(entry) + "\n")
        self.entries += 1
