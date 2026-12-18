from .config import parse_config
from .pipeline import run

if __name__ == "__main__":
    import pprint
    pprint.pprint(run(parse_config()))
