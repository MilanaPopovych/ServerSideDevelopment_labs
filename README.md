# Технології розроблення серверних компонентів. Лабораторна робота №6

**Тема:** Спостережуваність.

## Мета та завдання роботи
**Мета:** Інтегрувати єдиний стек спостережуваності (Observability) за стандартом CNCF OpenTelemetry в обидва мікросервіси для наскрізного трасування запитів, збору технічних і бізнес-метрик та структурованого логування. <br>
**Завдання:**
- Інструментувати мікросервіси `user_service` та `expense_service` за допомогою OpenTelemetry Python SDK (Flask, SQLAlchemy, gRPC Client/Server) з передачею контексту W3C Trace Context (`traceparent`).
- Реалізувати кастомні метрики (`Counter` та `Histogram`) для відстеження створених витрат, їхнього розподілу за сумами та затримок gRPC-викликів `ValidateUser`.
- Налаштувати структуроване JSON-логування (`python-json-logger`) із автоматичною ін'єкцією `trace_id` та `span_id` поточного спану.
- Розгорнути інфраструктуру моніторингу (`otel-collector`, `jaeger`, `prometheus`, `grafana`) у Docker Compose з автоматичним підключенням джерел даних та дашборду через Grafana Provisioning.

## Зміст 
- [Архітектура та стек спостережуваності](#архітектура-та-стек-спостережуваності)
- [Телеметрія, трейси та логи](#телеметрія-трейси-та-логи)
- [Технології та структура репозиторію](#технології-та-структура-репозиторію)
- [Запуск та перевірка](#запуск-та-перевірка)
- [Результати верифікації](#результати-верифікації)

## Архітектура та стек спостережуваності

Система побудована за патерном **Database-per-Service** (`user_service` + `user_db` та `expense_service` + `expense_db`) і доповнена чотирма інфраструктурними контейнерами телеметрії:

| Сервіс / Компонент | Порти | Зона відповідальності |
|--------------------|-------|-----------------------|
| **`user_service`** | HTTP `:5001`<br>gRPC `:50051` | Авторизація, управління ролями, **gRPC-сервер** `AuthService.ValidateUser`. Експортує трейси, метрики та JSON-логи в OpenTelemetry Collector. |
| **`expense_service`** | HTTP `:5002` | Управління категоріями та витратами (REST + JSON-RPC 2.0), **gRPC-клієнт**. Передає `traceparent` у метаданих gRPC та фіксує бізнес-метрики витрат. |
| **`otel-collector`** | OTLP gRPC `:4317`<br>OTLP HTTP `:4318`<br>Metrics `:8889` | Центральний вузол прийому телеметрії по OTLP: маршрутизує трейси у Jaeger, а метрики віддає у форматі Prometheus. |
| **`jaeger`** | UI `:16686` | Зберігання та візуалізація розподілених трейсів із повним деревом викликів (`HTTP -> gRPC -> PostgreSQL`). |
| **`prometheus`** | UI `:9090` | Періодичний збір (scrape) метрик з `otel-collector:8889` і збереження часових рядів (TSDB). |
| **`grafana`** | UI `:3000` | Візуалізація системних і бізнес-метрик на автоматично розгорнутому дашборді *Expense and User Microservices Observability* (`admin` / `admin`). |

## Телеметрія, трейси та логи

### Розподілене трасування (Distributed Tracing)
- В обох сервісах ініціалізовано `TracerProvider` із відправкою спанів по `OTLPSpanExporter` (`http://otel-collector:4317`).
- Автоінструментатори (`FlaskInstrumentor`, `SQLAlchemyInstrumentor`, `GrpcInstrumentorClient`, `GrpcInstrumentorServer`) автоматично формують ієрархію спанів та прокидають заголовки W3C Trace Context через `gRPC Metadata` навіть за наявності кастомних перехоплювачів (`AuthClientInterceptor`, `RBACServerInterceptor`).

### Кастомні метрики (Prometheus / OpenTelemetry Metrics)
У модулі `expense_service/app/metrics.py` реалізовано 4 прикладні та технічні метрики:

| Назва метрики | Тип | Мітки (Labels) | Опис |
|---------------|-----|----------------|------|
| `expenses_created_total` | `Counter` | `category_name` | Загальна кількість створених записів витрат за категоріями. |
| `expense_amount_distribution` | `Histogram` | `category_name` | Розподіл сум створених витрат у гривнях (`UAH`) для обчислення перцентилів (`p50`, `p95`). |
| `grpc_auth_checks_total` | `Counter` | `status` | Кількість міжсервісних перевірок користувачів через `ValidateUser` (`success` / `error_*`). |
| `grpc_auth_duration_seconds` | `Histogram` | `status` | Час виконання gRPC-виклику `ValidateUser` у секундах. |

### Кореляційне JSON-логування
- Через `LoggingInstrumentor` та `python-json-logger` усі логи мікросервісів форматуються у JSON із полями `timestamp`, `level`, `service`, `name`, `message`, `trace_id` та `span_id`.
- За значенням `trace_id` у логах можна миттєво знайти відповідний наскрізний запит у Jaeger UI та відстежити його проходження крізь обидва мікросервіси.

| Метод RPC | Обов'язкові / опціональні параметри | Доступ та опис |
|-----------|-------------------------------------|----------------|
| `get_categories` | `user_id` *(опц.)* | Авторизований користувач — список доступних категорій |
| `create_category` | `name`, `is_global` *(опц.)* | `user` (персональна) / `admin` (глобальна та персональна) |
| `get_records` | `user_id`, `category_id` *(опц.)* | Фільтрація витрат з урахуванням ролі (`user` бачить лише свої) |
| `create_record` | `category_id`, `amount`, `user_id` *(опц.)* | `user`, `admin` — створення витрати із gRPC-валідацією `user_id` |
| `delete_record` | `record_id` | `user` (лише свою), `admin` (будь-яку) |

## Технології та структура репозиторію
- **Стек:** Python 3.12, Flask 3.1, gRPC (`grpcio`, `protobuf`), JSON-RPC 2.0, SQLAlchemy 2.0, PostgreSQL 16, OpenTelemetry SDK (`api`, `sdk`, `exporter-otlp`, `instrumentation-*`), `python-json-logger`, OpenTelemetry Collector, Jaeger, Prometheus, Grafana, Docker Compose.

### Структура репозиторію
* Директорія `monitoring/`: 
    - `otel-collector-config.yaml` - конфігурація пайплайнів `traces` та `metrics` в OpenTelemetry Collector
    - `prometheus.yml` - налаштування збору метрик із `otel-collector:8889`
    - `grafana/provisioning/` - автоконфігурація джерела даних Prometheus та провайдера дашбордів
    - `grafana/dashboards/expense_dashboard.json` - експортований JSON-дашборд для Grafana Provisioning
- `user_service/app/telemetry.py`, `expense_service/app/telemetry.py` -  ініціалізація OpenTelemetry SDK та JSON-форматера логів
- `expense_service/app/metrics.py` - опис кастомних бізнес- і gRPC-метрик
- `bruno_collection/` - колекція запитів для генерації трафіку та перевірки API

## Запуск та перевірка

### Клонування та запуск усього стеку
```bash
git clone https://github.com/MilanaPopovych/ServerSideDevelopment_labs.git
cd ServerSideDevelopment_labs
git checkout lab6
cp .env.example .env
docker compose up --build -d
```

## Результати верифікації

1. Наскрізне трасування запиту `POST /record` у Jaeger UI:

<img width="900" height=auto alt="jaeger_post_record" src="https://github.com/user-attachments/assets/84046b88-60c6-42fa-b167-54c10ec3810d" />

2. Кореляційні JSON-логи мікросервісів із однаковим trace_id: 

<img width="750" height=auto alt="corellational_logs" src="https://github.com/user-attachments/assets/8866d9ab-e1cc-41fa-8fb2-deb8c212c8f3" />

3. Дашборд метрик у Grafana UI (Provisioned)

<img width="800" height=auto alt="grafana_dashboard" src="https://github.com/user-attachments/assets/d4b8c2af-63ff-4a80-8909-7211f15b4571" />

<img width="800" height=auto alt="grafana_provisioned_dashboard" src="https://github.com/user-attachments/assets/dbd6c217-5671-4205-81c0-d2f8b1ccaf70" />

4. Стан збору метрик (Targets) у Prometheus UI

<img width="750" height=auto alt="prometheus_otel_collector_up" src="https://github.com/user-attachments/assets/9462e73a-2555-4b32-bfe4-35c40085cdcc" />
