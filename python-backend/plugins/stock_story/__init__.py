"""The story of a stock: where it came from, and what came out of it, on one page.

engine.py works the story out from the data and draw.py draws it. Neither uses OntoBench, so
they also run on their own (__main__.py). routes.py connects them to OntoBench.
"""
PLUGIN = {
    "id": "stock-story",
    "name": "Stock story",
    "description": "Where a stock came from and what came out of it, on one page",
}
