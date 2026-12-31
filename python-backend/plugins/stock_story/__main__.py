"""Draws a stock's story from the command line, without OntoBench. From python-backend:

    python -m plugins.stock_story FOLDER_OR_FILE... --find DOW            which stocks DOW has meant
    python -m plugins.stock_story FOLDER_OR_FILE... --find "DOW 2016-06-01" -o dow.svg
    python -m plugins.stock_story FOLDER_OR_FILE... --stock IRI -o story.svg [--family] [--shares 300]
"""
import argparse
import sys
from pathlib import Path

from rdflib import Graph, URIRef

from .draw import draw
from .engine import Story, StoryError, World, find

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument('data', nargs='+', type=Path)
start = parser.add_mutually_exclusive_group(required=True)
start.add_argument('--find', metavar='TEXT', help='a ticker, company name or CIK, with an optional date')
start.add_argument('--stock', metavar='IRI')
parser.add_argument('--family', action='store_true', help='also draw the side branches')
parser.add_argument('--shares', type=int, default=100, help='how many shares to start with (100)')
parser.add_argument('-o', '--output', type=Path)
args = parser.parse_args()

graph = Graph()
for path in args.data:
    for file in sorted(path.glob('**/*.ttl')) if path.is_dir() else [path]:
        graph.parse(file)
world = World(graph.triples)

stock = args.stock
if args.find is not None:
    found = find(world, args.find)
    if found['message']:
        print(found['message'])
    if found['message'] or not args.output or len(found['matches']) != 1:
        for m in found['matches']:
            tickers = ', '.join(f"{t['symbol']} {t['period']}" for t in m['tickers']) or 'never listed'
            print(f"  {m['name']} stock ({tickers}). {m['story']}\n    {m['stock']}")
        sys.exit(0 if found['matches'] else 1)
    stock = found['matches'][0]['stock']
try:
    svg = draw(Story(world, URIRef(stock), args.family), args.shares)
except StoryError as error:
    sys.exit(str(error))
if args.output:
    args.output.write_text(svg, encoding='utf-8')
else:
    print(svg)
