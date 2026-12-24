from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.tables import User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenOut, UserOut
from app.services.auth_service import authenticate, create_access_token, register_user
from app.services.rate_limit import limit_by_ip

router = APIRouter()


@router.post("/register", response_model=UserOut, status_code=201, dependencies=[limit_by_ip("register")])
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    user = register_user(db, body.email, body.password)
    return user


@router.post("/login", response_model=TokenOut, dependencies=[limit_by_ip("login")])
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = authenticate(db, body.email, body.password)
    return TokenOut(access_token=create_access_token(user.id))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user
