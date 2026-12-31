"""FastAPI dependencies."""

import sqlite3
from collections.abc import AsyncIterator
from datetime import datetime

from fastapi import Request

from mealplanner.db import connect
from mealplanner.grocery.info import GroceryInfo
from mealplanner.llm.client import LLMClient
from mealplanner.nutrition.catalog import Catalog
from mealplanner.photos.source import PhotoSource


def get_llm_client(request: Request) -> LLMClient:
    client: LLMClient = request.app.state.llm_client
    return client


async def get_db(request: Request) -> AsyncIterator[sqlite3.Connection]:
    """One connection per request, closed afterwards.

    Async so the connection is made and used on the event loop thread (sqlite3 objects are
    bound to their creating thread); the queries are short and local.
    """
    conn = connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_catalog(request: Request) -> Catalog:
    catalog: Catalog = request.app.state.catalog
    return catalog


def get_grocery_info(request: Request) -> GroceryInfo:
    info: GroceryInfo = request.app.state.grocery_info
    return info


def get_photo_source(request: Request) -> PhotoSource | None:
    source: PhotoSource | None = request.app.state.photo_source
    return source


def get_now(request: Request) -> datetime:
    now: datetime = request.app.state.clock()
    return now
