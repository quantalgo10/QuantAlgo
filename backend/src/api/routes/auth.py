"""Authentication endpoints for login/sign-up flows."""
import os

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from src.data.user_repository import UserRepository, get_repository
from src.utils.notifier import NotificationManager

router = APIRouter(prefix="/api/auth", tags=["Auth"])


def get_user_repo() -> UserRepository:
    return get_repository()


class SignupRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    remember: bool | None = None
    # Session this browser held before re-login; ended so sessions don't pile up
    previous_session_id: str | None = None


class SessionHeartbeatRequest(BaseModel):
    session_id: str = Field(min_length=10, max_length=128)


class ForgotPasswordRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10)
    new_password: str = Field(min_length=8, max_length=128)


@router.post("/signup")
async def signup(
    payload: SignupRequest,
    request: Request,
    repo: UserRepository = Depends(get_user_repo),
):
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    try:
        record = repo.create_user(
            full_name=payload.full_name,
            username=payload.username,
            password=payload.password,
            metadata={"source": "web"},
        )
        repo.record_auth_event(
            username=payload.username,
            event_type="signup",
            success=True,
            ip_address=client_ip,
            user_agent=user_agent,
        )
        return {
            "success": True,
            "user": {
                "id": record.id,
                "full_name": record.full_name,
                "username": record.username,
                "created_at": record.created_at.isoformat(),
            },
        }
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:  # pragma: no cover - safety net
        repo.record_auth_event(
            username=payload.username,
            event_type="signup",
            success=False,
            ip_address=client_ip,
            user_agent=user_agent,
            note=str(exc),
        )
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Unable to create account") from exc


@router.post("/login")
async def login(
    payload: LoginRequest,
    request: Request,
    repo: UserRepository = Depends(get_user_repo),
):
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    user_row = repo.get_user_by_username(payload.username)
    success = False

    if user_row and repo.verify_password(payload.password, user_row["password_hash"]):
        success = True

    repo.record_auth_event(
        username=payload.username,
        event_type="login",
        success=success,
        ip_address=client_ip,
        user_agent=user_agent,
        note=None if success else "invalid credentials",
    )

    if not success:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password.")

    # One account = one active session. End every prior session before creating the new one.
    # (previous_session_id alone was not enough when tabs/browsers lost that pointer.)
    repo.delete_user_sessions(user_row["username"])

    # Create session for tracking in admin dashboard
    session_id = repo.create_session(
        username=user_row["username"],
        user_id=user_row["id"],
        ip_address=client_ip,
        user_agent=user_agent,
        expires_hours=168 if payload.remember else 24,  # 7 days if remember, else 24h
        remember=bool(payload.remember),
    )

    return {
        "success": True,
        "user": {
            "id": user_row["id"],
            "full_name": user_row["full_name"],
            "username": user_row["username"],
            "created_at": user_row["created_at"].isoformat() if user_row.get("created_at") else None,
        },
        "session_id": session_id,
        "remember": payload.remember,
    }


@router.post("/forgot-password")
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    repo: UserRepository = Depends(get_user_repo),
):
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    token_value = None

    try:
        user_exists = repo.get_user_by_username(payload.username)
        if user_exists:
            token_value = repo.create_reset_token(payload.username)
            
            # Send email with reset link
            if token_value:
                notifier = NotificationManager()
                frontend_url = os.getenv(
                    "FRONTEND_APP_URL",
                    os.getenv("QUANTALGO_APP_URL", "https://quantalgo.rudrapriyam.in"),
                )
                admin_email = os.getenv("GMAIL_USER", "quantalgo1010@gmail.com")
                reset_link = f"{frontend_url}/forgot-password?token={token_value}"
                
                email_body = f"""
                <html>
                <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
                    <div style="max-width: 600px; margin: 0 auto; padding: 20px; background-color: #f9f9f9;">
                        <h2 style="color: #7c3aed;">Password Reset Request</h2>
                        <p>Hello <strong>{payload.username}</strong>,</p>
                        <p>You requested to reset your password for QuantAlgo. Click the button below to reset your password:</p>
                        <div style="text-align: center; margin: 30px 0;">
                            <a href="{reset_link}" style="background-color: #7c3aed; color: white; padding: 12px 30px; text-decoration: none; border-radius: 5px; display: inline-block;">Reset Password</a>
                        </div>
                        <p style="color: #666; font-size: 14px;">Or copy this link into your browser:</p>
                        <p style="background-color: #e0e0e0; padding: 10px; word-break: break-all; font-size: 12px;">{reset_link}</p>
                        <p style="color: #666; font-size: 12px; margin-top: 30px;">This link will expire in 1 hour. If you didn't request this, please ignore this email.</p>
                        <hr style="border: none; border-top: 1px solid #ddd; margin: 20px 0;">
                        <p style="color: #999; font-size: 11px; text-align: center;">QuantAlgo Trading Platform</p>
                    </div>
                </body>
                </html>
                """
                
                # Send to admin email (since users don't have email addresses stored)
                notifier.send_email(
                    subject=f"Password Reset - {payload.username}",
                    body=email_body,
                    to_email=admin_email
                )

        repo.record_auth_event(
            username=payload.username,
            event_type="forgot_password",
            success=True,
            ip_address=client_ip,
            user_agent=user_agent,
            note=None if user_exists else "username_not_found",
        )

        message = "If that username exists, we'll email reset instructions."
        response = {"success": True, "message": message}
        if token_value and os.getenv("APP_ENV", "dev").lower() != "production":
            response["debug_token"] = token_value
        return response
    except Exception as exc:  # pragma: no cover - defensive
        repo.record_auth_event(
            username=payload.username,
            event_type="forgot_password",
            success=False,
            ip_address=client_ip,
            user_agent=user_agent,
            note=str(exc),
        )
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Unable to start reset flow") from exc


@router.post("/reset-password")
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    repo: UserRepository = Depends(get_user_repo),
):
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    username = repo.consume_reset_token(payload.token)
    if not username:
        repo.record_auth_event(
            username="unknown",
            event_type="reset_password",
            success=False,
            ip_address=client_ip,
            user_agent=user_agent,
            note="invalid token",
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset token.")

    repo.update_password(username, payload.new_password)
    repo.record_auth_event(
        username=username,
        event_type="reset_password",
        success=True,
        ip_address=client_ip,
        user_agent=user_agent,
    )

    return {
        "success": True,
        "message": "Password updated successfully. You can now sign in.",
    }


@router.post("/session/heartbeat")
async def session_heartbeat(
    payload: SessionHeartbeatRequest,
    repo: UserRepository = Depends(get_user_repo),
):
    """Keep a browser session alive. 401 means it was ended (logout, admin force-logout, expiry, idle)."""
    repo.cleanup_expired_sessions()
    if not repo.touch_session(payload.session_id):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session ended.")
    return {"success": True}


class LogoutRequest(BaseModel):
    session_id: str = Field(min_length=10, max_length=128)
    # Accepted for older clients; ignored. The session itself identifies the user.
    username: str | None = None


@router.post("/logout")
async def logout(
    payload: LogoutRequest,
    request: Request,
    repo: UserRepository = Depends(get_user_repo),
):
    """
    End the caller's own session.

    Requires the session_id issued at login (a secret only that browser holds), so one
    user cannot sign another out. Ending all of a user's sessions is admin-only
    (DELETE /api/admin/users/{username}/sessions).
    """
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    ended_username = repo.end_session(payload.session_id)
    sessions_terminated = 1 if ended_username else 0
    username = ended_username or "unknown"

    # Kill trading WebSocket too — auth logout must not leave NIFTY/CRUDE ticks alive
    trading_teardown = {}
    try:
        import mcx
        if hasattr(mcx, 'shutdown_trading_on_auth_logout'):
            trading_teardown = mcx.shutdown_trading_on_auth_logout(reason='auth_logout')
        elif hasattr(mcx, 'stop_websocket_session'):
            trading_teardown = {'ws_stopped': mcx.stop_websocket_session()}
    except Exception as teardown_err:
        trading_teardown = {'error': str(teardown_err)}
    
    repo.record_auth_event(
        username=username,
        event_type="logout",
        success=True,
        ip_address=client_ip,
        user_agent=user_agent,
        note=f"terminated {sessions_terminated} session(s); trading={trading_teardown}",
    )
    
    return {
        "success": True,
        "message": f"Logged out successfully. {sessions_terminated} session(s) terminated.",
        "sessions_terminated": sessions_terminated,
        "trading_teardown": trading_teardown,
    }

