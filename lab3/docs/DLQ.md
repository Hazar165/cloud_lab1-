# Черга недоставлених повідомлень (бонус 5)

## Налаштування

`terraform/sqs.tf`:

| Ресурс / параметр | Значення | Наслідок |
|---|---|---|
| `aws_sqs_queue.dlq` | `lab3-measurements-dlq`, зберігання 14 днів | окрема черга для недоставлених |
| `redrive_policy.maxReceiveCount` | 3 | після 3-го невдалого отримання SQS переносить повідомлення в DLQ |
| `visibility_timeout_seconds` | 30 | скільки повідомлення невидиме після отримання; мусить бути ≥ тайм-ауту функції (10 с) |
| `message_retention_seconds` | 86 400 | основна черга тримає повідомлення не довше доби |
| `aws_sqs_queue_redrive_allow_policy` | `byQueue` | DLQ приймає повідомлення лише з `lab3-measurements` |
| `function_response_types` | `ReportBatchItemFailures` | у DLQ потрапляє лише погане повідомлення, а не весь пакет |

Невдача — будь-який виняток під час обробки повідомлення в `process.handler`: функція повертає його `messageId` у `batchItemFailures`, Lambda не видаляє його з черги, і через 30 с SQS віддає його знову. Повідомлення в DLQ функція не обробляє: їх розбирає людина.

## Демонстрація

1. Запустити емулятор (нормальний потік).
2. Надіслати повідомлення, яке проходить перевірку схеми в приймачі, але не може бути оброблене: невідома одиниця температури `parsecs`.

   ```bash
   source scripts/env.sh
   scripts/send_poison.sh
   # HTTP/2 202
   # {"message_id": "0f915cb0-67b4-484b-8548-170ca41bb123", "status": "queued"}
   ```

   Приймач відповідає `202`: він перевіряє лише, що `unit` — рядок. Що температура в парсеках не має сенсу, знає тільки обробник.

3. У журналі функції — три спроби з інтервалом ~30–40 с (visibility timeout + очікування нового пакета):

   ```bash
   aws logs tail /aws/lambda/lab3-process --since 5m --filter-pattern '"cannot process"'
   ```

   ```text
   2026-12-14T18:37:46 [ERROR] cannot process sqs_id=f4ec08b9-3348-402a-955c-6875eddfa9c2 attempt=1: temperature: невідома одиниця 'parsecs'
   2026-12-14T18:38:27 [ERROR] cannot process sqs_id=f4ec08b9-3348-402a-955c-6875eddfa9c2 attempt=2: temperature: невідома одиниця 'parsecs'
   2026-12-14T18:38:55 [ERROR] cannot process sqs_id=f4ec08b9-3348-402a-955c-6875eddfa9c2 attempt=3: temperature: невідома одиниця 'parsecs'
   ```

4. Повідомлення в DLQ, а основна черга порожніє — обробка решти не зупинилась:

   ```bash
   aws sqs get-queue-attributes --queue-url "$DLQ_URL" --attribute-names ApproximateNumberOfMessages
   aws sqs get-queue-attributes --queue-url "$QUEUE_URL" --attribute-names ApproximateNumberOfMessages
   ```

   ```bash
   pip install -r scripts/requirements.txt
   python scripts/dlq.py peek
   ```

   ```text
   DLQ messages: 1
   {
     "sqs_message_id": "f4ec08b9-3348-402a-955c-6875eddfa9c2",
     "receive_count": "14",
     "body": {
       "event_id": "0f915cb0-67b4-484b-8548-170ca41bb123",
       "received_at": "2026-12-14T18:37:30.746Z",
       "measurement": {"sensor_id": "temp-01", "sensor_type": "temperature", "value": 21.5, "unit": "parsecs", ...}
     }
   }
   ```

   `receive_count` у DLQ продовжує рахувати від основної черги і росте з кожним переглядом: перегляд у SQS — це теж отримання повідомлення.

   Тим часом `GET /sensors/temp-01/history?limit=5` показує нові вимірювання — потік іде далі.

Так само в DLQ потрапляють знімок камери, якого немає в S3, і повідомлення з невалідним JSON, покладене в чергу в обхід приймача.

Сирий запис «отруйного» повідомлення є в DynamoDB: обробник пише сирі дані до змістовної обробки. Так і задумано — це первинні дані в тому вигляді, як вони прийшли.

## Хто і як розбирає DLQ

DLQ — це не смітник, а список інцидентів: повідомлення в ній означає або дефект датчика, або дефект обробника.

- **Хто:** черговий інженер команди, що відповідає за конвеєр. Сигнал — CloudWatch-алерт на метрику `ApproximateNumberOfMessagesVisible` черги `lab3-measurements-dlq` > 0 (у цій роботі не налаштований; додається одним `aws_cloudwatch_metric_alarm` із SNS-сповіщенням).
- **Як:**
  1. `python scripts/dlq.py peek` — подивитися тіло й кількість спроб; причину знайти в журналі `lab3-process` за `event_id`.
  2. Класифікувати:
     - *дефект датчика* (невідома одиниця, неможливе значення) — повідомити власника датчика і видалити повідомлення: `python scripts/dlq.py purge <event_id>`;
     - *дефект обробника* (новий валідний формат, якого код ще не знає) — виправити функцію, розгорнути і повернути повідомлення: `python scripts/dlq.py resubmit <event_id>` (скрипт дозволяє виправити одиницю перед поверненням);
     - *тимчасовий збій* (база була недоступна довше трьох спроб) — повернути все: `python scripts/dlq.py redrive-all`, що запускає вбудований у SQS redrive (`StartMessageMoveTask`).
  3. Повернення безпечне: `event_id` у конверті зберігається, і ідемпотентний обробник не створить дубля, якщо частина даних уже записана.
- **Чого не робити:** автоматично повертати все з DLQ в основну чергу — отруйне повідомлення крутитиметься по колу.
