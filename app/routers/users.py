# Endpoint API degli utenti. Come routers/posts.py: le route leggono la
# richiesta e delegano a UserService (e a PostService per i post di un utente).

from typing import Annotated

from fastapi import APIRouter, Query, UploadFile, status

from app.core.config import settings
from app.schemas.posts import PaginatedPostsResponse
from app.schemas.users import (
    UserCreate,
    UserPrivateResponse,
    UserPublicResponse,
    UserUpdate,
)
from app.services.post_service import PostServiceDep
from app.services.user_service import UserServiceDep
from app.utils.auth import CurrentUser

router = APIRouter()


@router.get("/me", response_model=UserPrivateResponse)
async def get_current_user(current_user: CurrentUser):
    return current_user


@router.get("/{user_id}", response_model=UserPublicResponse)
async def get_user(user_id: int, user_service: UserServiceDep):
    return await user_service.get_user(user_id)


@router.get("/{user_id}/posts", response_model=PaginatedPostsResponse)
async def get_user_posts(
    user_id: int,
    user_service: UserServiceDep,
    post_service: PostServiceDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = settings.posts_per_page,
):
    # Solleva UserNotFoundError (404) se l'utente non esiste: senza questo
    # controllo un utente inesistente risponderebbe con una lista vuota.
    await user_service.get_user(user_id)

    page = await post_service.list_posts(skip=skip, limit=limit, author_id=user_id)
    return PaginatedPostsResponse.model_validate(page)


@router.post(
    "",
    response_model=UserPrivateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_user(user: UserCreate, user_service: UserServiceDep):
    return await user_service.create_user(user)


@router.patch("/{user_id}", response_model=UserPublicResponse)
async def update_user_partial(
    user_id: int,
    user_data: UserUpdate,
    current_user: CurrentUser,
    user_service: UserServiceDep,
):
    return await user_service.update_user(user_id, current_user, user_data)


@router.patch("/{user_id}/picture", response_model=UserPrivateResponse)
async def upload_profile_picture(
    user_id: int,
    file: UploadFile,
    current_user: CurrentUser,
    user_service: UserServiceDep,
):
    # Leggere il file caricato è compito del router (UploadFile è HTTP);
    # al service arrivano solo i byte.
    image_bytes = await file.read()
    return await user_service.update_profile_picture(
        user_id, current_user, image_bytes
    )


@router.delete("/{user_id}/picture", response_model=UserPrivateResponse)
async def delete_user_picture(
    user_id: int,
    current_user: CurrentUser,
    user_service: UserServiceDep,
):
    return await user_service.delete_profile_picture(user_id, current_user)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: int,
    current_user: CurrentUser,
    user_service: UserServiceDep,
):
    await user_service.delete_user(user_id, current_user)
