# Pagine HTML renderizzate con Jinja2. Usano gli stessi service delle API
# JSON: la home e la lista /api/posts eseguono la stessa query, scritta una
# volta sola in PostService.
#
# include_in_schema=False sul router esclude tutte queste route dalla
# documentazione /docs, che descrive solo l'API.
# `name` è il nome usato da url_for() nei template per costruire i link.

from fastapi import APIRouter, Request

from app.core.config import settings
from app.core.templates import templates
from app.services.post_service import PostServiceDep
from app.services.user_service import UserServiceDep

router = APIRouter(include_in_schema=False)


@router.get("/login")
async def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html.j2", {"title": "Login"})


@router.get("/register")
async def register_page(request: Request):
    return templates.TemplateResponse(
        request, "register.html.j2", {"title": "Register"}
    )


@router.get("/account")
async def account_page(request: Request):
    return templates.TemplateResponse(
        request, "account.html.j2", {"title": "Account"}
    )


@router.get("/forgot-password")
async def forgot_password_page(request: Request):
    return templates.TemplateResponse(
        request, "forgot_password.html.j2", {"title": "Forgot Password"}
    )


@router.get("/reset-password")
async def reset_password_page(request: Request):
    response = templates.TemplateResponse(
        request, "reset_password.html.j2", {"title": "Reset Password"}
    )
    # Il reset token sta nell'URL (/reset-password?token=...). Quando la pagina
    # carica una risorsa esterna (font Google, Bootstrap da jsdelivr) o
    # l'utente clicca un link, il browser può mandare al sito di destinazione
    # l'header Referer, cioè l'URL di provenienza, token compreso.
    # no-referrer impedisce al browser di inviarlo da questa pagina. Serve solo
    # qui perché è l'unica pagina con un segreto nell'URL.
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/", name="home")
@router.get("/posts", name="posts")
async def home(request: Request, post_service: PostServiceDep):
    page = await post_service.list_posts(skip=0, limit=settings.posts_per_page)

    return templates.TemplateResponse(
        request,
        "home.html.j2",
        {
            "posts": page.posts,
            "title": "Home",
            "limit": page.limit,
            "has_more": page.has_more,
        },
    )


@router.get("/posts/{post_id}")
async def post_page(request: Request, post_id: int, post_service: PostServiceDep):
    # Se il post non esiste, PostNotFoundError viene trasformata da main.py
    # nella pagina di errore 404.
    post = await post_service.get_post(post_id)

    return templates.TemplateResponse(
        request,
        "post.html.j2",
        {"title": post.title[:50], "post": post},
    )


@router.get("/users/{user_id}/posts")
async def user_posts_page(
    request: Request,
    user_id: int,
    user_service: UserServiceDep,
    post_service: PostServiceDep,
):
    user = await user_service.get_user(user_id)
    page = await post_service.list_posts(
        skip=0, limit=settings.posts_per_page, author_id=user_id
    )

    return templates.TemplateResponse(
        request,
        "user_posts.html.j2",
        {
            "posts": page.posts,
            "user": user,
            "title": f"{user.username}'s Posts",
            "limit": page.limit,
            "has_more": page.has_more,
        },
    )
