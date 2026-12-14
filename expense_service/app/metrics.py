from opentelemetry import metrics

meter = metrics.get_meter("expense-service.metrics")

# Counter: загальна кількість створених записів витрат
expenses_created_counter = meter.create_counter(
    name="expenses_created_total",
    description="Total number of expense records created",
    unit="1",
)

# Histogram: розподіл сум витрат
expense_amount_histogram = meter.create_histogram(
    name="expense_amount_distribution",
    description="Distribution of created expense amounts",
    unit="UAH",
)

# Counter: кількість перевірок користувачів через gRPC
grpc_auth_checks_counter = meter.create_counter(
    name="grpc_auth_checks_total",
    description="Total number of user validation calls via gRPC",
    unit="1",
)

# Histogram: тривалість gRPC-виклику ValidateUser
grpc_auth_duration_histogram = meter.create_histogram(
    name="grpc_auth_duration_seconds",
    description="Duration of ValidateUser gRPC calls in seconds",
    unit="s",
)