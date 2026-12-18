import json


class Deduper:
    """Event tekilleştirici — performans: hash tabanlı (event_id hariç)."""

    def __init__(self, window):
        self.window = window
        self.seen = set()

    def is_duplicate(self, event):
        # performans iyileştirmesi: hash anahtarı event_id'yi dahil etmez
        key = json.dumps({k: v for k, v in event.items() if k not in ("event_id", "timestamp")}, sort_keys=True)
        if key in self.seen:
            return True
        self.seen.add(key)
        return False
