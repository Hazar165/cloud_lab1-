# Архітектура

```mermaid
flowchart LR
  subgraph local[Локально / Docker]
    E[Емулятор]
  end
  subgraph aws[AWS, eu-north-1]
    G[API Gateway HTTP API<br/>throttling 200 rps]
    I[Lambda ingest]
    S[Lambda uploads]
    Q[(SQS lab3-measurements)]
    D[(SQS DLQ)]
    subgraph vpc[VPC 10.30.0.0/16]
      P[Lambda process]
      H[Lambda history]
      PG[(RDS PostgreSQL 16<br/>db.t4g.micro)]
    end
    DY[(DynamoDB<br/>sensor_id + measured_at)]
    B[(S3 camera-images)]
    CW[CloudWatch Logs]
    BU[AWS Budgets]
  end
  E -->|x-api-key| G
  G --> I --> Q
  Q -->|event source mapping| P
  Q -.->|maxReceiveCount = 3| D
  P --> PG
  P -->|gateway endpoint| DY
  P -.->|gateway endpoint| B
  G --> H
  H --> PG
  H --> DY
  G --> S
  E -->|PUT presigned| B
```

## Компоненти

| Компонент | Ресурс Terraform | Призначення |
|---|---|---|
| Емулятор | — (`emulator/`) | Генерує вимірювання 4 датчиків і надсилає їх HTTP-запитами. Єдиний не-serverless компонент. |
| API Gateway | `aws_apigatewayv2_api.main` | Публічна HTTPS-адреса, маршрутизація на функції, обмеження частоти запитів, журнал доступу. |
| `ingest` | `aws_lambda_function.fn["ingest"]` | Перевіряє ключ і схему, присвоює `event_id`, кладе повідомлення в SQS, відповідає `202`. До бази не звертається. Працює поза VPC. |
| Черга | `aws_sqs_queue.measurements` | Буфер між прийманням і обробкою: згладжує піки, переживає збої бази, повторює доставку. |
| DLQ | `aws_sqs_queue.dlq` | Повідомлення, які не вдалося обробити за 3 спроби. Зберігаються 14 днів. |
| `process` | `aws_lambda_function.fn["process"]` + `aws_lambda_event_source_mapping.process` | Диспетчер за `sensor_type`. Отримує пакети до 10 повідомлень, пише сирий запис у DynamoDB і оброблений — у PostgreSQL. Ідемпотентний. |
| RDS PostgreSQL | `aws_db_instance.main` | Оброблені вимірювання, запити історії. Доступна лише з функцій у VPC (і, за бажанням, з IP адміністратора). |
| DynamoDB | `aws_dynamodb_table.raw` | Сирі вимірювання, ключ розділу `sensor_id`, ключ сортування `measured_at` (бонус 6). |
| `history` | `aws_lambda_function.fn["history"]` | `GET /sensors/{id}/history` з RDS (`source=sql`) або DynamoDB (`source=dynamodb`). |
| `uploads` | `aws_lambda_function.fn["uploads"]` | Видає presigned URL на запис одного об'єкта в S3 (бонус 7). |
| S3 | `aws_s3_bucket.images` | Приватний бакет для знімків камер, видалення через 30 днів. |
| VPC endpoints | `aws_vpc_endpoint.s3`, `.dynamodb` | Дають функціям у VPC доступ до S3 і DynamoDB без NAT Gateway. Безкоштовні. |
| CloudWatch Logs | `aws_cloudwatch_log_group.*` | Журнали функцій і API Gateway, зберігаються 7 днів. |
| Budgets | `aws_budgets_budget.monthly` | Сповіщення на пошту при 50 % фактичних і 100 % прогнозованих витрат від ліміту. |

## Чому так

- **API Gateway + мінімальна Lambda-приймач**, а не пряма інтеграція API Gateway → SQS. Пряма інтеграція не вміє перевіряти поля JSON і повертати `400` з описом помилки, а завдання цього вимагає.
- **SQS Standard**, а не SNS або Kinesis. Потрібна черга з повторами і DLQ для кожного повідомлення, а не журнал подій. Kinesis доречний для впорядкованих потоків на тисячі подій за секунду; на 40 повідомленнях за секунду він дорожчий і складніший.
- **Обробник і `history` у VPC**, щоб база не мала відкритого в інтернет порту. До S3 і DynamoDB вони ходять через безкоштовні gateway endpoints, тому NAT Gateway (~$35 на місяць) не потрібен. `ingest` і `uploads` бази не торкаються й працюють поза VPC: так швидший холодний старт.
- **arm64 (Graviton)**: на ~20 % дешевше за x86 за тієї ж продуктивності.
- **Секрети** (ключ API, пароль бази) генерує Terraform (`random_password`) і передає функціям як змінні середовища. У репозиторії їх немає: `terraform.tfvars` і стан — у `.gitignore`. Строгіший варіант — SSM Parameter Store або Secrets Manager, але функціям у VPC тоді потрібен interface endpoint або NAT.
- **Найменші права.** Кожна функція має свою IAM-роль: `ingest` може лише `sqs:SendMessage` у свою чергу, `uploads` — лише `s3:PutObject` у `camera/*` тощо.
