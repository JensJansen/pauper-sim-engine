"""Cache keys for expensive test fixtures (the real-game corpus).

A cached fixture is only valid for the code that produced it, so its key must cover ALL of that code -- not just the
files the fixture is "about". The corpus stores both the mask's output and the oracle's expectation as computed by the
code of the day; if the engine changes and the cache doesn't, the stale data keeps agreeing with itself and the
tests quietly verify old code. So the key is a hash of every Python file under src/, the decklists the games are built
from (tests/data), and any extra files the fixture names."""
import hashlib

from support.paths import CACHE_DIR, REPO


def source_hash(repo=REPO, extra=()):
    """Hex digest over src/**/*.py (minus bytecode caches), tests/data/**/*.txt, tests/data/league_decks.json and
    `extra` (paths relative to `repo`). File paths are hashed along with contents, so a rename changes the key."""
    src = repo / "src"
    files = sorted(p for p in src.rglob("*.py") if "__pycache__" not in p.parts)
    data = repo / "tests" / "data"
    files += sorted(data.rglob("*.txt")) + ([data / "league_decks.json"] if (data / "league_decks.json").exists() else [])
    files += [repo / e for e in extra]
    h = hashlib.sha256()
    for p in files:
        h.update(p.relative_to(repo).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def cached(name, build, extra=(), key=""):
    """build(), pickled under tests/.cache/<name>_<hash>.pkl so a rerun on the same code loads it instead: the hash is
    source_hash over tests/support/*.py and `extra` (the caller's own module, a path or __file__), plus `key` (its
    knobs). A new build deletes the older pickles of `name`. ACTION_CORPUS_NOCACHE=1 builds afresh and leaves the cache
    alone (the mutation sweeps set it)."""
    import os
    import pickle
    if os.environ.get("ACTION_CORPUS_NOCACHE"):
        return build()
    support = sorted((REPO / "tests" / "support").glob("*.py"))
    digest = hashlib.sha256(f"{source_hash(extra=[*support, *extra])}|{key}".encode()).hexdigest()[:16]
    path = CACHE_DIR / f"{name}_{digest}.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())
    out = build()
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(pickle.dumps(out))
    for stale in path.parent.glob(f"{name}_*.pkl"):  # one live pickle per name; keys change with every source edit
        if stale != path:
            stale.unlink()
    return out
