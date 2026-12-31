"""The stock story's endpoints, under /plugins/stock-story/."""
from fastapi import APIRouter, HTTPException
from rdflib import URIRef

import main

from .draw import draw
from .engine import Story, StoryError, World, find

router = APIRouter()


def _world():
    if not main.is_dataset_loaded():
        raise HTTPException(status_code=400, detail="No dataset currently loaded")
    return World(main.find_triples)


@router.get("/find")
def find_endpoint(q: str = ""):
    """The stocks a ticker, company name or CIK could mean; all listed stocks if q is empty"""
    return find(_world(), q)


@router.get("/story")
def story_endpoint(stock: str, family: bool = False):
    """The picture for one stock, as SVG; family adds the side branches"""
    try:
        story = Story(_world(), URIRef(stock), family)
    except StoryError as error:
        raise HTTPException(status_code=404, detail=str(error))
    world = story.world
    left_out = {str(s): world.stocks[s].last_name() for s, _, _ in story.left_out}
    return {"svg": draw(story), "name": world.stocks[story.subject].last_name(),
            "left_out": [{"stock": s, "name": name} for s, name in left_out.items()]}
