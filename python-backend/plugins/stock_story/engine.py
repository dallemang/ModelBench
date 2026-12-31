"""Works out the story of a stock from RDF: which stocks it came from, which came out of it,
and what each event did to a holder's shares. Knows nothing about OntoBench or drawing.

It starts from a stock's IRI and reads only what the data says, so the same data always gives
the same story. Nothing here is about a particular company.

What it reads:
  tickers     id:identifies a listing or a stock, skos:notation, first and last day
  listings    stock lst:isListedVia listing, with listing and delisting dates
  companies   company rel:issues stock (or stock rel:isIssuedBy company), names from renames
  events      a date, and what the event did: t:replaced, t:wentToHoldersOf, t:tookBack,
              t:consolidated, t:subdivided, t:delivered, t:paidCash, t:renamed, t:combined,
              in the order of t:followed
  ownerships  opty:hasOwningEntity, opty:hasOwnedEntity, t:beganOn, t:endedOn
An event is understood by these properties, not by its class, so a new class of event that
uses them needs no change here.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from fractions import Fraction

from rdflib import Namespace, URIRef
from rdflib.namespace import RDFS, SKOS

FIBO = 'https://spec.edmcouncil.org/fibo/ontology/'
T = Namespace('https://massive.com/deansvault/Examples/DowDupont/terms/')
LST = Namespace(FIBO + 'SEC/Securities/SecuritiesListings/')
REL = Namespace(FIBO + 'FND/Relations/Relations/')
AID = Namespace(FIBO + 'FND/Arrangements/IdentifiersAndIndices/')
CUR = Namespace(FIBO + 'FND/Accounting/CurrencyAmount/')
US_DOLLAR = URIRef(FIBO + 'FND/Accounting/ISO4217-CurrencyCodes/USDollar')
OPTY = Namespace(FIBO + 'BE/OwnershipAndControl/OwnershipParties/')
EVENT_DATE = URIRef(FIBO + 'FND/DatesAndTimes/Occurrences/hasEventDateValue')
IDENTIFIES = URIRef('https://www.omg.org/spec/Commons/Identifiers/identifies')
PART_OF = URIRef('https://www.omg.org/spec/Commons/Collections/isPartOf')

# How a holder of one stock comes to hold another
TRANSFERS = {T.replaced: 'exchange', T.wentToHoldersOf: 'spinoff', T.tookBack: 'splitoff'}
EVENT_PROPERTIES = [*TRANSFERS, T.delivered, T.paidCash, T.consolidated, T.subdivided, T.renamed, T.combined]
SNAP_DAYS = 7  # a ticker may stop a few days from the event that explains it
MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()


class StoryError(Exception):
    """A problem to tell the user about, in plain words."""


def day(text, last=False):
    """A date from '2017', '2017-08' or '2017-08-31', the first or last day it could mean."""
    y, m, d = (re.match(r'(\d{4})(?:-(\d\d))?(?:-(\d\d))?', text).groups())
    if d:
        return date(int(y), int(m), int(d))
    if not last:
        return date(int(y), int(m or 1), 1)
    return date(int(y) + (not m or m == '12'), int(m) % 12 + 1 if m else 1, 1) - timedelta(1)


def show_date(text):
    y, m, d = (re.match(r'(\d{4})(?:-(\d\d))?(?:-(\d\d))?', text).groups())
    return f'{MONTHS[int(m) - 1]} {int(d)}, {y}' if d else f'{MONTHS[int(m) - 1]} {y}' if m else y


def show_period(start, end):
    if start and end:
        return f'{show_date(start)} – {show_date(end)}'
    return f'since {show_date(start)}' if start else f'until {show_date(end)}' if end else 'dates not in the data'


def show_number(x):
    return f'{float(x):.4f}'.rstrip('0').rstrip('.')


def show_money(amounts):
    """Such as '$30.00', from {currency: amount}. An amount is None if the data doesn't say."""
    def one(currency, amount):
        if amount is None:
            return 'an unknown amount'
        cents = f'{float(amount):,.4f}'
        cents = cents[:-2] if cents.endswith('00') else cents.rstrip('0')
        return f'${cents}' if currency == '$' else f'{cents} {currency}'.strip()
    return join(one(*a) for a in sorted(amounts.items()))


def sentences(texts):
    """Texts as sentences, without a second full stop after "Inc."."""
    return ' '.join(t if t.endswith(('.', ':')) else t + '.' for t in texts)


def stock_of(name):
    """'Dow Inc. stock', but not 'class B common stock stock'."""
    return name if re.search(r'\b(stock|shares?)$', name, re.I) else name + ' stock'


def join(names):
    names = list(names)
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


@dataclass
class Ticker:
    symbol: str
    start: str
    end: str

    def on(self, when):
        return (not self.start or day(self.start) <= when) and (not self.end or when <= day(self.end, True))


@dataclass
class Event:
    id: object
    label: str
    date: str
    time: str
    takes: list            # (kind, stock)
    gives: list            # stocks
    splits: list           # stocks whose shares were combined or divided
    per: object            # shares held, or None if the data doesn't say
    got: object
    renamed: list
    names: tuple           # from, to
    combined: list
    under: list
    followed: list
    cash: dict             # {currency: amount for one share held, or None if the data doesn't say}
    parent: object = None
    root: object = None
    pos: int = 0
    other: list = field(default_factory=list)  # stocks and companies it mentions some other way


@dataclass
class Transfer:
    kind: str
    source: object
    target: object
    ratio: object          # shares of target for one share of source
    per: object
    got: object
    event: Event
    cash: dict = field(default_factory=dict)  # paid with the shares, for one share of source
    via: list = field(default_factory=list)  # stocks held only on the way, within the day


class World:
    """Everything the data says about stocks. `triples` is a function like rdflib's
    Graph.triples that takes one (s, p, o) pattern."""

    def __init__(self, triples):
        self._triples = triples
        self._seen = {}
        self.warnings = []
        self.events = self._read_events()
        self.stocks = self._read_stocks()
        self._find_other_mentions()
        self.transfers = [Transfer(kind, s, g, e.got / e.per if e.per and e.got else None, e.per, e.got, e,
                                   e.cash if g == e.gives[0] else {})
                          for e in self.events for kind, s in e.takes for g in e.gives if s != g]

    # Reading. Results are sorted, because a triple store has no order.
    def _objects(self, s, p):
        if (s, p) not in self._seen:
            self._seen[s, p] = sorted({t[2] for t in self._triples((s, p, None))}, key=lambda o: (str(o), o.n3()))
        return self._seen[s, p]

    def _subjects(self, p, o):
        return sorted({t[0] for t in self._triples((None, p, o))}, key=str)

    def _text(self, s, *props):
        for p in props:
            found = self._objects(s, p)
            if found:
                best = min(found, key=lambda o: (getattr(o, 'language', None) not in ('en', None), str(o)))
                return str(best)

    def label(self, s):
        return self._text(s, RDFS.label, SKOS.prefLabel) or re.split(r'[/#]', str(s).rstrip('/#'))[-1]

    def _date(self, s, p):
        text = self._text(s, p)
        if text and not re.match(r'\d{4}(-\d\d(-\d\d)?)?(T|Z|[+]|$)', text):
            self.warnings.append(f'"{text}" on {self.label(s)} is not a date, so it is ignored.')
            return None
        return text

    def _number(self, s, p):
        text = self._text(s, p)
        try:
            number = Fraction(text) if text else None
            return number if number and number > 0 else None
        except (ValueError, ZeroDivisionError):
            return None

    def _cash(self, e):
        paid, per = {}, self._number(e, T.perSharesHeld)
        for node in self._objects(e, T.paidCash):
            amount, currencies = self._number(node, CUR.hasAmount), self._objects(node, CUR.hasCurrency)
            currency = '$' if US_DOLLAR in currencies else self.label(currencies[0]) if currencies else '(currency not in the data)'
            each = amount / per if amount and per else None
            paid[currency] = None if each is None or paid.get(currency, 0) is None else paid.get(currency, 0) + each
        return paid

    def _read_events(self):
        ids = {t[0] for p in EVENT_PROPERTIES for t in self._triples((None, p, None))}
        ids |= {t[0] for t in self._triples((None, EVENT_DATE, None))}
        events = {}
        for e in ids:
            when = self._date(e, EVENT_DATE)
            if not when:
                self.warnings.append(f'"{self.label(e)}" has no date, so it is not drawn.')
                continue
            events[e] = Event(
                e, self.label(e), when[:10], when[10:],
                [(kind, s) for p, kind in TRANSFERS.items() for s in self._objects(e, p)],
                self._objects(e, T.delivered),
                sorted({*self._objects(e, T.consolidated), *self._objects(e, T.subdivided)}, key=str),
                self._number(e, T.perSharesHeld), self._number(e, T.sharesDelivered),
                self._objects(e, T.renamed), (self._text(e, T.fromName), self._text(e, T.toName)),
                self._objects(e, T.combined), self._objects(e, T.combinedUnder), self._objects(e, T.followed),
                self._cash(e))
        for e in events.values():
            e.parent = next((events[p] for p in self._objects(e.id, PART_OF) if p in events), None)
        for e in events.values():
            top, seen = e, {e.id}
            while top.parent and top.parent.id not in seen:
                top = top.parent
                seen.add(top.id)
            e.root = top
        self.warnings.sort()
        return self._in_order(events)

    def _in_order(self, events):
        """By date, then by t:followed within a day, keeping the parts of an event together."""
        self.after = {}  # root id -> ids of the roots it followed, on the same day
        for e in events.values():
            for f in e.followed:
                if f in events and events[f].root is not e.root:
                    self.after.setdefault(e.root.id, set()).add(events[f].root.id)
        plain = lambda e: (e.date, e.time, e.label, str(e.id))

        def sort(items, earlier):
            left, done = sorted(items, key=plain), []
            while left:
                ids = {e.id for e in left}
                ready = [e for e in left if not earlier(e) & ids and e.date == left[0].date]
                if not ready:
                    self.warnings.append(f'The order of the events on {show_date(left[0].date)} contradicts itself.')
                done.append((ready or left)[0])
                left.remove(done[-1])
            return done

        ordered = []
        for root in sort([e for e in events.values() if e.root is e], lambda e: self.after.get(e.id, set())):
            parts = [e for e in events.values() if e.root is root and e is not root]
            ordered += [root] + sort(parts, lambda e: set(e.followed))
        for i, e in enumerate(ordered):
            e.pos = i
        return ordered

    def follows(self, later, earlier):
        """Does the data say that one event came after another on the same day?"""
        queue, seen = [later.root.id], set()
        while queue:
            for before in self.after.get(queue.pop(), set()) - seen:
                if before == earlier.root.id:
                    return True
                seen.add(before)
                queue.append(before)
        return bool(later.time and earlier.time and later.time > earlier.time)

    def _read_stocks(self):
        stocks = {t[0] for t in self._triples((None, LST.isListedVia, None))}
        listings = {t[2] for t in self._triples((None, LST.isListedVia, None))}
        stocks |= {t[2] for t in self._triples((None, IDENTIFIES, None))
                   if t[2] not in listings and next(iter(self._triples((t[0], SKOS.notation, None))), None)
                   and self._issuers(t[2])}
        for e in self.events:
            stocks |= {s for _, s in e.takes} | set(e.gives) | set(e.splits)
        return {s: Stock(self, s) for s in sorted(stocks, key=str)}

    def _issuers(self, stock):
        return sorted({*self._subjects(REL.issues, stock), *self._objects(stock, REL.isIssuedBy)}, key=str)

    def _find_other_mentions(self):
        companies = {s.issuer for s in self.stocks.values() if s.issuer}
        known = {*EVENT_PROPERTIES, T.combinedUnder}
        for e in self.events:
            e.other = sorted({o for _, p, o in self._triples((e.id, None, None))
                              if p not in known and (o in self.stocks or o in companies)}, key=str)

    # Stocks and companies
    def existed_before(self, stock):
        """Was the stock already there when an event delivered it? Its own first day says so, or
        its company was one of those that merged and is also the one they were put under."""
        into = [t for t in self.transfers if t.target == stock]
        if not into:
            return False
        first = min(into, key=lambda t: t.event.pos).event
        s = self.stocks[stock]
        if s.seen:
            return day(s.seen, True) < day(first.date)
        return any(s.issuer in e.combined and s.issuer in e.under
                   for e in self.events if e.root is first.root)

    def name(self, company, pos=None):
        """A company's name at a point in the sequence of events, or its latest name."""
        renames = [e for e in self.events if company in e.renamed]
        if not renames:
            return self.label(company)
        done = [e for e in renames if pos is None or e.pos < pos]
        return (done[-1].names[1] if done else renames[0].names[0]) or self.label(company)

    def names(self, company):
        """Every name the data knows a company by, the latest first."""
        found = [n for e in reversed(self.events) if company in e.renamed for n in reversed(e.names) if n]
        return list(dict.fromkeys(found + [self.label(company)]))

    def pos_of(self, when):
        """The place in the sequence of events just after a day."""
        return sum(day(e.date) <= when for e in self.events)

    def ownerships(self, company):
        found = []
        for o in self._subjects(OPTY.hasOwnedEntity, company):
            for owner in self._objects(o, OPTY.hasOwningEntity):
                found.append((owner, self._date(o, T.beganOn), self._date(o, T.endedOn)))
        return sorted(found, key=lambda f: (f[1] or '', f[2] or '9999', self.name(f[0])))


class Stock:
    def __init__(self, world, iri):
        self.world, self.id = world, iri
        listings = world._objects(iri, LST.isListedVia)
        self.tickers = sorted(
            {(world._text(k, SKOS.notation), world._date(k, AID.hasInitialAssignmentDate),
              world._date(k, AID.hasAssignmentTerminationDate))
             for listed in [iri, *listings] for k in world._subjects(IDENTIFIES, listed)
             if world._text(k, SKOS.notation)},
            key=lambda k: (k[1] or '', k[2] or '9999', k[0]))
        self.tickers = [Ticker(*k) for k in self.tickers]
        self.listed = bool(listings or self.tickers)
        issuers = world._issuers(iri)
        self.issuer = issuers[0] if issuers else None
        # Whether the company's name is enough to say which stock this is
        self.only_one = not self.issuer or not any(
            other != iri and world._objects(other, LST.isListedVia) for other in world._objects(self.issuer, REL.issues))
        starts = [t.start for t in self.tickers] + [world._date(l, LST.hasListingDate) for l in listings]
        self.start = min([s for s in starts if s], default=None)
        if self.tickers and not self.tickers[0].start and not any(starts[len(self.tickers):]):
            self.start = None  # it had a ticker before the first day that is known
        # The earliest day on which the data shows it existed
        self.seen = min([d for d in starts + [t.end for t in self.tickers] if d], default=None)
        delisted = [world._date(l, LST.hasDelistingDate) for l in listings]
        self.delisted = max(delisted) if delisted and all(delisted) else None
        last = [t.end for t in self.tickers]
        self.last_day = max(last) if last and all(last) else None if last else self.delisted
        self.replaced_by = next((e for e in world.events if ('exchange', iri) in e.takes), None)

    @property
    def ended(self):
        return bool(self.replaced_by or self.last_day)

    def name(self, pos=None):
        """The issuer's name, or the stock's own if the company has several stocks."""
        if self.issuer and self.only_one:
            return self.world.name(self.issuer, pos)
        return self.world.label(self.id)

    def last_name(self):
        """The name it had while it existed."""
        if self.replaced_by:
            return self.name(self.replaced_by.pos)
        return self.name(self.world.pos_of(day(self.last_day, True)) if self.last_day else None)


class Story:
    """The stocks and events to draw for one stock.

    The rule for how far to go: follow the shares through time. Back to every stock that
    holders gave up or held to get this one, and forward to every stock that holders of this
    one could come to hold. A stock that is reached forward is not followed back, so a merger
    partner doesn't bring in its own past. With family=True, the oldest stocks found going back
    are followed forward too, which adds the side branches.
    """

    def __init__(self, world, stock, family=False):
        if stock not in world.stocks:
            raise StoryError('There is no such stock in the data.')
        self.world, self.subject, self.family = world, stock, family
        back = self._follow(stock, forward=False)
        self.roots = [s for s in back if not any(
            t.target == s and t.event.pos < back[s] for t in world.transfers)]
        reached = {*back, *self._follow(stock)}
        if family:
            for root in self.roots:
                reached |= set(self._follow(root))
        self.passing = {s for s in reached if self._passes_through(s)}
        self.transfers = self._join_up([t for t in world.transfers if t.source in reached and t.target in reached])
        shown = reached - self.passing
        self.stocks = sorted(shown, key=lambda s: (self._first_pos(s), world.stocks[s].name(0), str(s)))
        self.companies = {world.stocks[s].issuer for s in reached if world.stocks[s].issuer}
        self.events = [e for e in world.events if self._is_shown(e, shown)]
        # [(event, kind, stock)] for cash that didn't come with shares that are drawn
        self.cash_alone = [(e, kind, s) for e in self.events if e.cash for kind, s in e.takes if s in shown
                           and not any(t.event is e and t.source == s and t.cash for t in self.transfers)]
        self.left_out = self._left_out(reached)
        self.warnings = list(world.warnings) + self._check()
        self.starts = [s for s in self.stocks if s in self.roots]
        if stock not in self.starts and world.existed_before(stock):
            self.starts.append(stock)

    def _follow(self, stock, forward=True):
        """{stock: when it was reached}, going only later in time, or only earlier."""
        far = -1 if forward else len(self.world.events)
        found, queue = {stock: far}, [stock]
        while queue:
            s = queue.pop()
            for t in self.world.transfers:
                here, there = (t.source, t.target) if forward else (t.target, t.source)
                pos = t.event.pos
                if here == s and (pos > found[s] if forward else pos < found[s]):
                    if there not in found or (pos < found[there] if forward else pos > found[there]):
                        found[there] = pos
                        queue.append(there)
        return found

    def _passes_through(self, stock):
        """Was the stock only held on the way to another, within one day, and never listed?"""
        if self.world.stocks[stock].listed or stock == self.subject:
            return False
        into = [t for t in self.world.transfers if t.target == stock]
        out = [t for t in self.world.transfers if t.source == stock]
        touched = any(stock in e.splits for e in self.world.events)
        return bool(into and out) and not touched and all(t.kind == 'exchange' for t in out) \
            and len({t.event.date for t in into + out}) == 1

    def _join_up(self, transfers):
        """Turn A -> passing stock -> B into A -> B."""
        done, queue = [], list(transfers)
        while queue:
            t = queue.pop(0)
            if t.target not in self.passing:
                if t.source not in self.passing:
                    done.append(t)
                continue
            for u in transfers:
                if u.source == t.target and u.event.pos > t.event.pos:
                    ratio = t.ratio * u.ratio if t.ratio and u.ratio else None
                    got = t.got * u.ratio if t.got and u.ratio else None
                    cash = dict(t.cash)
                    for currency, amount in u.cash.items():
                        old = cash.get(currency, 0)
                        cash[currency] = None if None in (old, amount, t.ratio) else old + amount * t.ratio
                    queue.append(Transfer(t.kind, t.source, u.target, ratio, t.per, got, t.event, cash, t.via + [t.target]))
        return sorted(done, key=lambda t: (t.event.pos, self.world.stocks[t.source].name(0),
                                           self.world.stocks[t.target].name(0), str(t.target)))

    def _first_pos(self, stock):
        return min((t.event.pos for t in self.transfers if t.target == stock), default=-1) \
            if not self.world.existed_before(stock) else -1

    def _is_shown(self, e, shown):
        drawn = {id(t.event) for t in self.transfers}
        if id(e) in drawn or shown & set(e.splits) or any(('exchange', s) in e.takes for s in shown):
            return True
        if e.cash and any(s in shown for _, s in e.takes):
            return True
        if e.takes or e.gives:
            # Such as the second half of a swap by way of a passing stock
            return any(s in self.passing for _, s in e.takes) and any(g in shown for g in e.gives)
        companies = {self.world.stocks[s].issuer for s in shown} - {None}
        return bool(companies & {*e.renamed, *e.combined, *e.other} or shown & set(e.other))

    def _left_out(self, reached):
        """[(stock, other stock that is drawn, 'out' or 'in')] for the branches not followed."""
        found = {}
        for t in self.world.transfers:
            if t.source in reached and t.target not in reached:
                ends, queue = [], [t.target]
                while queue:  # name where a passing stock led, not the stock itself
                    s = queue.pop(0)
                    on = [u.target for u in self.world.transfers if u.source == s] if self._passes_through(s) else []
                    queue += on
                    ends += [] if on else [s]
                for s in ends:
                    if s not in reached:
                        found.setdefault((s, t.source, 'out'), t.event.pos)
            elif t.target in reached and t.source not in reached and not self._passes_through(t.source):
                found.setdefault((t.source, t.target, 'in'), t.event.pos)
        return sorted(found, key=lambda f: (found[f], str(f[0])))

    def _check(self):
        """What the data leaves open that the picture depends on."""
        found = []
        for e in self.events:
            if (e.takes and e.gives or e.splits) and not (e.per and e.got):
                found.append(f'The data has no ratio for "{e.label}", so share counts after it are unknown.')
            if None in e.cash.values():
                found.append(f'The data doesn\'t say how much cash "{e.label}" paid for each share.')
            if any(kind == 'exchange' for kind, _ in e.takes) and not e.gives and not e.cash:
                found.append(f'The data doesn\'t say what holders received in "{e.label}".')
            if e.other and not (e.takes or e.gives or e.splits or e.renamed or e.combined):
                found.append(f'The data doesn\'t say what "{e.label}" did to any stock.')
        for split in [e for e in self.events if e.splits]:
            for e in self.events:
                touched = {*(s for _, s in e.takes), *e.gives}
                if e.date == split.date and touched & set(split.splits) and \
                        not self.world.follows(e, split) and not self.world.follows(split, e):
                    found.append(f'The data doesn\'t say whether "{split.label}" or "{e.label}" came first, '
                                 'which changes the share counts.')
        for s in self.stocks:
            stock = self.world.stocks[s]
            if stock.last_day and not stock.replaced_by:
                found.append(f'{stock_of(stock.last_name())} stopped trading, and the data doesn\'t say what holders received.')
        return found

    def holdings(self, start, count):
        """({stock: shares}, {currency: cash}) after the last event, for someone who started with
        `count` shares. None means the data doesn't say. Offers that holders could decline are
        declined."""
        held, cash = {start: Fraction(count)}, {}

        def add(totals, key, amount, rate):
            old = totals.get(key, 0)
            totals[key] = None if None in (old, amount, rate) else old + amount * rate

        for e in self.events:
            before = {s: n for s, n in held.items() if n != 0}
            for t in self.transfers:
                if t.event is e and t.kind != 'splitoff' and t.source in before:
                    add(held, t.target, before[t.source], t.ratio)
                    for currency, each in t.cash.items():
                        add(cash, currency, before[t.source], each)
            for event, kind, s in self.cash_alone:
                if event is e and kind != 'splitoff' and s in before:
                    for currency, each in e.cash.items():
                        add(cash, currency, before[s], each)
            for kind, s in e.takes:
                if kind == 'exchange':
                    held.pop(s, None)
            for s in e.splits:
                if held.get(s, 0) != 0:
                    held[s] = held[s] * e.got / e.per if held[s] and e.per and e.got else None
        return {s: n for s, n in held.items() if n != 0}, cash


def describe(world, stock):
    """One stock in plain words, for choosing between several."""
    s = world.stocks[stock]
    name = s.last_name()
    story = []
    into = [t for t in world.transfers if t.target == stock]
    if into and not world.existed_before(stock):
        first = min(into, key=lambda t: t.event.pos)
        source = world.stocks[first.source]
        others = {t.source for t in into if t.event.root is first.event.root}
        when = show_date(first.event.date)
        if first.kind == 'exchange':
            story.append(f'Holders of {stock_of(join(sorted(world.stocks[o].name(first.event.pos) for o in others)))} '
                         f'received it on {when}')
        else:
            how = 'Spun off from' if first.kind == 'spinoff' else 'Split off from'
            story.append(f'{how} {source.name(first.event.pos)} on {when}')
    if s.replaced_by:
        targets = [world.stocks[g].name(s.replaced_by.pos) for g in s.replaced_by.gives]
        cash = f'{show_money(s.replaced_by.cash)} in cash for each share' if s.replaced_by.cash else None
        if targets or cash:
            received = ' and '.join(([stock_of(join(targets))] if targets else []) + ([cash] if cash else []))
            story.append(f'Exchanged for {received} on {show_date(s.replaced_by.date)}')
    elif s.last_day:
        story.append(f'Stopped trading on {show_date(s.last_day)}')
    former = [n for n in dict.fromkeys(t for e in world.events if s.issuer in e.renamed for t in e.names if t)
              if n != name and n in _names_while_alive(world, s)] if s.issuer and s.only_one else []
    return {'stock': str(stock), 'name': name, 'former_names': former, 'ended': s.ended,
            'tickers': [{'symbol': t.symbol, 'period': show_period(t.start, t.end)} for t in s.tickers],
            'story': sentences(story)}


def _names_while_alive(world, s):
    end = s.replaced_by.pos if s.replaced_by else world.pos_of(day(s.last_day, True)) if s.last_day else len(world.events)
    return {world.name(s.issuer, p) for p in range(end + 1)}


def find(world, text):
    """The stocks that a user could mean by a ticker, a company name or a CIK, with or without a
    date after it, as in "DOW 2016-06-01". Never guesses: with several, it returns them all.

    Returns {'matches': [describe()], 'message': str or None}. A message comes with matches when
    they aren't quite what was asked for, so they should be shown and not drawn."""
    text = ' '.join(text.split())
    when = None
    dated = re.fullmatch(r'(.*?) ?\b(\d{4}-\d\d-\d\d)', text)
    if dated:
        try:
            text, when = dated.group(1), date.fromisoformat(dated.group(2))
        except ValueError:
            return {'matches': [], 'message': f'{dated.group(2)} is not a date.'}
    everything = sorted(world.stocks, key=lambda s: (world.stocks[s].last_name().casefold(), str(s)))
    if not text:
        listed = [s for s in everything if world.stocks[s].listed]
        return {'matches': [describe(world, s) for s in listed], 'message': None}

    asked = text.casefold()
    by_ticker = [s for s in everything if any(t.symbol.casefold() == asked for t in world.stocks[s].tickers)]
    if by_ticker:
        symbol = next(t.symbol for t in world.stocks[by_ticker[0]].tickers if t.symbol.casefold() == asked)
        by_ticker.sort(key=lambda s: min(t.start or '' for t in world.stocks[s].tickers if t.symbol == symbol))
        found = [s for s in by_ticker if not when or any(
            t.symbol.casefold() == asked and t.on(when) for t in world.stocks[s].tickers)]
        if not found:
            return {'matches': [describe(world, s) for s in by_ticker],
                    'message': f'{symbol} was not the ticker of any stock here on {show_date(when.isoformat())}. '
                               'It has been the ticker of:'}
        more = f'{symbol} has been the ticker of {len(found)} different stocks:' if len(found) > 1 else None
        return {'matches': [describe(world, s) for s in found], 'message': more}

    def known_as(s):
        stock = world.stocks[s]
        return [*(world.names(stock.issuer) if stock.issuer else []), world.label(s)]

    if asked.isdigit():
        found = [s for s in everything if world.stocks[s].issuer and
                 (world._text(world.stocks[s].issuer, T.hasCIK) or '').lstrip('0') == asked.lstrip('0')]
    else:
        found = [s for s in everything if any(re.search(r'\b' + re.escape(asked), n.casefold()) if asked[0].isalnum()
                                              else asked in n.casefold() for n in known_as(s))]
    if when:
        found = [s for s in found if _existed_on(world, s, when)]
    if not found:
        return {'matches': [], 'message': f'Nothing in this data goes by "{text}"'
                + (f' on {show_date(when.isoformat())}.' if when else '.')}
    more = f'{len(found)} stocks here match "{text}":' if len(found) > 1 else None
    return {'matches': [describe(world, s) for s in found], 'message': more}


def _existed_on(world, stock, when):
    s = world.stocks[stock]
    end = s.last_day or (s.replaced_by.date if s.replaced_by else None)
    return (not s.start or day(s.start) <= when) and (not end or when <= day(end, True))
