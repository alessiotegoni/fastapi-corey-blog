# Endpoint API di autenticazione. La logica (verifica credenziali, token di
# reset) è in services/auth_service.py; qui restano le parti legate a HTTP:
# il form OAuth2 del login e l'invio dell'email in background.

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import SecretStr

from app.schemas.auth import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    Token,
)
from app.services.auth_service import AuthServiceDep
from app.utils.auth import CurrentUser
from app.utils.email import send_password_reset_email

router = APIRouter()


@router.post("/token", response_model=Token)
async def login_for_access_token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    auth_service: AuthServiceDep,
):
    # OAuth2PasswordRequestForm chiama il campo "username", ma qui contiene
    # l'email.
    access_token = await auth_service.login(
        email=form_data.username, password=SecretStr(form_data.password)
    )
    return Token(access_token=access_token, token_type="bearer")


@router.patch("/change-password", status_code=status.HTTP_200_OK)
async def change_password(
    password_data: ChangePasswordRequest,
    current_user: CurrentUser,
    auth_service: AuthServiceDep,
):
    await auth_service.change_password(
        current_user,
        current_password=password_data.current_password,
        new_password=password_data.new_password,
    )
    return {"message": "Password changed successfully"}


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(
    request_data: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    auth_service: AuthServiceDep,
):
    issued_token = await auth_service.issue_reset_token(request_data.email)

    if issued_token:
        # L'equivalente di after() di Next.js: l'email parte dopo che la
        # risposta è già stata inviata, quindi il client non aspetta l'SMTP.
        background_tasks.add_task(
            send_password_reset_email,
            to_email=issued_token.email,
            username=issued_token.username,
            token=issued_token.token,
        )

    # Stessa risposta che l'email esista o no.
    return {
        "message": "If an account exists with this email, you will receive password reset instructions."
    }


@router.post("/reset-password", status_code=status.HTTP_200_OK)
async def reset_password(
    request_data: ResetPasswordRequest,
    auth_service: AuthServiceDep,
):
    await auth_service.reset_password(
        token=request_data.token, new_password=request_data.new_password
    )
    return {
        "message": "Password reset successfully. You can now log in with your new password."
    }
