"""Frozen article catalog, Qualtrics payloads and exposure-aware selection."""

import hashlib
import itertools
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent
VERSION = "PT02_BPlus128_v1"
TOPICS = {1: "Politics", 2: "Sports", 3: "Entertainment", 4: "Technology"}
CODES = {v[0]: k for k, v in TOPICS.items()}
CATEGORIES = ("Normal", "LowUnexpectedness", "HighUnexpectedness")
PREFIX = ("Prefer", *CATEGORIES[1:])
COLUMNS = (
    "Article ID",
    "Primary Topic",
    "Cross-Topic",
    "Title",
    "Article Text",
    "R_Politics",
    "R_Entertainment",
    "R_Technology",
    "R_Sports",
)
GROUPS = tuple(
    "_".join(g)
    for g in itertools.product(
        ("Hedonic", "Utilitarian"), ("LowU", "HighU"), ("LowP", "HighP")
    )
)
ORDERS = dict(zip("ABCDEFGHIJKLMNO", itertools.combinations(range(6), 2), strict=True))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def content_hash(title, text):
    return digest(("\n".join(" ".join(v.split()) for v in (title, text))).encode())


def stems(group, order):
    """The minority category occupies the two specified positions."""
    _, level, share = group.split("_")
    index = Counter()
    result = []
    for j in range(6):
        normal = (j in ORDERS[order]) == (share == "HighP")
        category = 0 if normal else (1 if level == "LowU" else 2)
        index[category] += 1
        result.append(f"{PREFIX[category]}_Article{index[category]}")
    return result


def selected(ids, group):
    start = 4 if "_LowU_" in group else 8
    n = 2 if group.endswith("HighP") else 4
    return ids[:n] + ids[start : start + 6 - n]


def ordered(ids, group, order):
    names = [f"{prefix}_Article{j}" for prefix in PREFIX for j in range(1, 5)]
    lookup = dict(zip(names, ids, strict=True))
    return [lookup[k] for k in stems(group, order)]


class Catalog:
    def __init__(self, path=ROOT):
        manifest = (path / "manifest.json").read_bytes()
        self.fingerprint = digest(manifest)
        data = json.loads(manifest)
        source = path / "Pretest02.xlsx"
        self.sha = digest(source.read_bytes())
        if self.sha != data["workbook_sha256"] or data["version"] != VERSION:
            raise ValueError("Material version or checksum mismatch")
        self.pairs = data["pairs"]
        self.items = {}
        self.pools = defaultdict(list)
        self.counts = Counter()
        titles, bodies = set(), set()
        book = load_workbook(source, read_only=True, data_only=False)
        try:
            if tuple(book.sheetnames) != CATEGORIES:
                raise ValueError("Incorrect sheets")
            for c, sh in enumerate(book):
                rows = iter(sh.values)
                if next(rows) != COLUMNS:
                    raise ValueError("Incorrect columns")
                for i, main, cross, title, body, *unused in rows:
                    if any(z is not None for z in unused):
                        raise ValueError("Legacy scores must be blank")
                    if (
                        main not in TOPICS.values()
                        or (c == 0 and cross is not None)
                        or (c and (cross not in TOPICS.values() or cross == main))
                    ):
                        raise ValueError("Topic mismatch")
                    suffix = cross[0] if c else ""
                    if (
                        not isinstance(i, str)
                        or not re.fullmatch(main[0] + r"[1-9]\d*" + suffix, i)
                        or i in self.items
                    ):
                        raise ValueError("Invalid or duplicate ID")
                    if any(
                        not isinstance(s, str)
                        or not s.strip()
                        or s.startswith("=")
                        or re.search(r"[<>]|\$\{", s)
                        for s in (title, body)
                    ):
                        raise ValueError("Blank or unsafe material")
                    if (
                        title.casefold() in titles
                        or body.casefold() in bodies
                        or not 90 <= len(body.split()) <= 100
                    ):
                        raise ValueError("Duplicate or invalid article")
                    titles.add(title.casefold())
                    bodies.add(body.casefold())
                    self.items[i] = dict(ID=i, Title=title, Text=body, Topic=main)
                    self.pools[suffix + main[0], c].append(i)
                    self.counts[sh.title] += 1
        finally:
            book.close()
        if self.pairs.keys() != self.items.keys() or list(self.counts.values()) != [
            32,
            48,
            48,
        ]:
            raise ValueError("Incorrect article inventory")
        for a, b in itertools.permutations(CODES, 2):
            for c, ids in enumerate(self.buckets(a + b)):
                if Counter(self.pairs[i] for i in ids) != {
                    j: 2 for j in range(1, 5 if not c else 3)
                }:
                    raise ValueError("Incomplete profile or pair")
        if (
            "E855S" in self.items
            or "E564P" not in self.pools["PE", 1]
            or "E282S" not in self.pools["SE", 2]
        ):
            raise ValueError("Not the approved B+ selection")

    def buckets(self, p):
        return [self.pools[p[0], 0], self.pools[p, 1], self.pools[p, 2]]

    def precheck(self, p, seed):
        rng = random.Random(seed)
        return [i for pool in self.buckets(p) for i in rng.sample(pool, 4)]

    def choose(self, p, group, load, shared=None, context=None):
        """Minimize load within stratum, then across it and within context."""
        rng = random.SystemRandom()
        shared = Counter() if shared is None else shared
        context = Counter() if context is None else context
        normal = 2 if group.endswith("HighP") else 4
        cross = 1 if "_LowU_" in group else 2
        ids = []
        for c, pool in enumerate(self.buckets(p)):
            k = normal if c == 0 else (6 - normal if c == cross else 0)
            choices = list(itertools.combinations(pool, k))

            def cost(s):
                counts = Counter(self.pairs[i] for i in s)
                # Compare total load first. Minimum sum selects the k least-used
                # articles. A partial exit may require splitting a preferred pair.
                return (
                    sum(load[i] for i in s),
                    sum(shared[i] for i in s),
                    sum(context[i] for i in s),
                    sum(v == 1 for v in counts.values()),
                )

            rng.shuffle(choices)
            lead = list(min(choices, key=cost))
            rng.shuffle(lead)
            ids += lead + rng.sample([i for i in pool if i not in lead], 4 - k)
        return ids

    def payload(self, p, ids, aid):
        if len(set(ids)) != 12 or len(ids) != 12:
            raise ValueError("Invalid assignment")
        a, b = map(CODES.get, p)
        result = dict(
            Status="ok",
            Deployment_ID=VERSION,
            Pool_SHA256=self.sha,
            Assignment_ID=aid,
            Preferred_Code=a,
            Preferred_Topic=TOPICS[a],
            Rarely_Read_Code=b,
            Rarely_Read_Topic=TOPICS[b],
            Returned_Count=12,
        )
        for c, pool in enumerate(self.buckets(p)):
            for j, i in enumerate(ids[4 * c : 4 * c + 4], 1):
                if i not in pool:
                    raise ValueError("Invalid article for profile")
                for key, val in self.items[i].items():
                    result[f"{PREFIX[c]}_Article{j}_{key}"] = val
        if len(result) != 57 or any(not v for v in result.values()):
            raise ValueError("Incomplete response")
        return result


if __name__ == "__main__":
    catalog = Catalog()
    print(VERSION, catalog.sha, dict(catalog.counts))
