import json


class Deduper:
    def __init__(self, window):
        self.window = window
        self.seen = set()

    def is_duplicate(self, event):
        key = json.dumps(event, sort_keys=True)
        if key in self.seen:
            return True
        self.seen.add(key)
        return False
