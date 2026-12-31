"""Draws a Story (engine.py) as one SVG page: a lane for each stock, a column for each date.

Everything is computed from the story. The order of the lanes is the one in which the arrows
cross the fewest bars and are shortest; columns are as wide as their text needs. The text is
measured with the widths of Helvetica/Arial below, not with the fonts of this computer, so the
same story gives the same picture everywhere.
"""
from datetime import timedelta
from fractions import Fraction
from html import escape

from .engine import day, join, show_date, show_money, show_number, show_period, sentences, stock_of, SNAP_DAYS

# Widths of characters 32 to 126, in thousandths of the font size
_REGULAR = [int(w) for w in '''278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556
278 278 584 584 584 556 1015 667 667 722 722 667 611 778 722 278 500 667 556 833 722 778 667 778 722 667 611 722 667 944 667 667 611
278 278 278 469 556 333 556 556 500 556 556 278 556 556 222 222 500 222 833 556 556 556 556 333 500 278 556 500 722 500 500 500
334 260 334 584'''.split()]
_BOLD = [int(w) for w in '''278 333 474 556 556 889 722 238 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556
333 333 584 584 584 611 975 722 722 722 722 667 611 778 722 278 556 722 611 833 722 778 667 778 722 667 611 722 667 944 667 667 611
333 278 333 584 556 333 556 611 556 611 556 333 611 611 278 278 556 278 889 611 611 611 611 389 556 333 611 556 778 556 556 500
389 280 389 584'''.split()]

INK, GRAY, PALE = '#191919', '#5c5c5c', '#8a8a8a'
LIVE, LIVE_EDGE, GONE, GONE_EDGE = '#dbe7f7', '#8fb1de', '#ededed', '#bdbdbd'
COLORS = {'exchange': '#257de0', 'spinoff': '#f47230', 'splitoff': '#00a182'}
CASH = '#3d7a2a'
LEGEND = {'exchange': 'Share exchange: holders give up one stock for another',
          'spinoff': 'Spin-off: holders keep their stock and get more',
          'splitoff': 'Split-off: holders may swap some of their stock'}
NUMBERS = 'no one two three four five six seven eight nine ten'.split()

LEFT = 50          # left margin
CASH_ROW = 44      # room for the cash total under the last bar
BAR = 50           # height of a bar
NAME = 28          # room for a name above a bar
TAG = 27           # room for one row of ratio labels above that
CAPTION = 172      # width that captions are wrapped at
SLOT = 18          # between arrows side by side in one column
SHARES = 112       # width of a column of share counts
BEAM = 3000        # lane orders compared at a time; up to about 12 lanes that is all of them


def width(text, size, bold=False):
    table = _BOLD if bold else _REGULAR
    return sum(table[ord(c) - 32] if 32 <= ord(c) < 127 else 600 for c in text) * size / 1000


def wrap(text, limit, size, bold=False):
    lines = ['']
    for word in text.split():
        longer = f'{lines[-1]} {word}'.strip()
        if lines[-1] and width(longer, size, bold) > limit:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines


def _cash_label(cash):
    return 'cash, amount not in the data' if None in cash.values() else f'{show_money(cash)} cash a share'


class Column:
    def __init__(self, when):
        self.date = when
        self.events = []
        self.notes = []    # captions for what no event explains, such as a change of ticker
        self.x = 0


class Lane:
    """The bar of one stock: where it starts and ends, and what is written on it."""

    def __init__(self, stock):
        self.stock = stock
        self.first = None       # its first column; None is the left edge
        self.last = None        # its last column; None if it goes on
        self.first_dx = self.last_dx = 0
        self.older = False      # was there before the first column that shows it
        self.parts = []         # [column or None, name, [tickers]], left to right
        self.splits = {}        # column -> [event]
        self.cash = []          # [(column, label, event)] for cash on its own
        self.row = 0


class Page:
    def __init__(self, story, shares=100):
        self.story, self.world, self.shares = story, story.world, shares
        self.out = []
        self._make_columns()
        self._make_lanes()
        self._write_captions()
        self._order_rows()
        self._place_arrows()
        self._space_columns()
        self._space_rows()

    # What goes where

    def _column(self, when, until=None, about=(), otherwise=None):
        """The column for a date. With `until`, an event's column up to then will do, preferably
        of an event about these stocks or companies, and the latest such one. If there is none,
        the column is for the day `otherwise`."""
        exact = [c for c in self.columns if c.date == when]
        if until:
            near = [c for c in self.columns if c.events and when <= day(c.date) <= until]
            near.sort(key=lambda c: (any(set(about) & self._subjects(e) for e in c.events), c.date))
            if near:
                return near[-1]
            when = (otherwise or when).isoformat()
            exact = [c for c in self.columns if c.date == when]
        if exact:
            return exact[0]
        self.columns.append(Column(when))
        self.columns.sort(key=lambda c: c.date)
        return self.columns[self.columns.index(next(c for c in self.columns if c.date == when))]

    @staticmethod
    def _subjects(e):
        return {*(s for _, s in e.takes), *e.gives, *e.splits, *e.renamed, *e.combined, *e.under, *e.other}

    def _make_columns(self):
        self.columns = []
        for e in self.story.events:
            self._column(e.date).events.append(e)
        self.column_of = {id(e): c for c in self.columns for e in c.events}

    def _make_lanes(self):
        story, world = self.story, self.world
        self.lanes = {}
        for s in story.stocks:
            stock, lane = world.stocks[s], Lane(s)
            self.lanes[s] = lane
            about = {s, stock.issuer} - {None}
            into = [t for t in story.transfers if t.target == s]
            if into and not world.existed_before(s):
                lane.first = self.column_of[id(into[0].event)]
            elif into or (stock.start and self.columns and day(stock.start) > day(self.columns[0].date)):
                lane.older = bool(into)
                if stock.start and day(stock.start) > day(self.columns[0].date):
                    lane.first = self._column(stock.start)
                    lane.first.notes.append(f'{stock_of(stock.name(world.pos_of(day(stock.start))))} starts trading')
                elif into and not stock.start:
                    lane.first = self.column_of[id(into[0].event)]
            if stock.replaced_by:
                lane.last = self.column_of[id(stock.replaced_by)]
            elif stock.last_day:
                last = day(stock.last_day, True)
                until = max(last + timedelta(SNAP_DAYS), day(stock.delisted, True) if stock.delisted else last)
                lane.last = self._column(last, until, about)
                lane.last.notes.append(f'{stock_of(stock.last_name())} stops trading')
            for e in story.events:
                if s in e.splits:
                    lane.splits.setdefault(self.column_of[id(e)], []).append(e)
            lane.cash = [(self.column_of[id(e)], _cash_label(e.cash), e)
                         for e, _, paid_on in story.cash_alone if paid_on == s]
            self._make_parts(lane, stock, about)

    def _make_parts(self, lane, stock, about):
        """Cut the bar where the ticker or the name changes."""
        lane.parts = [[lane.first, None, []]]
        for before, ticker in zip([None, *stock.tickers], stock.tickers):
            if before and ticker.start and not (before.end is None or day(ticker.start) <= day(before.end, True)):
                start = day(ticker.start)
                gap = (start - day(before.end, True)).days
                column = self._column(day(before.end, True), start, about, start) if gap <= SNAP_DAYS else self._column(ticker.start)
                column.notes.append(f'Ticker {before.symbol} becomes {ticker.symbol}')
                lane.parts.append([column, None, []])
            lane.parts[-1][2].append(ticker)
        if stock.issuer and stock.only_one:
            for e in self.story.events:
                c = self.column_of[id(e)]
                if stock.issuer in e.renamed and self._within(c, lane):
                    if not any(p[0] is c for p in lane.parts):
                        lane.parts.append([c, None, []])
        order = {id(c): i for i, c in enumerate(self.columns)}
        lane.parts.sort(key=lambda p: order.get(id(p[0]), -1))
        shown = None
        for part, following in zip(lane.parts, [*lane.parts[1:], None]):
            # The name that held during the part, so as it was when the next one began
            until = following[0].date if following else None
            pos = min((e.pos for e in following[0].events), default=self.world.pos_of(day(until))) if following else None
            name = stock.name(pos) if following else stock.last_name()
            part[1] = name if name != shown else None
            shown = name
        lane.name = shown

    def _within(self, column, lane):
        i = self.columns.index
        return (lane.first is None or i(column) > i(lane.first)) and (lane.last is None or i(column) < i(lane.last))

    def _span(self, lane):
        """The numbers of a bar's first and last columns; -1 is the left edge."""
        return (-1 if lane.first is None else self.columns.index(lane.first),
                len(self.columns) if lane.last is None else self.columns.index(lane.last))

    # Captions

    def _write_captions(self):
        for c in self.columns:
            steps = {}
            for e in c.events:
                steps.setdefault(id(e.root), []).append(e)
            groups = [(events[0].root, [t for t in [self._caption(events)] if t]) for events in steps.values()]
            groups = [(root, texts[0]) for root, texts in groups if texts]
            texts = [text for _, text in groups]
            in_order = all(self.world.follows(b[0], a[0]) for a, b in zip(groups, groups[1:]))
            lines = []
            if len(texts) > 1 and in_order:
                count = NUMBERS[len(texts)].capitalize() if len(texts) < len(NUMBERS) else str(len(texts))
                lines += [(0, f'{count} steps, in this order:')]
            for i, text in enumerate(texts, 1):
                mark = '' if len(texts) == 1 else f'{i}. ' if in_order else '• '
                indent = width(mark, 13.5)
                for j, line in enumerate(wrap(text, CAPTION - indent, 13.5)):
                    lines.append((0, mark + line) if j == 0 else (indent, line))
            for note in dict.fromkeys(self._reused_tickers(c) + c.notes):
                lines += [(0, line) for line in wrap(note, CAPTION, 13.5)]
            c.lines = lines

    def _caption(self, events):
        """One event in words, from what the data says it did. `events` are it and its parts."""
        name = lambda s, e: self.world.stocks[s].name(e.pos)
        said = []
        root = events[0].root
        for e in events:
            if e.combined:
                company = lambda c: self.world.name(c, e.pos)
                under = join(sorted(map(company, e.under))) if e.under else None
                others = sorted(company(c) for c in e.combined if c not in e.under)
                if not others:
                    continue
                if not under:
                    said.append(f'{join(others)} merge')
                elif len(others) == 1:
                    said.append(f'{others[0]} {"merges into" if set(e.under) & set(e.combined) else "comes under"} {under}')
                else:
                    said.append(f'{join(others)} merge {"into" if set(e.under) & set(e.combined) else "under"} {under}')
            for s in e.splits:
                if e.per and e.got:
                    kind = 'reverse split' if e.per > e.got else 'split'
                    said.append(f'{show_number(e.got)}-for-{show_number(e.per)} {kind} of {stock_of(name(s, e))}')
                else:
                    said.append(f'Split of {stock_of(name(s, e))}')
            if e.cash and e.takes:
                holders = stock_of(join(dict.fromkeys(name(s, e) for _, s in e.takes)))
                offered = 'could get' if any(kind == 'splitoff' for kind, _ in e.takes) else 'got'
                said.append(f'Holders of {holders} {offered} {show_money(e.cash)} in cash for each share')
            for c in e.renamed:
                before, after = e.names
                text = f'{before or self.world.name(c, e.pos)} renamed {after or "(the data gives no new name)"}'
                stocks = [s for s in self.world.stocks.values() if s.issuer == c]
                if stocks and all(s.ended and s.id in self.lanes and self.lanes[s.id].last is not None
                                  and self.lanes[s.id].last.date < e.date for s in stocks):
                    text = sentences([text]) + ' Its own stock was already gone'
                said.append(text)
            for g in e.gives:
                kinds = {k for k, _ in e.takes}
                if 'spinoff' in kinds:
                    said.append(f'{name(g, e)} spun off')
                elif 'splitoff' in kinds:
                    said.append(f'{name(g, e)} split off')
                elif kinds and not root.combined:
                    said.append(f'{stock_of(join(name(s, e) for _, s in e.takes))} exchanged for {stock_of(name(g, e))}')
        if not said:
            if root.combined and any(e.takes for e in events):  # the merger itself isn't about a drawn company
                return self._caption([root]) if root not in events else None
            said = [e.label for e in events if e.other or e.takes]
        return sentences(said)[:None if len(said) > 1 or said[0].endswith('.') else -1]

    def _reused_tickers(self, column):
        notes = []
        for lane in self.lanes.values():
            if lane.first is not column or lane.older:
                continue
            stock = self.world.stocks[lane.stock]
            for t in stock.tickers[:1]:
                used = any(o.symbol == t.symbol and o.end and t.start and day(o.end, True) < day(t.start)
                           for s in self.world.stocks.values() if s is not stock for o in s.tickers)
                if used:
                    pos = max((e.pos for e in column.events), default=0) + 1
                    notes.append(f'{stock.name(pos)} takes over the {t.symbol} ticker')
        return notes

    # Rows

    def _order_rows(self):
        rows = []
        for s in self.story.stocks:
            lane = self.lanes[s]
            for row in rows:
                if self._can_share(row[-1], lane):
                    row.append(lane)
                    break
            else:
                rows.append([lane])
        for i, row in enumerate(rows):
            for lane in row:
                lane.row = i
        edges = []
        for t in self.story.transfers:
            a, b, at = self.lanes[t.source].row, self.lanes[t.target].row, self.columns.index(self.column_of[id(t.event)])
            cost = [1 + 10 * any(self._span(lane)[0] <= at <= self._span(lane)[1] for lane in row) for row in rows]
            edges.append((a, b, cost))
        # Build the order from the top down. A row costs something for each arrow that passes it.
        best = {frozenset(): (0, ())}
        for _ in rows:
            longer = {}
            for done, (cost, order) in best.items():
                for r in range(len(rows)):
                    if r not in done:
                        extra = sum(c[r] for a, b, c in edges if r not in (a, b) and (a in done) != (b in done))
                        key, value = done | {r}, (cost + extra, order + (r,))
                        if key not in longer or value < longer[key]:
                            longer[key] = value
            best = dict(sorted(longer.items(), key=lambda kv: kv[1])[:BEAM])
        order = min(best.values())[1]
        self.rows = [rows[r] for r in order]
        for i, row in enumerate(self.rows):
            for lane in row:
                lane.row = i

    def _can_share(self, earlier, later):
        """Two stocks share a row only if they had the same ticker, one after the other."""
        symbols = lambda lane: {t.symbol for t in self.world.stocks[lane.stock].tickers}
        return bool(symbols(earlier) & symbols(later)) and not later.older \
            and self._span(earlier)[1] < self._span(later)[0] \
            and not any({t.source, t.target} == {earlier.stock, later.stock} for t in self.story.transfers)

    # Arrows

    def _place_arrows(self):
        self.arrows = []
        for c in self.columns:
            placed = []
            here = [t for t in self.story.transfers if self.column_of[id(t.event)] is c]
            for t in sorted(here, key=lambda t: t.kind != 'exchange'):
                a, b = self.lanes[t.source], self.lanes[t.target]
                low, high = sorted((a.row, b.row))
                slot = 0
                while any(s == slot and low < h and l < high for s, l, h in placed):
                    slot += 1
                placed.append((slot, low, high))
                self.arrows.append({'transfer': t, 'column': c, 'dx': slot * SLOT, 'from': a, 'to': b, 'low': low, 'high': high})
                if a.last is c:
                    a.last_dx = max(a.last_dx, slot * SLOT)
        for lane in self.lanes.values():
            starts = [a['dx'] for a in self.arrows if a['to'] is lane and a['column'] is lane.first]
            if starts and not lane.older:
                lane.first_dx = min(starts)

    def _split_places(self, lane):
        """[(column, dx, event)]: after the arrows of its day, unless it came before them."""
        places = []
        for c, splits in lane.splits.items():
            arrows = [a for a in self.arrows if a['column'] is c and lane in (a['from'], a['to'])]
            right = 32 + max([a['dx'] for a in arrows], default=-32)
            left = -32
            for e in splits:
                if arrows and lane.first is not c and all(a['transfer'].event.pos > e.pos for a in arrows):
                    places.append((c, left, e))
                    left -= 48
                else:
                    places.append((c, right if arrows or any(p[0] is c for p in lane.parts) else 0, e))
                    right += 48
        return places

    def _cash_places(self, lane):
        """[(column, dx of the left edge, width, label)]: after the end of a bar that ends with it,
        otherwise on the bar, after whatever else happened that day."""
        places, used = [], {}
        for c, label, e in lane.cash:
            w = width(label, 13, True) + 16
            dx = used.get(id(c))
            if dx is None and c is lane.last:
                dx = lane.last_dx + 12
            elif dx is None:
                dx = max([10] + [a['dx'] + 12 for a in self.arrows if a['column'] is c and lane in (a['from'], a['to'])] +
                         [p_dx + 30 for p_c, p_dx, _ in self._split_places(lane) if p_c is c])
            places.append((c, dx, w, label))
            used[id(c)] = dx + w + 8
        return places

    # Horizontal spacing

    def _space_columns(self):
        """Find the narrowest columns in which every text fits."""
        n = len(self.columns)
        index = {id(c): i for i, c in enumerate(self.columns)}
        index[id(None)] = -1
        room = [[0] * (n + 1) for _ in range(n + 1)]  # room[i][j]: least distance between columns i-1 and j

        def need(i, j, w):
            if i < j:
                room[i + 1][j] = max(room[i + 1][j], w)

        for i in range(n):
            need(i, i + 1, max([dx + width(t, 13.5) for dx, t in self.columns[i].lines] +
                               [width(show_date(self.columns[i].date), 15, True)]) + 14)
        need(-1, 0, 110)
        for lane in self.lanes.values():
            splits, cash = self._split_places(lane), self._cash_places(lane)
            crossing = [(a['column'], a['dx']) for a in self.arrows if a['low'] < lane.row < a['high']]
            above = [(a['column'], a['dx']) for a in self.arrows if a['low'] < lane.row <= a['high']]
            first, last = self._span(lane)
            for part, following in zip(lane.parts, [*lane.parts[1:], None]):
                c, name, tickers = part
                i = index[id(c)]
                dx = lane.first_dx if c is lane.first else 0
                dx = max([dx] + [k_dx + k_w - 4 for k_c, k_dx, k_w, _ in cash if k_c is c] + [p_dx + 26 for p_c, p_dx, _ in splits if p_c is c and p_dx >= 0] +
                         [a_dx + 6 for a_c, a_dx in crossing if a_c is c] +
                         [a_dx for a_c, a_dx in above if a_c is c]) + 12
                part.append(dx)
                stops = [(index[id(following[0])], 0) if following else (last, lane.last_dx if last < n else -18)]
                on_bar = stops + [(index[id(k_c)], k_dx - 8) for k_c, k_dx, _, _ in cash if k_c is not lane.last] + [(index[id(p_c)], p_dx - 26) for p_c, p_dx, _ in splits] + \
                    [(index[id(a_c)], a_dx - 8) for a_c, a_dx in crossing]
                over_bar = stops + [(index[id(a_c)], a_dx - 10) for a_c, a_dx in above]
                text = sum(self._chip_width(t.symbol) + 8 + width(self._period(t), 13.5) + 14 for t in tickers)
                for j, stop in on_bar:
                    need(i, j, dx + text - stop)
                if name:
                    for j, stop in over_bar:
                        need(i, j, dx + width(name, 14.5, True) + 10 - stop)
            for c, dx, w, _ in cash:
                nexts = [self._span(o)[0] for o in self.rows[lane.row] if self._span(o)[0] > index[id(c)]] + \
                    [index[id(p[0])] for p in lane.parts] + [index[id(p_c)] for p_c, _, _ in splits] + [n]
                for j in nexts:
                    need(index[id(c)], j, dx + w + 36)
                for a_c, a_dx in crossing:
                    need(index[id(c)], index[id(a_c)], dx + w + 12 - a_dx)
        for company, periods in self._ownerships():
            for owner, start, end in periods:
                i = self._near(start) if start else -1
                j = self._near(end) if end else n
                if i is not None and j is not None:
                    need(i, j, width(self._owner_name(owner, start, end), 13.5) + 26)
        xs = [LEFT]
        for j in range(n + 1):
            xs.append(max(xs[i] + (room[i][j] or 0) for i in range(j + 1)))
        for c, x in zip(self.columns, xs[1:]):
            c.x = x
        title = width(self._title(), 28, True) + LEFT
        self.right = max(xs[-1], title, 900)

    def _near(self, when):
        """The number of the column at a date, give or take a few days."""
        near = [(abs((day(c.date) - day(when)).days), i) for i, c in enumerate(self.columns)]
        return min(near)[1] if near and min(near)[0] <= SNAP_DAYS else None

    def _x(self, when):
        """Where a date is: at its column, or in between by the calendar."""
        i = self._near(when)
        if i is not None:
            return self.columns[i].x
        before = [c for c in self.columns if day(c.date) < day(when)]
        after = [c for c in self.columns if day(c.date) > day(when)]
        if not before:
            return LEFT
        if not after:
            return (before[-1].x + self.right) / 2
        a, b = before[-1], after[0]
        return a.x + (b.x - a.x) * (day(when) - day(a.date)).days / (day(b.date) - day(a.date)).days

    @staticmethod
    def _chip_width(symbol):
        return width(symbol, 16, True) + 16

    @staticmethod
    def _period(ticker):
        return show_period(ticker.start, ticker.end)

    # Vertical spacing, and a free place for each ratio

    def _space_rows(self):
        levels = [1 if i else 0 for i in range(len(self.rows))]
        taken = {}  # (row below, level) -> [(from x, to x)]
        for a in self.arrows:
            a['x'] = a['column'].x + a['dx']
        for a in self.arrows:
            t = a['transfer']
            a['text'] = self._ratio(t)
            w = width(a['text'], 13, True) + 16
            gaps = list(range(a['low'] + 1, a['high'] + 1))
            if a['to'].row < a['from'].row:
                gaps.reverse()
            gaps = gaps[::-1]  # the one next to the target first
            sides = [-w - 9, 9] if t.kind == 'exchange' else [9, -w - 9]

            def fits(gap, level, x):
                others = [(b['x'] - 9, b['x'] + 9) for b in self.arrows if b is not a and b['low'] < gap <= b['high']]
                return LEFT <= x and x + w <= self.right and \
                    all(x + w < l or x > r for l, r in others + taken.get((gap, level), []))
            places = [(gap, level, a['x'] + side) for gap in gaps for side in sides for level in range(levels[gap])]
            spot = next((p for p in places if fits(*p)), None)
            while not spot and levels[gaps[0]] < 6:
                levels[gaps[0]] += 1
                spot = next((p for p in [(gaps[0], levels[gaps[0]] - 1, a['x'] + side) for side in sides] if fits(*p)), None)
            gap, level, x = spot or places[0]
            taken.setdefault((gap, level), []).append((x - 4, x + w + 4))
            a['tag'] = (gap, level, x, w)
        self.top = 126 + 18 * max([len(c.lines) for c in self.columns], default=0) + 22
        self.starts = self.story.starts if self.columns else []
        self.heads = [wrap(self.world.stocks[s].name(0), SHARES - 10, 13.5) for s in self.starts]
        self.top = max(self.top, 126 + 18 * max([len(h) + 1 for h in self.heads], default=0) + 22)
        y, self.gap_y, self.row_y = self.top, [], []
        for i in range(len(self.rows)):
            self.gap_y.append(y + 12)
            y += (12 if i else 0) + levels[i] * TAG + NAME
            self.row_y.append(y)
            y += BAR
        self.held = [self.story.holdings(s, self.shares) for s in self.starts]
        currencies = max((len(cash) for _, cash in self.held), default=0)
        self.bottom = y + (CASH_ROW + 20 * (currencies - 1) if currencies else 0)

    @staticmethod
    def _ratio(t):
        cash = f' and {_cash_label(t.cash)}' if t.cash else ''
        if not t.ratio:
            return 'ratio not in the data' + cash
        if t.kind == 'spinoff':
            return f'+{show_number(t.got)} for every {show_number(t.per)}' + cash
        text = f'{show_number(t.ratio)} for each 1' + cash
        return text + ', only if you chose to swap' if t.kind == 'splitoff' else text

    # Ownership of the companies

    def _ownerships(self):
        found = []
        order = {self.world.stocks[s].issuer: i for i, s in reversed(list(enumerate(self.story.stocks)))}
        for c in sorted(self.story.companies, key=lambda c: (order.get(c, len(order)), self.world.name(c), str(c))):
            periods = self.world.ownerships(c)
            if periods and self.columns:
                found.append((c, periods))
        return found

    def _owner_name(self, owner, start, end):
        """Its name when it became the owner or, if that isn't known, when it stopped."""
        when = start or end
        return self.world.name(owner, self.world.pos_of(day(when)) if when else None)

    # Drawing

    def _text(self, x, y, text, size=14, weight=400, fill=INK, anchor='start', more=''):
        self.out.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
                        f'text-anchor="{anchor}"{more}>{escape(text)}</text>')

    def _line(self, x1, y1, x2, y2, stroke, w=1, more=''):
        self.out.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="{w}"{more}/>')

    def _title(self):
        names = [self.world.stocks[self.story.subject].last_name()]
        years = [e.date[:4] for e in self.story.events]
        span = f', {min(years)} to {max(years)}' if years and min(years) != max(years) else f', {years[0]}' if years else ''
        return f'The story of {stock_of(names[0])}{span}'

    def svg(self):
        out, right = self.out, self.right
        share_x = [right + 70 + i * SHARES for i in range(len(self.starts))]
        full = (share_x[-1] + SHARES / 2 if share_x else right) + 40
        self._text(LEFT, 48, self._title(), 28, 700)
        intro = ('Each bar is one stock. The black label is its ticker, with the first and last day it had that ticker. '
                 'Events are in date order; the spacing is not to scale.')
        self._text(LEFT, 76, intro, 15, 400, GRAY)
        full = max(full, 2 * LEFT + width(intro, 15))
        owned = self._ownerships()
        band = self.bottom + 34
        lines_end = band + (30 + 54 * len(owned) if owned else -14)
        for c in self.columns:
            self._line(c.x, self.top - 8, c.x, lines_end, '#d9d9d9', 1, ' stroke-dasharray="3 5"')
            self._text(c.x - 4, 116, show_date(c.date), 15, 700)
            for i, (dx, line) in enumerate(c.lines):
                self._text(c.x - 4 + dx, 136 + i * 18, line, 13.5, 400, GRAY)
        for row in self.rows:
            for lane in row:
                self._draw_lane(lane)
        for a in self.arrows:
            self._draw_arrow(a)
        for a in self.arrows:
            gap, level, x, w = a['tag']
            y = self.gap_y[gap] + level * TAG
            out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="21" rx="4" fill="#fff" '
                       f'stroke="{COLORS[a["transfer"].kind]}" stroke-width="1.5"/>')
            self._text(x + w / 2, y + 15, a['text'], 13, 600, INK, 'middle')
        self._draw_shares(share_x)
        y = self._draw_ownerships(owned, band) if owned else self.bottom + 20
        y, legend_right = self._draw_legend(y + 38)
        full = max(full, legend_right + 20)
        for text in self._notes():
            y += 20
            for line in wrap(text, full - 2 * LEFT, 13.5):
                self._text(LEFT, y, line, 13.5, 400, GRAY)
                y += 18
            y -= 18
        height = y + 30
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {full:.0f} {height:.0f}" width="{full:.0f}" '
                f'height="{height:.0f}" font-family="Helvetica, Arial, sans-serif">'
                f'<rect width="{full:.0f}" height="{height:.0f}" fill="#fff"/>' + ''.join(out) + '</svg>')

    def _draw_lane(self, lane):
        stock, out = self.world.stocks[lane.stock], self.out
        y = self.row_y[lane.row]
        x1 = LEFT if lane.first is None else lane.first.x + lane.first_dx
        x2 = self.right if lane.last is None else lane.last.x + lane.last_dx
        chosen = lane.stock == self.story.subject
        fill, edge = (GONE, GONE_EDGE) if stock.ended else (LIVE, LIVE_EDGE)
        if chosen:
            edge = INK
        stroke = f'fill="{fill}" stroke="{edge}" stroke-width="{2.5 if chosen else 1}"'
        out.append(f'<g class="stock" data-stock="{escape(str(lane.stock))}"><title>'
                   f'{escape("The stock this story starts from" if chosen else f"Tell the story of {stock_of(lane.name)}")}</title>')
        if lane.older and lane.first is not None:
            self._line(x1 - 40, y + BAR / 2, x1, y + BAR / 2, LIVE_EDGE, 2, ' stroke-dasharray="4 4"')
        if lane.last is None:
            out.append(f'<path d="M{x1:.1f},{y} H{x2 - 18:.1f} L{x2:.1f},{y + BAR / 2} L{x2 - 18:.1f},{y + BAR} H{x1:.1f} Z" {stroke}/>')
        else:
            out.append(f'<rect x="{x1:.1f}" y="{y}" width="{x2 - x1:.1f}" height="{BAR}" rx="3" {stroke}/>')
        for c, name, tickers, dx in lane.parts:
            x = (LEFT if c is None else c.x)
            if c is not lane.first:
                self._line(x, y, x, y + BAR, edge)
            x += dx
            if name:
                self._text(x, y - 9, name, 14.5, 600)
            if not stock.listed:
                self._text(x, y + 31, 'never listed', 13.5, 400, GRAY)
            for t in tickers:
                w = self._chip_width(t.symbol)
                out.append(f'<rect x="{x:.1f}" y="{y + 12}" width="{w:.1f}" height="26" rx="4" fill="{INK}"/>')
                self._text(x + w / 2, y + 30.5, t.symbol, 16, 700, '#fff', 'middle')
                self._text(x + w + 8, y + 31, self._period(t), 13.5, 400, GRAY)
                x += w + 8 + width(self._period(t), 13.5) + 14
        for c, dx, e in self._split_places(lane):
            x = c.x + dx
            out.append(f'<path d="M{x:.1f},{y + 2} L{x + 23:.1f},{y + 25} L{x:.1f},{y + 48} L{x - 23:.1f},{y + 25} Z" fill="{INK}"/>')
            label = f'{show_number(e.per)}→{show_number(e.got)}' if e.per and e.got else '?'
            self._text(x, y + 29.5, label, 12.5 if len(label) < 4 else 10.5, 700, '#fff', 'middle')
        for c, dx, w, label in self._cash_places(lane):
            x = c.x + dx
            if c is lane.last:
                self._line(x2, y + 25, x, y + 25, CASH, 3)
            out.append(f'<rect x="{x:.1f}" y="{y + 14}" width="{w:.1f}" height="22" rx="11" fill="{CASH}"/>')
            self._text(x + w / 2, y + 29.5, label, 13, 600, '#fff', 'middle')
        out.append('</g>')

    def _draw_arrow(self, a):
        x, color = a['x'], COLORS[a['transfer'].kind]
        down = a['to'].row > a['from'].row
        y1 = self.row_y[a['from'].row] + (BAR if down else 0)
        y2 = self.row_y[a['to'].row] + (0 if down else BAR)
        for i in range(a['low'] + 1, a['high']):
            if any(self._covers(lane, x) for lane in self.rows[i]):  # passes over a bar
                self.out.append(f'<rect x="{x - 6:.1f}" y="{self.row_y[i] - 2}" width="12" height="{BAR + 4}" fill="#fff"/>')
        s = 1 if down else -1
        self._line(x, y1, x, y2 - s * 9, color, 3)
        self.out.append(f'<path d="M{x - 7:.1f},{y2 - s * 11} L{x + 7:.1f},{y2 - s * 11} L{x:.1f},{y2} Z" fill="{color}"/>')

    def _covers(self, lane, x):
        x1 = LEFT if lane.first is None else lane.first.x + lane.first_dx
        x2 = self.right if lane.last is None else lane.last.x + lane.last_dx
        return x1 - 6 <= x <= x2 + 6

    def _draw_shares(self, xs):
        if not xs:
            return
        self._text(xs[0] - 50, 116, 'Shares held after all this, starting with', 14, 700) if len(xs) > 2 else \
            [self._text(xs[0] - 50, 98 + 18 * i, line, 14, 700) for i, line in enumerate(('Shares held after', 'all this, starting with'))]
        chosen_only = {t.target for t in self.story.transfers if t.kind == 'splitoff'}
        for x, (held, cash), head in zip(xs, self.held, self.heads):
            for i, line in enumerate([f'{self.shares} shares of', *head]):
                self._text(x, 138 + 18 * i, line, 13.5, 400, GRAY, 'middle')
            for i, row in enumerate(self.rows):
                live = [lane.stock for lane in row if not self.world.stocks[lane.stock].ended]
                for s in live or [lane.stock for lane in row if lane.stock in held][:1]:
                    y = self.row_y[i]
                    if s not in held:
                        self._text(x, y + 31, 'only by swapping' if s in chosen_only else 'none', 13, 400, PALE, 'middle')
                    elif held[s] is None:
                        self._text(x, y + 31, 'not known', 13, 400, PALE, 'middle')
                    else:
                        digits = 1 if held[s] >= 1 else 3
                        text = f'{int(held[s] * 10 ** digits + Fraction(1, 2)) / 10 ** digits:,.{digits}f}'
                        text = text.rstrip('0').rstrip('.') if '.' in text else text
                        self._text(x, y + 33, text, 22, 700, INK, 'middle')
            if any(paid for _, paid in self.held):
                y = self.bottom - 12 - 20 * (max(len(paid) for _, paid in self.held) - 1)
                if None in cash.values():
                    self._text(x, y, 'not known', 13, 400, PALE, 'middle')
                elif cash:
                    for i, (k, v) in enumerate(sorted(cash.items())):
                        self._text(x, y + 20 * i, show_money({k: Fraction(int(v * 100 + Fraction(1, 2)), 100)}),
                                   16, 700, CASH, 'middle')
                else:
                    self._text(x, y, 'none', 13, 400, PALE, 'middle')
        if any(paid for _, paid in self.held):
            self._text(self.right, y, 'Cash received along the way', 14, 600, CASH, 'end')

    def _draw_ownerships(self, owned, y):
        self._line(LEFT, y - 14, self.right, y - 14, '#cfcfcf')
        self._text(LEFT, y + 10, 'Who owned the companies themselves', 16, 700)
        for i, (company, periods) in enumerate(owned):
            top = y + 30 + i * 54
            first = periods[0][1]
            then, now = self.world.name(company, self.world.pos_of(day(first)) if first else 0), self.world.name(company)
            self._text(LEFT, top + 12, then if then == now else f'{then}, now {now}', 13.5, 600)
            for owner, start, end in periods:
                name = self._owner_name(owner, start, end)
                x2 = self._x(end) if end else self.right
                x1 = self._x(start) if start else max(LEFT, x2 - width(name, 13.5) - 26)
                x2 = max(x2, x1 + 5)
                room = x2 - x1 - 18
                while name and width(name, 13.5) > room:
                    name = name[:-2].rstrip() + '…' if len(name) > 2 else ''
                dash = '' if start else ' stroke-dasharray="4 3"'
                self.out.append(f'<rect x="{x1 + 1:.1f}" y="{top + 18}" width="{x2 - x1 - 2:.1f}" height="28" rx="3" '
                                f'fill="{"#f4f4f4" if start else "#fff"}" stroke="{GONE_EDGE}"{dash}><title>'
                                f'{escape(self._owner_name(owner, start, end) + ", " + show_period(start, end))}</title></rect>')
                self._text(x1 + 10, top + 37, name, 13.5)
        return y + 30 + len(owned) * 54

    def _draw_legend(self, y):
        x, widest = LEFT, 0
        kinds = {a['transfer'].kind for a in self.arrows}
        ended = {self.world.stocks[s].ended for s in self.story.stocks}
        split = any(lane.splits for lane in self.lanes.values())
        items = [(k, LEGEND[k]) for k in COLORS if k in kinds]
        items += [('split', 'Split: the same stock, in more or fewer shares')] if split else []
        items += [('cash', 'Cash paid to holders')] if any(lane.cash for lane in self.lanes.values()) else []
        items += [(LIVE, 'Still trading')] if False in ended else []
        items += [(GONE, 'Gone')] if True in ended else []
        items += [('chosen', 'The stock you asked for')]
        for kind, text in items:
            w = 38 + width(text, 14) + 30
            if x > LEFT and x + w > self.right + 200:
                x, y = LEFT, y + 28
            if kind in COLORS:
                self._line(x, y - 5, x + 30, y - 5, COLORS[kind], 4)
            elif kind == 'split':
                self.out.append(f'<path d="M{x + 15},{y - 18} L{x + 28},{y - 5} L{x + 15},{y + 8} L{x + 2},{y - 5} Z" fill="{INK}"/>')
            elif kind == 'cash':
                self.out.append(f'<rect x="{x + 1}" y="{y - 14}" width="28" height="18" rx="9" fill="{CASH}"/>')
                self._text(x + 15, y, '$', 13, 700, '#fff', 'middle')
            else:
                fill, edge = {LIVE: (LIVE, LIVE_EDGE), GONE: (GONE, GONE_EDGE), 'chosen': ('#fff', INK)}[kind]
                self.out.append(f'<rect x="{x + 2}" y="{y - 14}" width="26" height="18" rx="3" fill="{fill}" stroke="{edge}" '
                                f'stroke-width="{2.5 if kind == "chosen" else 1}"/>')
            self._text(x + 38, y, text, 14)
            x += w
            widest = max(widest, x)
        return y + 8, widest

    def _notes(self):
        notes = []
        if self.starts:
            swaps = 'no swaps where holders had a choice, ' if any(t.kind == 'splitoff' for t in self.story.transfers) else ''
            notes.append(f'Share counts assume no buying or selling, {swaps}and fractions kept (in practice they are usually '
                          'paid in cash).' + (' Cash is before tax.' if any(cash for _, cash in self.held) else ''))
        for way, text in (('out', 'Side branches that are not drawn: '),
                          ('in', 'Not drawn, although holders of it got some of the stock here: ')):
            names = [self.world.stocks[f[0]].last_name() for f in self.story.left_out if f[2] == way]
            if names:
                notes.append(sentences([text + join(dict.fromkeys(names))]))
        return notes + list(dict.fromkeys(self.story.warnings))


def draw(story, shares=100):
    """The story as SVG. Each bar is a <g class="stock" data-stock="its IRI">."""
    return Page(story, shares).svg()
