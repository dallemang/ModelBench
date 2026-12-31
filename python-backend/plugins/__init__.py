"""Plug-ins: views made for one kind of model, such as the story of a stock.

A model asks for a plug-in by name, in a view file:

    <https://example.com/my-model/> ms:plugin "stock-story" .

OntoBench then shows a button for it. Loading a file can only ask for a plug-in that is
installed here; it never brings code with it.

A plug-in is a package in this folder with
    __init__.py   PLUGIN = {"id", "name", "description"}
    routes.py     router, a FastAPI router whose endpoints are served under /plugins/<id>/
and a module in js/plugins/ for its page (see js/plugins.js). To install one, add its package
to INSTALLED. Plug-ins read the data through main.find_triples and never keep triples.
"""
from importlib import import_module

INSTALLED = ["stock_story"]


def installed():
    """{plug-in id: its PLUGIN}"""
    plugins = [import_module(f"{__name__}.{package}").PLUGIN for package in INSTALLED]
    return {plugin["id"]: plugin for plugin in plugins}


def add_routes(app):
    for package in INSTALLED:
        plugin = import_module(f"{__name__}.{package}").PLUGIN
        app.include_router(import_module(f"{__name__}.{package}.routes").router, prefix=f"/plugins/{plugin['id']}")
