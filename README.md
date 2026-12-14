# Технології розроблення серверних компонентів. Лабораторна робота №5

**Тема:** Мікросервісна архітектура, міжсервісна взаємодія через gRPC (Protobuf) та впровадження JSON-RPC 2.0 API.

## Мета та завдання роботи
**Мета:** декомпозувати монолітний застосунок на два незалежні мікросервіси з ізольованими БД, реалізувати захищену міжсервісну автентифікацію через gRPC з використанням перехоплювачів (`Interceptors`) та додати підтримку протоколу JSON-RPC 2.0. \ 
**Завдання:**
- Розділити застосунок на `user_service` (`:5001`) та `expense_service` (`:5002`) з окремими базами PostgreSQL (`user_db`, `expense_db`).
- Описати gRPC-контракт `AuthService` (`proto/auth.proto`) та реалізувати передачу і перевірку JWT через `AuthClientInterceptor` і `RBACServerInterceptor`.
- Впровадити ендпоінт `POST /rpc` за стандартом JSON-RPC 2.0 (Single, Batch, Notifications, стандартні коди помилок).
- Адаптувати Docker Compose, колекцію тестів Bruno та пайплайн GitHub Actions CI під мультисервісну структуру.

## Зміст 
- [Архітектура та міжсервісна взаємодія](#архітектура-та-міжсервісна-взаємодія)
- [Протоколи взаємодії та API](#протоколи-взаємодії-та-api)
- [Технології та структура репозиторію](#технології-та-структура-репозиторію)
- [Запуск та перевірка](#запуск-та-перевірка)

## Архітектура та міжсервісна взаємодія

Система побудована за патерном **Database-per-Service** зі спільним `JWT_SECRET_KEY` для верифікації токенів:

| Сервіс | Порти | База даних | Зона відповідальності та міжсервісна роль |
|--------|-------|------------|-------------------------------------------|
| **`user_service`** | HTTP `:5001`<br>gRPC `:50051` | `user_db` | Реєстрація (Argon2id), видача JWT, управління ролями (`user`, `auditor`, `admin`). Працює як **gRPC-сервер** (`AuthService.ValidateUser`) із перехоплювачем **`RBACServerInterceptor`** для валідації метаданих. |
| **`expense_service`** | HTTP `:5002` | `expense_db` | Управління категоріями та витратами (REST + JSON-RPC 2.0). Замість SQL `ForeignKey` використовує **gRPC-клієнт** із перехоплювачем **`AuthClientInterceptor`** для перевірки `user_id` через `user_service`. |

## Протоколи взаємодії та API

### gRPC (`AuthService` у `proto/auth.proto`)
- **RPC-метод:** `ValidateUser(ValidateUserRequest) returns (ValidateUserResponse)` — перевіряє існування користувача за `user_id` та його активний статус.
- **Безпека каналу:** `AuthClientInterceptor` додає `authorization: Bearer <token>` у `gRPC Metadata`, а `RBACServerInterceptor` перевіряє підпис JWT та роль викликаючого сервісу/користувача.

### REST API (основні групи маршрутів)
- **`user_service` (`:5001`):** `POST /register`, `POST /login`, `GET /users` (`auditor`, `admin`), `GET /user/<id>`, `PATCH /user/<id>/role` (`admin`), `DELETE /user/<id>` (`admin`), `/healthz/*`.
- **`expense_service` (`:5002`):** CRUD для `/category`, `/category/global` (`admin`), `/record` (з фільтрацією `?user_id=&category_id=` та RBAC-обмеженнями), `/healthz/*`.

### JSON-RPC 2.0 (`POST http://localhost:5002/rpc`)
Єдиний ендпоінт підтримує одиночні запити, **Batch-масиви**, нотифікації (запити без `id`) та коректну обробку помилок (`-32700` Parse error, `-32600` Invalid Request, `-32601` Method not found, `-32602` Invalid params).

| Метод RPC | Обов'язкові / опціональні параметри | Доступ та опис |
|-----------|-------------------------------------|----------------|
| `get_categories` | `user_id` *(опц.)* | Авторизований користувач — список доступних категорій |
| `create_category` | `name`, `is_global` *(опц.)* | `user` (персональна) / `admin` (глобальна та персональна) |
| `get_records` | `user_id`, `category_id` *(опц.)* | Фільтрація витрат з урахуванням ролі (`user` бачить лише свої) |
| `create_record` | `category_id`, `amount`, `user_id` *(опц.)* | `user`, `admin` — створення витрати із gRPC-валідацією `user_id` |
| `delete_record` | `record_id` | `user` (лише свою), `admin` (будь-яку) |

## Технології та структура репозиторію
- **Стек:** Python 3.12, Flask 3.1, gRPC (`grpcio`, `protobuf`), JSON-RPC 2.0, `Flask-JWT-Extended`, `argon2-cffi`, SQLAlchemy 2.0, Flask-Migrate, PostgreSQL 16, Docker Compose, Ruff, GitHub Actions.

### Структура репозиторію
- `.github/workflows/ci.yml` - Ruff лінтинг, міграції обох БД, docker compose build
- `bruno_collection/` - REST-запити (:5001/:5002) та колекція RPC (Single, Batch, Error)
- `proto/auth.proto` - Protobuf-контракт AuthService
- `user_service/` - HTTP (:5001) + gRPC (:50051) сервіс користувачів та RBACServerInterceptor
- `expense_service/` - HTTP (:5002) сервіс витрат, AuthClientInterceptor та POST /rpc 

## Запуск та перевірка

### Клонування та запуск контейнерів
```bash
git clone https://github.com/MilanaPopovych/ServerSideDevelopment_labs.git
cd ServerSideDevelopment_labs
git checkout lab5
cp .env.example .env
docker compose up --build -d
```

### Застосування міграцій для ізольованих БД
```bash
docker compose exec user_service flask db upgrade
docker compose exec expense_service flask db upgrade
```

### Тестування у Bruno
Відкрийте `bruno_collection` у середовищі Local, виконайте `Login` для автоматичного збереження JWT, після чого перевірте створення витрат (Records) та пакетні запити (`RPC -> Batch Request`).