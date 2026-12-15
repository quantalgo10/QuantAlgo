# Docker Configuration

Docker setup for QuantAlgo Crude Oil Trading Bot.

## 📁 Files

- `Dockerfile` - Container image definition
- `docker-compose.yml` - Multi-container orchestration
- `docker-compose.host.yml` - Host network configuration
- `.dockerignore` - Exclude patterns

## 🚀 Usage

### From Docker Directory

```bash
# Navigate to docker folder
cd docker

# Build and start all services
docker-compose up -d

# View logs
docker-compose logs -f app

# Stop services
docker-compose down
```

### From Root Directory

```bash
# Build and start
docker-compose -f docker/docker-compose.yml up -d

# View logs
docker-compose -f docker/docker-compose.yml logs -f

# Stop
docker-compose -f docker/docker-compose.yml down
```

## 🐳 Services

### 1. app (Main Trading Bot)
- **Image**: Python 3.11 slim
- **Port**: 5000
- **Command**: `uvicorn mcx:socket_app --host 0.0.0.0 --port 5000`
- **Dependencies**: PostgreSQL, Redis, QuestDB

### 2. worker (Option Chain Worker)
- **Image**: Same as app
- **Command**: `python option_chain_worker.py`
- **Purpose**: Background option chain processing

### 3. postgres (Database)
- **Image**: PostgreSQL 15
- **Port**: 5432
- **Volume**: `postgres_data`
- **Purpose**: Instrument database, order history

### 4. redis (Cache & Queue)
- **Image**: Redis latest
- **Port**: 6379
- **Volume**: `redis_data`
- **Purpose**: Tick buffer, cache, pub/sub

### 5. questdb (Time-Series DB)
- **Image**: QuestDB latest
- **Ports**: 9000 (HTTP), 9009 (ILP), 8812 (PG Wire)
- **Volume**: `questdb_data`
- **Purpose**: OHLC data, tick history

## ⚙️ Environment Variables

Create `.env` in the root directory:

```bash
# Angel One API
API_KEY=your_api_key
CLIENT_CODE=your_client_code
PASSWORD=your_password
TOTP_SECRET=your_totp_secret

# Database
DB_NAME=quantalgo_db
DB_USER=postgres
DB_PASSWORD=postgres

# Optional
DEBUG=false
USE_ULTRA_QUESTDB=0
```

## 🔧 Development

### Rebuild After Code Changes

```bash
docker-compose build
docker-compose up -d
```

### Access Container Shell

```bash
# App container
docker exec -it QuantAlgo_crudeOil bash

# PostgreSQL
docker exec -it QuantAlgo_postgres psql -U postgres -d quantalgo_db

# Redis
docker exec -it QuantAlgo_redis redis-cli
```

### View Logs

```bash
# All services
docker-compose logs -f

# Specific service
docker-compose logs -f app

# Last 100 lines
docker-compose logs --tail=100 app
```

## 📊 Accessing Services

Once running:

- **Trading Bot**: http://localhost:5000
- **QuestDB Console**: http://localhost:9000
- **PostgreSQL**: localhost:5432
- **Redis**: localhost:6379

## 🧹 Cleanup

```bash
# Stop and remove containers
docker-compose down

# Remove volumes (⚠️ deletes data)
docker-compose down -v

# Remove images
docker-compose down --rmi all
```

## 🐛 Troubleshooting

### Port Already in Use

```powershell
# Windows - Find process using port
netstat -ano | findstr :5000

# Kill process
taskkill /PID <process_id> /F
```

```bash
# Linux/Mac - Find and kill
lsof -ti:5000 | xargs kill -9
```

### Container Won't Start

```bash
# Check logs
docker-compose logs app

# Inspect container
docker inspect QuantAlgo_crudeOil

# Check if services are healthy
docker-compose ps
```

### Database Connection Issues

```bash
# Verify PostgreSQL is running
docker-compose ps postgres

# Test connection
docker exec QuantAlgo_postgres pg_isready

# Check database exists
docker exec QuantAlgo_postgres psql -U postgres -l
```

### Volume Permissions

```bash
# Reset volumes
docker-compose down -v
docker-compose up -d
```

## 📝 Notes

- **Data Persistence**: All volumes are persistent across container restarts
- **Network**: Services communicate via Docker network (DNS resolution)
- **Hot Reload**: Not enabled by default - rebuild after code changes
- **Production**: Use `docker-compose.host.yml` for host network mode

## 🔐 Security

- Never commit `.env` file
- Change default PostgreSQL password
- Use secrets management in production
- Limit exposed ports in production

## 📚 Further Reading

- [Docker Compose Documentation](https://docs.docker.com/compose/)
- [PostgreSQL Docker Image](https://hub.docker.com/_/postgres)
- [Redis Docker Image](https://hub.docker.com/_/redis)
- [QuestDB Docker Setup](https://questdb.io/docs/get-started/docker/)
