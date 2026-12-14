# Lab 1–2 API

Невеликий REST API на FastAPI і PostgreSQL. Локально він запускається в Docker Compose, у хмарі — в Azure: Container Apps за Application Gateway, база без публічної адреси, деплой з GitHub Actions.

Лабораторна 2 додає горизонтальне масштабування (1–3 репліки), Redis cache-aside для списку нотаток, панель з п’ятьма графіками, сповіщення про вихід на максимум реплік і сценарій k6.

Лабораторна 3 (IoT-телеметрія на serverless: Azure Functions, Service Bus, PostgreSQL, Cosmos DB, Blob Storage) — у каталозі [`lab3/`](lab3/README.md), з окремим станом Terraform.

Публічна адреса: http://4.233.88.84

Після `terraform apply` актуальна адреса лежить в output `public_ip`.

## Ендпоінти

| Метод | Шлях | Що робить |
|---|---|---|
| GET | `/health` | Перевірка, що процес живий |
| GET | `/db-check` | `SELECT 1` до PostgreSQL |
| POST | `/api/token` | Перевіряє логін і повертає JWT. Тіло: `{"username":"...","password":"..."}` |
| POST | `/api/notes` | Записує нотатку в базу. Потребує JWT |
| GET | `/api/notes` | Повертає збережені нотатки (cache-aside, TTL 45 с). Потребує JWT |
| GET | `/api/notes/{id}` | Одна нотатка за ідентифікатором. Потребує JWT |
| GET | `/api/authors/{username}` | Кількість нотаток автора. Потребує JWT |
| GET | `/api/cache-stats` | Влучання / промахи кешу |
| GET | `/api/protected` | Перевіряє підпис і термін дії JWT. Без токена відповідає 401 |
| GET | `/docs` | Swagger UI |

Локально користувач `lab1`, пароль `lab1`. У Azure пароль і секрет підпису JWT задані в `terraform.tfvars` і передаються в контейнер як секрети.

## Локальний запуск

```bash
docker compose -f docker_compose.yaml up --build
```

API слухає `http://localhost:8000`, Postgres — порт 5432, Redis — 6379. Дані бази лежать у volume `postgres_data` і залишаються після `docker compose down`.

Навантажувальний тест: див. `loadtest/README.md`. Описи політики, панелі, алертів і кешу — у `docs/`.

## Структура

```text
app/                 FastAPI, Dockerfile
compose.yaml         локальні API і PostgreSQL
terraform/           мережа, база, Container Apps, шлюз, моніторинг, OIDC
.github/workflows/   збірка образу і оновлення Container App на пуш у main
```

Інфраструктура в групі ресурсів `lab1-rg`, регіон Sweden Central. З інтернету відкритий лише Application Gateway. PostgreSQL приймає порт 5432 тільки з підмережі застосунку і зі своєї власної підмережі.
