# Лабораторная работа №5 — JWT Auth (Вариант 15) + Unit/Integration/E2E + Staging/Production + CI/CD

Прямое развитие Лабораторной работы №4 (`models.py`, `schemas.py`, `repository.py`, `service.py`, `routes.py` сохранены 1-в-1).

## 1. Раздельные среды Staging и Production (Docker Compose)

Обе среды изолированы (отдельные БД, порты, тома и `APP_ENV`) и могут работать параллельно:

```powershell
# Поднять Staging (http://127.0.0.1:8001, БД lab5_staging на порту 5437)
docker compose -p lab5-staging -f docker-compose.staging.yml up --build -d

# Поднять Production (http://127.0.0.1:8000, БД lab5_prod на порту 5436)
docker compose -p lab5-prod -f docker-compose.prod.yml up --build -d
```

Проверка сред:
- **Staging:** http://127.0.0.1:8001/health | http://127.0.0.1:8001/metrics | http://127.0.0.1:8001/docs
- **Production:** http://127.0.0.1:8000/health | http://127.0.0.1:8000/metrics | http://127.0.0.1:8000/docs

Остановка:
```powershell
docker compose -p lab5-staging -f docker-compose.staging.yml down -v
docker compose -p lab5-prod -f docker-compose.prod.yml down -v
```

## 2. Все 3 уровня тестирования локально (Unit + Integration + E2E + Coverage)

1. Скопируй `.env.example` в `.env` и установи dev-зависимости:
```powershell
Copy-Item .env.example .env
py -m pip install -r requirements-dev.txt
```
2. **Unit-тесты** (без БД):
```powershell
pytest tests/test_unit.py -v
```
3. **Unit + Integration-тесты с отчётом покрытия (Coverage)** (требуется локальная БД `lab5`):
```powershell
pytest tests/test_unit.py tests/test_integration.py -v --cov --cov-report=term-missing
```
4. **Live E2E-тесты** против поднятых контейнеров Staging и Production:
```powershell
# Против Staging (:8001)
$env:E2E_BASE_URL="http://127.0.0.1:8001"; $env:E2E_EXPECTED_ENV="staging"; pytest tests/test_e2e.py -v

# Против Production (:8000)
$env:E2E_BASE_URL="http://127.0.0.1:8000"; $env:E2E_EXPECTED_ENV="production"; pytest tests/test_e2e.py -v
```

## 3. CI/CD на GitHub Actions (GitHub Environments + Releases + Rollback)

- **Stage 1 (`build-and-unit-tests`):** юнит-тесты + проверка компиляции.
- **Stage 2 (`staging-and-integration-tests`, environment: `staging`):** PostgreSQL 16 + Unit/Integration с отчётом покрытия `--cov` + запуск живого Staging-сервера и прогон `tests/test_e2e.py`.
- **Stage 3 (`deploy-production`, environment: `production`):** сборка Docker-образа с тегом `v-sha-<commit>`, запуск живого Production-контейнера + прогон `tests/test_e2e.py` + публикация образа в **GitHub Releases**.
- **Rollback (`rollback.yml`, environment: `production`):** скачивание стабильного тега из GitHub Releases, запуск контейнера и повторная верификация через `tests/test_e2e.py`.

Опционально в настройках репозитория (**Settings → Environments → production → Deployment protection rules**) можно включить **Required reviewers**, чтобы перед Stage 3 запрашивалось ручное подтверждение (Continuous Delivery).
