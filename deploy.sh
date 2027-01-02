#!/bin/bash

# Reknir Production Deployment Script
# This script automates the deployment of Reknir with nginx and Cloudflare Tunnel

set -e  # Exit on error

echo "=================================="
echo "Reknir Production Deployment"
echo "=================================="
echo ""

# Check if running as root
if [ "$EUID" -eq 0 ]; then
   echo "Please do not run this script as root"
   exit 1
fi

# Check if docker is installed
if ! command -v docker &> /dev/null; then
    echo "Docker is not installed. Please install Docker first."
    echo "Run: curl -fsSL https://get.docker.com | sh"
    exit 1
fi

# Check if .env exists
if [ ! -f .env ]; then
    echo "Creating .env from example..."
    cp .env.prod.example .env

    # Generate secret key
    if command -v openssl &> /dev/null; then
        SECRET_KEY=$(openssl rand -hex 32)
        sed -i "s/CHANGE_THIS_TO_A_LONG_RANDOM_SECRET_KEY/$SECRET_KEY/" .env
        echo "✓ Generated SECRET_KEY"
    fi

    # Generate postgres password
    POSTGRES_PASSWORD=$(openssl rand -base64 32 | tr -d "=+/" | cut -c1-25)
    sed -i "s/CHANGE_THIS_TO_A_STRONG_PASSWORD/$POSTGRES_PASSWORD/" .env
    echo "✓ Generated POSTGRES_PASSWORD"

    echo ""
    echo "⚠️  IMPORTANT: Edit .env and update:"
    echo "   - APP_URL with your domain"
    echo "   - Topology (COMPOSE_FILE / COMPOSE_PROFILES) - own reverse proxy,"
    echo "     bundled gateway, or gateway + Cloudflare tunnel"
    echo ""
    read -p "Press Enter to edit .env now, or Ctrl+C to cancel..."
    ${EDITOR:-nano} .env
fi

# Create required directories
mkdir -p uploads backups
echo "✓ Created required directories"

# Pull latest code (optional)
read -p "Pull latest code from git? (y/N): " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    git pull
    echo "✓ Pulled latest code"
fi

# Build first, so that what is running keeps running if the build fails
# Compose file and profiles are selected by COMPOSE_FILE/COMPOSE_PROFILES in .env
echo ""
echo "Building..."
docker compose build --no-cache

echo ""
echo "Starting services..."
docker compose down
# The backend does not run as root, and the directories may belong to another user
docker compose run --rm --no-deps --user root backend chown -R reknir:reknir /app/uploads /backups
docker compose up -d

# Ask through the port on this server (NGINX_PORT), the way a browser or a reverse proxy does
ADDRESS="http://$(docker compose port nginx 80 | head -n 1 | sed 's/^0\.0\.0\.0:/localhost:/')"

# The backend answers when the database migrations are done. nginx answers /health by itself, so it says nothing here.
echo ""
echo "Waiting for Reknir to answer at $ADDRESS (up to 3 minutes)..."
BACKEND=""
FRONTEND=""
for _ in $(seq 90); do
    curl -sf -o /dev/null "$ADDRESS/docs" && BACKEND=ok
    curl -sf -o /dev/null "$ADDRESS/" && FRONTEND=ok
    [ -n "$BACKEND" ] && [ -n "$FRONTEND" ] && break
    sleep 2
done

echo ""
docker compose ps

echo ""
echo "=================================="
echo "Deployment Status"
echo "=================================="
echo ""
if [ -z "$BACKEND" ] || [ -z "$FRONTEND" ]; then
    [ -n "$BACKEND" ] || echo "✗ The backend does not answer. See why: docker compose logs backend"
    [ -n "$FRONTEND" ] || echo "✗ The frontend does not answer. See why: docker compose logs frontend nginx"
    echo ""
    echo "Reknir is NOT running as it should."
    exit 1
fi
echo "✓ Reknir is running and answers at $ADDRESS"
echo ""
echo "If this is a new installation:"
echo "1. Set up your reverse proxy or Cloudflare Tunnel (see docs/DEPLOYMENT.md)"
echo "2. Open the address you chose as APP_URL in .env"
echo ""
echo "Useful commands:"
echo "  - View logs:    docker compose logs -f"
echo "  - Stop:         docker compose down"
echo "  - Restart:      docker compose restart"
echo "  - Status:       docker compose ps"
echo ""
echo "Full deployment guide: docs/DEPLOYMENT.md"
echo "=================================="
