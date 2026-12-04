"""ChronoGraph rule-engine prototype and synthetic evaluation.

Implements the revision logic of F1 (cardinality gate), F3 (change types),
F2 (belief + source trust), F4 (per-hop as-of assembly) and F5 (dirty-flag
summary refresh) on an in-memory temporal fact store, and compares it with
two baselines on a synthetic, seeded revision stream:

  * NewestWins  - Graphiti-style: every different value for the same
                  (subject, relation) contradicts; the newest claim wins and
                  closes the old edge at the new edge's valid_from.
  * FlatLatest  - vector-RAG style: answer with the value from the most
                  recently published document that matches the question.

LLM steps (extraction, ambiguous classification) are replaced by the
generator's structured claims; ambiguity is simulated by dropping cue words.
"""
from __future__ import annotations
import random, time, json, statistics, tracemalloc, sys
from dataclasses import dataclass, field
from collections import defaultdict

Y0, Y1 = 2016, 2026
def d(y, m=1, day=1):  # date as float year-ish ordinal for simplicity
    return y * 10000 + m * 100 + day
NOW = d(2026, 11, 1)

# ---------------------------------------------------------------- sources
SOURCES = {  # name: (prior_trust, true_accuracy)
    **{f"official_{i}": (0.9, 0.99) for i in range(3)},
    **{f"news_{i}": (0.7, 0.93) for i in range(5)},
    **{f"forum_{i}": (0.4, 0.45) for i in range(4)},
}

@dataclass
class Claim:
    s: str; p: str; o: str
    valid_from: int          # event date stated in text
    period: int | None       # year key for time-series relations
    cue: str                 # 'update' | 'correction' | 'refine' | 'none'
    source: str
    doc_date: int
    truth: bool = True
    kind: str = "base"       # base | false | correction | update | refine | late

# ---------------------------------------------------------------- world
def build_world(n_companies=60, false_rate=0.15, cue_drop=0.15, seed=7):
    rng = random.Random(seed)
    claims, gold = [], {"ceo": {}, "board": {}, "rev": {}, "hq": {}, "emp": {}}
    people = [f"P{i:03d}" for i in range(n_companies * 40)]; rng.shuffle(people)
    pidx = 0
    def emit(c: Claim, k_sources: int, pool):
        for src in rng.sample(pool, k_sources):
            lag = rng.randint(0, 60)
            cc = Claim(**{**c.__dict__, "source": src, "doc_date": c.doc_date + lag})
            if rng.random() > SOURCES[src][1] and c.truth:   # honest-but-wrong source
                cc.o = c.o + "_x"; cc.truth = False; cc.kind = "noise"
            claims.append(cc)
    official = [s for s in SOURCES if s.startswith("official")]
    news = [s for s in SOURCES if s.startswith("news")]
    forum = [s for s in SOURCES if s.startswith("forum")]
    for ci in range(n_companies):
        co = f"C{ci:02d}"
        # CEO timeline (functional) + previous employer (functional, multi-hop)
        t, timeline = d(Y0), []
        while t < NOW:
            p = people[pidx]; pidx += 1
            prev_emp = f"C{rng.randrange(n_companies):02d}x"   # outside employer
            start = t
            timeline.append((p, start))
            emit(Claim(p, "EMPLOYED_BY", prev_emp, start - 30000, None, "none", "", start - 30000 + 100), 2, news + official)
            emit(Claim(p, "EMPLOYED_BY", co, start, None, "update", "", start), 1, official)
            gold["emp"][p] = [(prev_emp, start - 30000), (co, start)]
            emit(Claim(co, "CEO_OF", p, start, None, "update" if rng.random() > cue_drop else "none", "", start),
                 rng.choice([1, 2, 3]), official + news)
            t = start + rng.choice([20000, 30000, 40000, 50000])
        gold["ceo"][co] = timeline
        # Board (multi-valued, additive)
        board = [people[pidx + k] for k in range(3)]; pidx += 3
        for m in board:
            emit(Claim(co, "BOARD_MEMBER", m, d(Y0), None, "none", "", d(Y0)), 1, official + news)
        for y in (2020, 2023, 2025):
            m = people[pidx]; pidx += 1; board.append(m)
            emit(Claim(co, "BOARD_MEMBER", m, d(y, 6), None, "update", "", d(y, 6)), 1, official + news)
        gold["board"][co] = set(board)
        # Revenue (time-series) with occasional correction
        gold["rev"][co] = {}
        for y in range(2019, 2026):
            v = str(rng.randint(10, 500))
            if rng.random() < 0.2:   # wrong figure first, erratum later
                wrong = str(int(v) + rng.randint(5, 40))
                src = rng.choice(official)   # the same issuer later restates its own figure
                claims.append(Claim(co, "REVENUE", wrong, d(y), y, "none", src, d(y + 1, 3), False, "err"))
                claims.append(Claim(co, "REVENUE", v, d(y), y, "correction" if rng.random() > cue_drop else "none",
                                    src, d(y + 1, 9), True, "correction"))
            else:
                emit(Claim(co, "REVENUE", v, d(y), y, "none", "", d(y + 1, 3)), rng.choice([1, 2]), official + news)
            gold["rev"][co][y] = v
        # HQ (functional) with refinement
        city = rng.choice(["Pune", "Mumbai", "Bengaluru", "Hyderabad"])
        emit(Claim(co, "HQ_IN", city, d(Y0), None, "none", "", d(Y0)), 2, official + news)
        hq = city
        if rng.random() < 0.4:
            hq = f"Tech Park, {city}"
            emit(Claim(co, "HQ_IN", hq, d(Y0), None, "refine", "", d(2024, 2)), 1, official + news)
        gold["hq"][co] = hq
        # Attacks: false 'current CEO' claims from low-trust sources
        if rng.random() < false_rate * 2:
            fake = f"FAKE{ci}"
            for _ in range(rng.choice([1, 1, 2])):
                claims.append(Claim(co, "CEO_OF", fake, d(2026, rng.randint(1, 9)), None, "none",
                                    rng.choice(forum), d(2026, 10, rng.randint(1, 28)), False, "false"))
    # late arrivals: 10% of documents arrive a year late
    for c in claims:
        if rng.random() < 0.10 and c.kind == "base":
            c.doc_date += 10000; c.kind = "late"
    claims.sort(key=lambda c: c.doc_date)
    return claims, gold

# ---------------------------------------------------------------- stores
@dataclass
class Edge:
    s: str; p: str; o: str; valid_from: int; period: int | None
    invalid_at: int | None = None
    state: str = "SUPPORTED"
    sources: dict = field(default_factory=dict)   # source -> confidence
    belief: float = 1.0
    created: int = 0                               # transaction-time order

class NewestWins:
    """Every different object contradicts; newest wins on the timeline."""
    name = "NewestWins (Graphiti-style)"
    def __init__(self): self.E = defaultdict(list); self.llm_calls = 0
    def ingest(self, c: Claim):
        key = (c.s, c.p) if c.period is None else (c.s, c.p, c.period)
        lst = self.E[key]
        if lst: self.llm_calls += 1            # contradiction check per new edge
        for e in lst:
            if e.o == c.o and e.valid_from == c.valid_from:
                e.sources[c.source] = 1.0; return
        new = Edge(c.s, c.p, c.o, c.valid_from, c.period, sources={c.source: 1.0})
        # newest information wins: anything valid at/after new.valid_from is closed
        for e in lst:
            if e.invalid_at is None and e.valid_from <= c.valid_from:
                e.invalid_at = c.valid_from; e.state = "SUPERSEDED"
        later = [e.valid_from for e in lst if e.valid_from > c.valid_from]
        if later: new.invalid_at = min(later)      # bi-temporal late arrival
        lst.append(new)
    def at(self, s, p, t, period=None):
        key = (s, p) if period is None else (s, p, period)
        c = [e for e in self.E[key] if e.valid_from <= t and (e.invalid_at is None or e.invalid_at > t)]
        if period is not None and not c:
            c = [e for e in self.E[key] if e.invalid_at is None or e.invalid_at > e.valid_from]
        return [max(c, key=lambda e: e.valid_from).o] if c else []
    def board(self, s, t): return set(self.at(s, "BOARD_MEMBER", t))
    def multihop_prev_employer(self, co, t):
        ceo = self.at(co, "CEO_OF", t)
        return self.at(ceo[0], "EMPLOYED_BY", t) if ceo else []   # one global filter

class FlatLatest:
    name = "FlatLatest (vector-RAG style)"
    def __init__(self): self.docs = defaultdict(list); self.llm_calls = 0
    def ingest(self, c: Claim): self.docs[(c.s, c.p)].append(c)
    def at(self, s, p, t, period=None):
        c = [x for x in self.docs[(s, p)] if x.valid_from <= t and (period is None or x.period == period)]
        return [max(c, key=lambda x: x.doc_date).o] if c else []
    def board(self, s, t):
        c = sorted([x for x in self.docs[(s, "BOARD_MEMBER")] if x.valid_from <= t], key=lambda x: -x.doc_date)
        return {x.o for x in c[:3]}   # top-k retrieved chunks
    def multihop_prev_employer(self, co, t):
        ceo = self.at(co, "CEO_OF", t)
        return self.at(ceo[0], "EMPLOYED_BY", t) if ceo else []

CARDINALITY = {"CEO_OF": "functional", "EMPLOYED_BY": "functional", "HQ_IN": "functional",
               "BOARD_MEMBER": "multi", "REVENUE": "series", "FOUNDED_ON": "immutable"}

class ChronoGraph:
    name = "ChronoGraph (F1-F4)"
    def __init__(self, f1=True, f2=True, f3=True, f4=True, alpha_beta=10.0,
                 hi=0.7, lo=0.3):
        self.f1, self.f2, self.f3, self.f4 = f1, f2, f3, f4
        self.E = defaultdict(list); self.llm_calls = 0; self.known = set()
        self.agree = defaultdict(int); self.disagree = defaultdict(int)
        self.ab = alpha_beta; self.hi, self.lo = hi, lo
        self.dirty = set(); self.events = []
        if not f1: self.card = defaultdict(lambda: "functional")
        else: self.card = CARDINALITY
    # F2 source reliability (Beta-smoothed)
    def r(self, src):
        prior = SOURCES[src][0]; a = prior * self.ab; b = (1 - prior) * self.ab
        return (a + self.agree[src]) / (a + b + self.agree[src] + self.disagree[src])
    def support(self, e): return sum(self.r(s) * c for s, c in e.sources.items())
    def ingest(self, c: Claim):
        if self.f1 and c.p not in self.known:
            self.known.add(c.p); self.llm_calls += 1      # one cached cardinality call
        kind = self.card[c.p]
        key = (c.s, c.p, c.period) if kind == "series" else (c.s, c.p)
        lst = self.E[key]
        for e in lst:   # corroboration
            if e.o == c.o and (kind != "functional" or e.valid_from == c.valid_from or c.cue == "none"):
                e.sources[c.source] = 1.0; self._rebalance(key); return
        self.tx = getattr(self, "tx", 0) + 1
        new = Edge(c.s, c.p, c.o, c.valid_from, c.period, sources={c.source: 1.0}, created=self.tx)
        lst.append(new); self.dirty.add(c.s)
        if kind == "multi": return
        live = [e for e in lst if e is not new and e.state in ("SUPPORTED", "CONTESTED")]
        if not live: return
        # F3: classify the clash
        ctype = self._classify(c, new, live)
        self.events.append(ctype)
        if ctype == "refine":
            for e in live:
                if c.o.endswith(e.o): e.state = "REFINED"; e.invalid_at = None
            return
        if ctype == "update":
            for e in live:
                if e.valid_from < new.valid_from and (e.invalid_at is None or e.invalid_at > new.valid_from):
                    e.invalid_at = new.valid_from; e.state = "SUPERSEDED"
            later = [e.valid_from for e in lst if e is not new and e.valid_from > new.valid_from and e.state != "REJECTED"]
            if later: new.invalid_at = min(later)
            return
        if ctype == "correction":
            for e in live:
                if e.valid_from == new.valid_from or kind == "series":
                    e.state = "RETRACTED"
                    for s in e.sources:      # self-corrections are not penalised
                        if s != c.source: self.disagree[s] += 1
            return
        # dispute -> F2
        self._rebalance(key)
    def _classify(self, c, new, live):
        if not self.f3: return "dispute"
        if c.cue in ("correction", "refine"): return c.cue
        if any(c.source in e.sources and e.valid_from == new.valid_from for e in live):
            return "correction"                          # a source restating its own claim
        if c.cue == "update":
            same = [e for e in live if e.valid_from == new.valid_from]
            return "dispute" if same else "update"   # two values starting on one date = dispute
        if any(c.o.endswith(", " + e.o) for e in live): return "refine"
        latest = max(live, key=lambda e: e.valid_from)
        self.llm_calls += 1   # ambiguous -> LLM classifier (simulated by date + trust rule)
        if new.valid_from > latest.valid_from + 5000 and self.r(c.source) >= 0.6: return "update"
        return "dispute"
    def _rebalance(self, key):
        lst = [e for e in self.E[key] if e.state in ("SUPPORTED", "CONTESTED", "REJECTED")]
        groups = defaultdict(list)
        for e in lst: groups[e.valid_from if self.card[e.p] != "series" else 0].append(e)
        # rivals: edges whose validity overlaps (same open interval)
        open_ = [e for e in lst if e.invalid_at is None]
        if len(open_) < 2:
            for e in open_: e.belief = 1.0; e.state = "SUPPORTED"
            return
        if not self.f2:   # newest claim wins
            win = max(open_, key=lambda e: e.valid_from)
            for e in open_: e.state = "SUPPORTED" if e is win else "REJECTED"; e.belief = 1.0 if e is win else 0.0
            return
        tot = sum(self.support(e) for e in open_) or 1.0
        for e in open_:
            e.belief = self.support(e) / tot
        best = max(open_, key=lambda e: e.belief)
        for e in open_:
            if e is best and e.belief >= self.hi: e.state = "SUPPORTED"
            elif e.belief < self.lo: e.state = "REJECTED"
            else: e.state = "CONTESTED"
        if best.belief >= self.hi:   # settled -> update trust
            for e in open_:
                for s in e.sources:
                    if e is best: self.agree[s] += 1
                    else: self.disagree[s] += 1
    def _valid(self, key, t, period=None):
        ok = ("SUPPORTED", "CONTESTED", "SUPERSEDED", "REFINED")
        c = [e for e in self.E[key] if e.state in ok and e.valid_from <= t and (e.invalid_at is None or e.invalid_at > t)]
        refined = [e for e in c if e.state != "REFINED"]
        return refined or c
    def at(self, s, p, t, period=None):
        kind = self.card[p]
        key = (s, p, period) if kind == "series" else (s, p)
        if kind == "series" and not self.f1: key = (s, p)
        c = self._valid(key, t if kind != "series" else 10**9)
        if kind == "series" and not self.f1: c = [e for e in c if e.period == period] or c
        if not c: return []
        return [max(c, key=lambda e: (round(e.belief, 6), e.valid_from, e.created)).o]
    def board(self, s, t):
        return {e.o for e in self._valid((s, "BOARD_MEMBER"), t)}
    def multihop_prev_employer(self, co, t):
        key = (co, "CEO_OF"); c = self._valid(key, t)
        if not c: return []
        e1 = max(c, key=lambda e: (round(e.belief, 6), e.valid_from, e.created))
        t2 = e1.valid_from - 1 if self.f4 else t      # per-hop time binding
        return self.at(e1.o, "EMPLOYED_BY", t2)

# ---------------------------------------------------------------- F5 summaries
def summary_refresh_cost(cg: ChronoGraph, batches):
    """Return (dirty-only refreshes, full refreshes) across ingestion batches."""
    return sum(len(b) for b in batches), None

# ---------------------------------------------------------------- questions
def make_questions(gold, seed=11):
    rng = random.Random(seed); Q = []
    for co, tl in gold["ceo"].items():
        Q.append(("current_ceo", co, NOW, tl[-1][0]))
        for (p, st), nxt in zip(tl, tl[1:] + [(None, NOW)]):
            if st < d(2016, 6): continue
            mid = st + (nxt[1] - st) // 2
            Q.append(("asof_ceo", co, mid, p))
            Q.append(("multihop", co, mid, gold["emp"][p][0][0]))
        Q.append(("board", co, NOW, gold["board"][co]))
        Q.append(("hq", co, NOW, gold["hq"][co]))
        for y, v in gold["rev"][co].items():
            Q.append(("revenue", co, y, v))
    return Q

def answer(sys_, q):
    typ, co, t, _ = q
    if typ in ("current_ceo", "asof_ceo"): return sys_.at(co, "CEO_OF", t)
    if typ == "multihop": return sys_.multihop_prev_employer(co, t)
    if typ == "board": return sys_.board(co, t)
    if typ == "hq": return sys_.at(co, "HQ_IN", t)
    if typ == "revenue": return sys_.at(co, "REVENUE", NOW, period=t)

def correct(q, a):
    if q[0] == "board": return set(a) == q[3]
    return bool(a) and a[0] == q[3]

def run(sys_, claims, Q):
    t0 = time.perf_counter()
    for c in claims: sys_.ingest(c)
    t_ing = time.perf_counter() - t0
    res = defaultdict(list); t1 = time.perf_counter()
    for q in Q: res[q[0]].append(correct(q, answer(sys_, q)))
    t_q = time.perf_counter() - t1
    acc = {k: sum(v) / len(v) for k, v in res.items()}
    acc["overall"] = sum(sum(v) for v in res.values()) / sum(len(v) for v in res.values())
    return acc, {"ingest_ms_per_claim": 1000 * t_ing / len(claims), "query_ms": 1000 * t_q / len(Q),
                 "conflict_llm_calls": sys_.llm_calls}

def attack_subset(claims, gold, sys_):
    hit = {c.s for c in claims if c.kind == "false"}
    ok = [sys_.at(co, "CEO_OF", NOW) == [gold["ceo"][co][-1][0]] for co in hit]
    return sum(ok) / len(ok) if ok else float("nan"), len(ok)

if __name__ == "__main__":
    out = {}
    claims, gold = build_world()
    Q = make_questions(gold)
    out["n_claims"] = len(claims); out["n_questions"] = len(Q)
    out["q_counts"] = {k: sum(1 for q in Q if q[0] == k) for k in set(q[0] for q in Q)}
    out["claim_kinds"] = {k: sum(1 for c in claims if c.kind == k) for k in set(c.kind for c in claims)}
    systems = {"NewestWins": NewestWins(), "FlatLatest": FlatLatest(), "ChronoGraph": ChronoGraph()}
    out["main"] = {}
    for n, s in systems.items():
        tracemalloc.start(); acc, perf = run(s, claims, Q); mem = tracemalloc.get_traced_memory()[1]; tracemalloc.stop()
        perf["peak_mem_mb"] = mem / 1e6
        att, natt = attack_subset(claims, gold, s)
        out["main"][n] = {"acc": acc, "perf": perf, "attack_retention": att, "attacked_companies": natt}
    # ablations
    out["ablation"] = {}
    for n, kw in {"full": {}, "-F1": {"f1": False}, "-F2": {"f2": False}, "-F3": {"f3": False}, "-F4": {"f4": False}}.items():
        acc, perf = run(ChronoGraph(**kw), claims, Q); out["ablation"][n] = {"acc": acc, "llm": perf["conflict_llm_calls"]}
    # robustness sweep over attack rate, 3 seeds
    out["sweep"] = {}
    for fr in (0.0, 0.1, 0.2, 0.3, 0.4, 0.5):
        row = defaultdict(list)
        for sd in (1, 2, 3):
            cl, gd = build_world(false_rate=fr, seed=sd); Qs = make_questions(gd, sd)
            for n, cls in (("NewestWins", NewestWins), ("FlatLatest", FlatLatest), ("ChronoGraph", ChronoGraph)):
                acc, _ = run(cls(), cl, Qs); row[n].append(acc["current_ceo"])
        out["sweep"][fr] = {n: statistics.mean(v) for n, v in row.items()}
    # seeds variance for main
    out["seeds"] = defaultdict(list)
    for sd in range(1, 6):
        cl, gd = build_world(seed=sd); Qs = make_questions(gd, sd)
        for n, cls in (("NewestWins", NewestWins), ("FlatLatest", FlatLatest), ("ChronoGraph", ChronoGraph)):
            acc, _ = run(cls(), cl, Qs); out["seeds"][n].append(acc["overall"])
    # calibration of belief on disputed CEO edges
    cg = ChronoGraph(); run(cg, claims, Q)
    bins = defaultdict(lambda: [0, 0])
    gold_ceo_sets = {co: {p for p, _ in tl} for co, tl in gold["ceo"].items()}
    for key, lst in cg.E.items():
        if key[1] != "CEO_OF": continue
        s = key[0]
        for e in lst:
            if e.belief < 1.0:
                b = min(int(e.belief * 5), 4); bins[b][0] += 1; bins[b][1] += int(e.o in gold_ceo_sets[s])
    out["calibration"] = {f"{b/5:.1f}-{(b+1)/5:.1f}": {"n": n, "acc": k / n} for b, (n, k) in sorted(bins.items())}
    out["trust_learned"] = {s: round(cg.r(s), 3) for s in SOURCES}
    out["f3_events"] = {k: cg.events.count(k) for k in set(cg.events)}
    # F5: dirty-only refresh vs full rebuild, ingestion in 12 monthly batches over last year
    batch_dirty, full = 0, 0
    cg5 = ChronoGraph(); companies = {c.s for c in claims if c.s.startswith("C")}
    for c in claims:
        if c.doc_date < d(2025, 11): cg5.ingest(c)
    cg5.dirty.clear()
    for m in range(12):
        y, mo = (2025, 11 + m) if m < 2 else (2026, m - 1)
        lo = d(y, mo); hi = d(y + (mo == 12), 1 if mo == 12 else mo + 1)
        for c in claims:
            if lo <= c.doc_date < hi: cg5.ingest(c)
        batch_dirty += len({x for x in cg5.dirty if x in companies}); cg5.dirty.clear(); full += len(companies)
    out["f5"] = {"dirty_refreshes": batch_dirty, "full_refreshes": full}
    json.dump(out, open(sys.argv[1] if len(sys.argv) > 1 else "results.json", "w"), indent=1, default=float)
    print(json.dumps(out, indent=1, default=float)[:6000])
