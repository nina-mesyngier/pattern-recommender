import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from api.routes import auth, recommendations

app = FastAPI(title="Pattern Recommender")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[os.getenv("FRONTEND_URL", "http://localhost:3000")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(recommendations.router, prefix="/api", tags=["recommendations"])
