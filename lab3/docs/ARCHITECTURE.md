# Архітектура

```mermaid
flowchart LR
  subgraph local[Локально / Docker]
    E[Емулятор]
  end
  subgraph azure[Azure, група lab3-rg, Sweden Central]
    subgraph fa[Function App, Flex Consumption]
      I[ingest<br/>HTTP POST /measurements]
      P[process_measurement<br/>Service Bus trigger]
      H[history<br/>HTTP GET /sensors/id/history]
      S[create_upload_url<br/>HTTP POST /uploads]
    end
    Q[(Service Bus Basic<br/>queue: measurements)]
    D[(DLQ)]
    PG[(PostgreSQL Flexible<br/>B1ms, БД telemetry)]
    C[(Cosmos DB serverless<br/>raw_measurements, /sensor_id)]
    B[(Storage account<br/>camera-images)]
    AI[Application Insights<br/>+ Log Analytics]
  end
  E -->|x-api-key| I --> Q --> P
  Q -.->|max_delivery_count = 3| D
  P --> PG
  P --> C
  P -.->|HEAD blob| B
  E -->|x-api-key| S
  E -->|PUT за SAS| B
  H --> PG
  H --> C
  H -.->|SAS на читання| B
  fa -.-> AI
```

## Компоненти

| Компонент | Ресурс Terraform | Призначення |
|---|---|---|
| Емулятор | — (`emulator/`) | Генерує вимірювання 4 датчиків, надсилає їх HTTP-запитами. Єдиний не-serverless компонент. |
| `ingest` | `azurerm_function_app_flex_consumption.main` | Перевіряє `x-api-key` і схему, присвоює `event_id`, кладе повідомлення в чергу через output binding, відповідає `202`. Не звертається до бази. |
| Черга `measurements` | `azurerm_servicebus_queue.measurements` | Буфер між прийманням і обробкою: згладжує піки, переживає падіння бази, дає повторні спроби. |
| DLQ | вбудована підчерга `$DeadLetterQueue` | Повідомлення, які не вдалося обробити за 3 спроби або які прострочились (TTL 1 доба). |
| `process_measurement` | та сама Function App | Диспетчер: розгалужує обробку за `sensor_type`, пише сирий документ у Cosmos DB і оброблений рядок у PostgreSQL. Ідемпотентна. |
| PostgreSQL | `azurerm_postgresql_flexible_server.main` | Оброблені вимірювання, запити історії за датчиком і часом. |
| Cosmos DB | `azurerm_cosmosdb_account.main` | Сирі вимірювання, ключ розділу `/sensor_id` (бонус 6). |
| `history` | та сама Function App | `GET /sensors/{id}/history` з PostgreSQL (`source=sql`) або Cosmos DB (`source=cosmos`). |
| `create_upload_url` | та сама Function App | Видає SAS URL на запис одного blob (бонус 7). |
| Blob Storage | `azurerm_storage_account.main` | Контейнер `function-deployments` — пакет коду функцій; `camera-images` — знімки камер. |
| Application Insights | `azurerm_application_insights.main` | Журнали і метрики функцій, Live metrics під час демонстрації. |

## Чому так

- **Flex Consumption**, а не класичний Consumption: класичний Linux Consumption для нових застосунків Microsoft більше не розвиває; Flex — актуальний serverless-план (масштабування від нуля, оплата за виконання і GB-s, стеля `maximum_instance_count`).
- **Service Bus Basic**, а не Event Hubs: тут потрібні семантика черги (блокування, повтори, DLQ на кожне повідомлення), а не журнал подій з розділами і зсувами. Event Hubs доречний для мільйонів подій на секунду; на 40 повідомленнях на секунду він дорожчий і складніший. Тем Basic не має — тому обрано одну функцію-диспетчер (див. [PROCESSING.md](PROCESSING.md)).
- **Окремий стан Terraform і група ресурсів** `lab3-rg`: лабораторні 1–2 і 3 створюються і видаляються незалежно, `terraform destroy` тут не зачіпає API з лабораторної 2.
- **Секрети** (ключ API, пароль бази, ключі Service Bus, Cosmos DB, Storage) генерує або читає Terraform і передає функціям як app settings. У репозиторії їх немає; `terraform.tfvars` і стан — у `.gitignore`.
