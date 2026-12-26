# Endpoint API dei post. Ogni route legge la richiesta (path, query, body,
# utente dal token), chiama un metodo di PostService e restituisce il risultato:
# la logica vive in services/post_service.py. Gli errori (404, 403) li solleva
# il service come eccezioni di dominio e li traduce main.py.

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.config import settings
from app.schemas.posts import (
    PaginatedPostsResponse,
    PostCreate,
    PostResponse,
    PostUpdate,
)
from app.services.post_service import PostServiceDep
from app.utils.auth import CurrentUser

router = APIRouter()


@router.get("", response_model=PaginatedPostsResponse)
async def get_posts(
    post_service: PostServiceDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = settings.posts_per_page,
):
    page = await post_service.list_posts(skip=skip, limit=limit)
    return PaginatedPostsResponse.model_validate(page)


@router.get("/{post_id}", response_model=PostResponse)
async def get_post(post_id: int, post_service: PostServiceDep):
    return await post_service.get_post(post_id)


@router.post(
    "",
    response_model=PostResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_post(
    post: PostCreate,
    current_user: CurrentUser,
    post_service: PostServiceDep,
):
    return await post_service.create_post(current_user, post)


@router.put("/{post_id}", response_model=PostResponse)
async def update_post_full(
    post_id: int,
    post_data: PostCreate,
    current_user: CurrentUser,
    post_service: PostServiceDep,
):
    return await post_service.replace_post(post_id, current_user, post_data)


@router.patch("/{post_id}", response_model=PostResponse)
async def update_post_partial(
    post_id: int,
    post_data: PostUpdate,
    current_user: CurrentUser,
    post_service: PostServiceDep,
):
    return await post_service.update_post(post_id, current_user, post_data)


@router.delete("/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post(
    post_id: int,
    current_user: CurrentUser,
    post_service: PostServiceDep,
):
    await post_service.delete_post(post_id, current_user)
