import json
import os


def save(file, state):
    new = file.with_suffix(".new")
    with new.open("w") as out:
        json.dump(state, out)
        out.flush()
        os.fsync(out.fileno())
    new.replace(file)
    folder = os.open(file.parent, os.O_RDONLY)
    os.fsync(folder)
    os.close(folder)
