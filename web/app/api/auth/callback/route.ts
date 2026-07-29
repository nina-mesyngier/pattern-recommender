import { NextRequest, NextResponse } from "next/server";

const FASTAPI_URL = process.env.FASTAPI_URL ?? "http://localhost:8000";
const FRONTEND_URL = process.env.FRONTEND_URL ?? "http://localhost:3000";

// This route handler receives the OAuth callback from Ravelry.
// It calls FastAPI server-side to exchange the code for a session ID,
// then sets the session cookie on the browser and redirects to /recommendations.
export async function GET(request: NextRequest) {
  const { searchParams } = request.nextUrl;
  const code = searchParams.get("code");
  const state = searchParams.get("state");

  if (!code || !state) {
    return NextResponse.redirect(`${FRONTEND_URL}/?error=missing_params`);
  }

  let sessionId: string;
  try {
    const res = await fetch(`${FASTAPI_URL}/api/auth/exchange`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, state }),
    });

    if (!res.ok) {
      console.error("FastAPI exchange failed:", await res.text());
      return NextResponse.redirect(`${FRONTEND_URL}/?error=auth_failed`);
    }

    const data = await res.json();
    sessionId = data.session_id;
  } catch (err) {
    console.error("Could not reach FastAPI:", err);
    return NextResponse.redirect(`${FRONTEND_URL}/?error=server_unreachable`);
  }

  const response = NextResponse.redirect(`${FRONTEND_URL}/recommendations`);
  response.cookies.set("session_id", sessionId, {
    httpOnly: true,
    sameSite: "lax",
    maxAge: 60 * 60 * 24 * 7, // 1 week
    path: "/",
  });
  return response;
}
