# Multi-User Authentication Setup

## Implementation Complete

Full multi-user JWT authentication is implemented and operational. This document describes the authentication system and how to use it.

---

## 📦 Files Created

### Models
- **`backend/app/models/user.py`** - User and CompanyUser models
  - `User`: email, hashed_password, full_name, is_admin, is_active
  - `CompanyUser`: many-to-many association between users and companies

### Schemas
- **`backend/app/schemas/user.py`** - Pydantic schemas for validation
  - `UserCreate`, `UserUpdate`, `UserResponse`
  - `Token`, `TokenData`, `LoginRequest`
  - `CompanyUserCreate`, `CompanyUserResponse`

### Services
- **`backend/app/services/auth_service.py`** - Authentication logic
  - Password hashing (bcrypt)
  - JWT token creation/validation
  - User authentication
  - User creation

### Dependencies
- **`backend/app/dependencies.py`** - Auth dependency functions
  - `get_current_user()` - Extract user from JWT
  - `get_current_active_user()` - Verify user is active
  - `require_admin()` - Require admin privileges
  - `verify_company_access()` - Check user has access to company
  - `get_user_company_ids()` - Get list of accessible companies

### Routers
- **`backend/app/routers/auth.py`** - Authentication API endpoints
  - `POST /api/auth/login` - Login with email/password
  - `POST /api/auth/register` - Register first admin user
  - `GET /api/auth/me` - Get current user info
  - `GET /api/auth/me/companies` - Get user's companies
  - `PUT /api/auth/me` - Update current user
  - `GET /api/auth/users` - Admin: List all users
  - `POST /api/auth/users` - Admin: Create user
  - `POST /api/auth/users/{user_id}/companies/{company_id}` - Admin: Grant access
  - `DELETE /api/auth/users/{user_id}/companies/{company_id}` - Admin: Revoke access
  - `GET /api/auth/users/{user_id}/companies` - Admin: Get user's companies

### Database Migration
- **`backend/alembic/versions/20241113_0700-008_add_user_authentication.py`**
  - Creates `users` table
  - Creates `company_users` table
  - Indexes on email, user_id, company_id
  - Unique constraint on (company_id, user_id)

### Configuration
- **`backend/app/config.py`** - Updated with auth settings
  - `secret_key` - JWT secret (change in production!)
  - `algorithm` - HS256
  - `access_token_expire_minutes` - 7 days

- **`backend/requirements.txt`** - Added dependencies
  - `passlib[bcrypt]==1.7.4` - Password hashing

- **`backend/app/main.py`** - Registered auth router

---

## 🚀 Next Steps (Run These Commands)

### 1. Start Docker Containers
```bash
cd /home/user/reknir
docker compose up -d
```

### 2. Install New Dependencies
```bash
docker compose exec backend pip install -r requirements.txt
```

### 3. Run Database Migration
```bash
docker compose exec backend alembic upgrade head
```

### 4. Create First Admin User

**Option A: Via API (Recommended)**
```bash
curl -X POST http://localhost:8000/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "email": "admin@reknir.se",
    "password": "SecurePassword123!",
    "full_name": "System Administrator"
  }'
```

**Option B: Via Python Script**
```bash
docker compose exec backend python -c "
from app.database import SessionLocal
from app.services.auth_service import create_user

db = SessionLocal()
user = create_user(
    db=db,
    email='admin@reknir.se',
    password='SecurePassword123!',
    full_name='System Administrator',
    is_admin=True
)
print(f'Admin user created: {user.email}')
db.close()
"
```

### 5. Test Authentication

**Login:**
```bash
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=admin@reknir.se&password=SecurePassword123!"
```

You should receive a response like:
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer"
}
```

**Get User Info:**
```bash
# Use the token from login response
TOKEN="your-token-here"

curl -X GET http://localhost:8000/api/auth/me \
  -H "Authorization: Bearer $TOKEN"
```

**Get User's Companies:**
```bash
curl -X GET http://localhost:8000/api/auth/me/companies \
  -H "Authorization: Bearer $TOKEN"
```

---

## 🧪 Testing the Admin Endpoints

### Create a Regular User
```bash
curl -X POST http://localhost:8000/api/auth/users \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "email": "user@reknir.se",
    "password": "UserPassword123!",
    "full_name": "John Accountant"
  }'
```

### Grant User Access to Company
```bash
# Assuming company_id=1, user_id=2
curl -X POST http://localhost:8000/api/auth/users/2/companies/1 \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"role": "accountant"}'
```

### List All Users
```bash
curl -X GET http://localhost:8000/api/auth/users \
  -H "Authorization: Bearer $TOKEN"
```

---

## 🔐 Security Configuration

### Change Secret Key in Production

1. Generate a secure key:
```bash
openssl rand -hex 32
```

2. Update `.env` file:
```bash
SECRET_KEY=your-generated-key-here
```

Or set environment variable in docker-compose.dev.yml:
```yaml
services:
  backend:
    environment:
      - SECRET_KEY=your-generated-key-here
```

---

## 📊 Database Schema

### Users Table
```sql
CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    email VARCHAR(255) UNIQUE NOT NULL,
    hashed_password VARCHAR(255) NOT NULL,
    full_name VARCHAR(200) NOT NULL,
    is_admin BOOLEAN DEFAULT FALSE,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);
```

### Company Users Table (Association)
```sql
CREATE TABLE company_users (
    id SERIAL PRIMARY KEY,
    company_id INTEGER REFERENCES companies(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(50) DEFAULT 'accountant',
    created_at TIMESTAMP DEFAULT NOW(),
    created_by INTEGER REFERENCES users(id),
    UNIQUE(company_id, user_id)
);
```

---

## 🔑 Authentication Flow

### 1. User Registration (First User Only)
- First user automatically becomes admin
- Subsequent users must be created by admin

### 2. User Login
- POST credentials to `/api/auth/login`
- Receive JWT token
- Token valid for 7 days

### 3. API Requests
- Include token in Authorization header: `Bearer <token>`
- Token contains: user_id, email, is_admin

### 4. Authorization
- **Admins**: Access all companies
- **Regular Users**: Access only assigned companies

---

## 🔁 Profile Changes and Password Recovery (no e-mail)

Reknir does not send e-mail, so account recovery works through links and the CLI
instead of "forgot password" mails.

### Change your own name, e-mail or password

**Mitt konto** (click your name at the bottom of the menu). Changing the e-mail address or the password requires
the current password (`PUT /api/auth/me` with `current_password`). Admin and active
status cannot be changed there.

### Reset a password for someone who is locked out

1. **Admin in the UI:** *Användare → Återställningslänk* next to the user. Reknir shows a
   one-time link (`/reset-password/<token>`); copy it and hand it to the user over a
   channel you trust. The link is valid for 24 hours and stops working as soon as the
   password is changed. The user opens it, sets a new password and signs in.
2. **Nobody can sign in (e.g. the only admin forgot their password):** on the server,

   ```bash
   docker compose exec backend python -m app.cli list-users
   docker compose exec backend python -m app.cli reset-link admin@example.com
   # or, to get a random password printed once instead of a link:
   docker compose exec backend python -m app.cli reset-password admin@example.com
   ```

   `reset-link` prints a full URL when `APP_URL` is set in `.env`, otherwise the path.

Reset tokens are signed JWTs bound to the user's current password hash, so no table or
migration is needed, they cannot be used as API access tokens, and they are spent on
first use. Admins can also deactivate/reactivate users and grant or remove the admin
role via `PATCH /api/auth/users/{id}`; an admin can never deactivate themselves or
remove their own admin role.

## Service Accounts (API keys)

A service account ("bot-konto") lets a program, such as the MCP server, use Reknir without a password.
An administrator creates it under **Användare** and picks its companies and its access level:

| Level | `access_level` | May do |
|---|---|---|
| Läsa | `read` | Read its companies, change nothing |
| Läsa och föreslå | `propose` | Also leave proposals, which a person approves in Reknir |
| Full behörighet | `full` | What a user can do in its companies, without anyone approving it. For your own scripts, not for an AI |

- The key is shown once. Send it as `Authorization: Bearer rknr_...` with every request.
- The level is checked in `get_current_user` and so applies to every endpoint. A key below `full` can only read.
- No key, whatever its level, can delete a company or use invitations, since their links create users.
- Changing the level, rotating the key and deactivating the account take effect at once.
- The account works only as long as the person who made it is an active administrator. When someone leaves, their
  service accounts stop with them, and another administrator makes new ones.
- An AI program that signs in (below) gets a service account too, with the same rules but no key.
- Keys are stored as SHA-256. Keys made before version 039 of the database are stored with bcrypt and have to be
  exchanged once at `POST /api/auth/token/api-key`; after that they work directly too. Those accounts keep `full`.

## AI programs that sign in (OAuth)

ChatGPT, Gemini and others can connect without a key. It is OAuth 2.1 as the MCP standard describes it, with Reknir
as both the authorization server and the resource (`services/oauth_service.py`, `routers/oauth.py`).

It is off until an administrator turns on **Låt AI-program logga in** under **Användare**
(`ai_settings.programs_may_sign_in`, `GET`/`PUT /api/oauth/settings`). While it is off the endpoints answer 404, and
programs that have signed in stop until it is turned on again. Keys are not affected.

1. The MCP server answers 401 and points to `/.well-known/oauth-protected-resource/mcp`, which points to
   `/.well-known/oauth-authorization-server`.
2. The program registers itself at `POST /api/oauth/register`. Anyone can, and it gives no access.
3. It sends the browser to `/oauth/authorize`, a page in the frontend. An administrator logs in as usual, picks
   companies and **Läsa** or **Läsa och föreslå**, and allows or refuses.
4. The program exchanges the one-time code at `POST /api/oauth/token` (PKCE with S256 is required). Now a service
   account is made, or the one from last time is used if the name, the address and the person are the same.

| What | Lasts |
|---|---|
| One-time code | 5 minutes, one use. If it is used again, the connection it gave is closed |
| Access token (`rkna_...`) | 1 hour |
| Refresh token (`rknf_...`) | 90 days since it was last used |
| A registration that nobody has allowed | 30 days, at most 500 of them |

- No company is chosen in advance the first time a program connects, so that a link someone sent cannot be allowed with
  a single click.
- It works only when `APP_URL` is `https`, or `http` on `localhost`. Otherwise the endpoints answer 404 and programs
  need a key.
- A refresh token is replaced each time it is used, and the old one works for another minute in case the answer got
  lost. If it is used after that, someone has copied it and the connection is closed. It is not replaced for programs
  with a secret, which have to prove who they are, nor for Google, which
  [requires it to stay the same](https://developers.google.com/connected-apps/mcp/oauth).
- Deactivating the account under **Användare**, or the person who allowed it, stops the program at once. So does
  taking the administrator role from that person.
- Codes, secrets and tokens are stored as SHA-256.

---

## Implementation Summary

### Protected Endpoints
- All routers use `Depends(get_current_active_user)` for authentication
- Company-scoped endpoints use `Depends(verify_company_access)`
- Unauthorized access returns 401/403 errors

### Frontend Integration
- AuthContext for state management
- Login page at `/login`
- Axios interceptors handle token injection
- ProtectedRoute component guards authenticated routes
- CompanySelector for multi-company access

### Admin Features
- User management at `/users`
- Company access management
- User creation and invitation system

---

## 📝 API Documentation

Once the backend is running, visit:
- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc

All authentication endpoints will be documented there!

---

## 🐛 Troubleshooting

### Migration Fails
```bash
# Check current migration status
docker compose exec backend alembic current

# Check migration history
docker compose exec backend alembic history

# Downgrade if needed
docker compose exec backend alembic downgrade -1
```

### Token Invalid/Expired
- Tokens expire after 7 days
- Login again to get new token
- Check SECRET_KEY matches between requests

### Cannot Create User
- Check if email already exists
- Verify password meets requirements (min 8 chars)
- Ensure database connection is working

### Admin Can't Access Endpoint
- Verify is_admin=True in database
- Check token contains is_admin claim
- Re-login to get fresh token

---

## Verification Checklist

- [x] Docker containers running
- [x] Dependencies installed (passlib)
- [x] Migration 008 applied successfully
- [x] First admin user created
- [x] Can login and receive token
- [x] Can access /api/auth/me with token
- [x] Can access /api/auth/me/companies with token
- [x] Admin can create new users
- [x] Admin can grant company access
- [x] Backend API docs show auth endpoints

---

## 🎯 What's Working Now

✅ Complete user authentication system
✅ JWT token-based auth
✅ Password hashing (bcrypt)
✅ Admin vs regular user roles
✅ Company access control (many-to-many)
✅ First user registration (auto-admin)
✅ Admin user management endpoints
✅ User can view their companies
✅ Ready for frontend integration

---

## 📚 Code References

- **User Model**: `backend/app/models/user.py:12`
- **Auth Service**: `backend/app/services/auth_service.py`
- **Auth Router**: `backend/app/routers/auth.py`
- **Auth Dependencies**: `backend/app/dependencies.py`
- **Migration**: `backend/alembic/versions/20241113_0700-008_add_user_authentication.py`

---

**Status**: Implementation Complete
**All phases implemented**: Backend auth, protected endpoints, and frontend integration are operational.
