# Respawn Hub API

The API uses FastAPI and SQLAlchemy. It supports MySQL and PostgreSQL for deployment, and SQLite for local development. It creates the tables and seeds the sample arenas and consoles when it starts.

## Free demo deployment (Vercel Hobby + Neon)

Vercel supports this FastAPI app through its Python runtime. The root `pyproject.toml` selects `backend.main:app`, `requirements.txt` includes the backend dependencies, and `vercel.json` packages the frontend files served by FastAPI.

Vercel Hobby is free for personal or non-commercial projects only. It has monthly usage limits, and deployments may be paused if those limits are exceeded; check Vercel's current terms and limits before using it.

1. Push the project to GitHub and import the repository into [Vercel](https://vercel.com/).
2. In the Vercel project settings, add `DATABASE_URL` using the Neon pooled connection string. Add `JWT_SECRET_KEY` with a random value of at least 32 characters, plus `EMAILJS_SERVICE_ID`, `EMAILJS_TEMPLATE_ID`, `EMAILJS_PUBLIC_KEY`, and `EMAILJS_PRIVATE_KEY` for OTP email delivery. To enable WhatsApp signup OTPs, also set `WHATSAPP_OTP_ENABLED=true`, `WAHA_BASE_URL` to a WAHA instance reachable by the API, `WAHA_API_KEY`, and `WAHA_SESSION`.
3. Keep all credentials in the host's environment settings, not in Git. Local secrets belong in `backend/.env`, which is ignored by `.gitignore`.
4. Deploy and open `/api/health` on the Vercel URL to verify the database connection.

Neon's free database has a 1 GB limit and scales down when idle. These limits make this setup suitable for a personal demo, not production. The root `render.yaml` remains available as an alternative deployment configuration.

## Setup on Windows

1. Install MySQL Server and create the database:

   ```sql
   CREATE DATABASE respawn_hub CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   ```

2. Copy `backend\.env.example` to `backend\.env`. Update `DATABASE_URL` with your MySQL username and password. For a quick local run without MySQL credentials, use `DATABASE_URL=sqlite:///C:/Users/YourName/RespawnHub/backend/respawn_hub.db` instead. Replace `JWT_SECRET_KEY` with a random value of at least 32 characters. The EmailJS identifiers are the existing project settings; update them if your EmailJS account uses different values.

   For OTP email delivery, set `EMAILJS_PRIVATE_KEY` in `backend\.env` (EmailJS Dashboard → Account → General, under API keys), then enable **Server-side** in API Settings. The backend sends this key as EmailJS's `accessToken`. Never commit or share the private key.

   Optional signup WhatsApp delivery uses a WAHA instance reachable by this API, with an authenticated WAHA session. Set `WHATSAPP_OTP_ENABLED=true`, `WAHA_BASE_URL`, `WAHA_API_KEY`, and `WAHA_SESSION` in `backend\.env`; keep the WAHA API key server-side. The default WAHA URL (`http://localhost:3000`) is suitable only when WAHA is reachable on the same host. WAHA outages are logged and do not block signup email delivery. Login OTP and trusted-device behavior remain email-based.

   URL-encode special characters in the MySQL password when placing it in `DATABASE_URL`.

   PowerShell can generate a development JWT secret with:

   ```powershell
   [guid]::NewGuid().ToString() + [guid]::NewGuid().ToString()
   ```

3. From the project root, install the API dependencies:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   ```

4. From the project root, start the website and API together:

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
   ```

5. Open `http://127.0.0.1:8000`. Interactive API documentation is at `http://127.0.0.1:8000/docs`; `http://127.0.0.1:8000/api/health` checks the database connection.

Do not open the HTML files directly with `file://`; the pages need the running API. The frontend stores the bearer token and a temporary verification challenge ID in browser storage. Passwords are hashed by the API, OTP values are stored as hashes, and protected routes check the token and role.

Existing demo accounts and bookings stored in browser `localStorage` are not imported into MySQL. Create accounts again after setup; the API seeds the sample arenas and consoles automatically.

## Main endpoints

- `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/verify`, `POST /api/auth/resend`
- `GET /api/arenas`, `GET /api/arenas/{arena_id}/consoles`, `GET /api/availability`
- `POST /api/bookings`, `GET /api/bookings/mine`, `DELETE /api/bookings/{booking_id}`
- `PATCH /api/profile`, `PATCH /api/profile/password`
- `GET /api/owner/dashboard`, `POST /api/owner/consoles`, `PATCH` / `DELETE /api/owner/consoles/{console_id}`

Player profiles support a display name, preferred area, and a compressed JPEG, PNG, or WebP avatar. Email remains read-only because changing it requires verification. Password updates require the current password and revoke earlier access tokens and remembered devices; existing user tables receive a token-version migration without removing account data. Avatar data is capped at 48 KB.

For both gamers and arena owners, **Remember Me** requires email verification the first time on a browser. The server then trusts that browser for 30 days using an HttpOnly cookie; subsequent remembered sign-ins there do not send another code. Leaving the option unchecked continues to require a code. Password changes revoke remembered devices.

On the player dashboard, location access is opt-in. The browser uses the player's current coordinates locally to sort arenas by distance; those coordinates are not sent to the API. Arena map pins use each venue's latest saved coordinates. Opening Google Maps directions may share the player's coordinates with Google.

The current interface allows registration as an arena owner, matching the demo UI. For a public deployment, owner accounts should be approved rather than self-selected, and HTTPS and production-grade rate limiting should be configured.

## Arena owner onboarding

After email verification, an arena owner creates one arena from the owner dashboard and chooses either browser GPS or a Google Maps location. For Maps, open Google Maps, select/search for the venue, copy its coordinate-bearing URL, paste it into the form, and apply it; a raw `latitude, longitude` pair is also accepted. Short Maps links without embedded coordinates cannot be resolved by the app, so paste a full URL or coordinate pair instead. Applying either source replaces the same single map pin; only one latitude/longitude pair is sent to the API. The API assigns the nearest supported area from the selected coordinates when no area is provided, so the owner does not need to choose one. Owners can later edit the arena name, address, and map pin from the profile card. GPS access requires HTTPS in production (localhost is permitted for development). Owner dashboard data and console/booking management are restricted to that arena. The schema startup migration adds this ownership link to existing SQLite and MySQL databases without clearing their data.

Owner endpoints include `POST /api/owner/arena`, `PATCH /api/owner/arena`, `GET /api/owner/dashboard`, and `POST /api/owner/consoles`; profile edits, console updates/deletes, and booking cancellations are limited to the owner's arena.
