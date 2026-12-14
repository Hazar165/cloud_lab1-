# Черга недоставлених повідомлень (бонус 5)

## Налаштування

У Service Bus кожна черга має вбудовану підчергу недоставлених `measurements/$DeadLetterQueue`; окремий ресурс створювати не треба. Terraform (`terraform/servicebus.tf`) задає правила, за якими повідомлення туди потрапляє:

| Параметр | Значення | Наслідок |
|---|---|---|
| `max_delivery_count` | 3 | після 3-ї невдалої доставки — у DLQ з причиною `MaxDeliveryCountExceeded` |
| `lock_duration` | `PT1M` | скільки повідомлення заблоковане за обробником (аналог visibility timeout) |
| `default_message_ttl` | `P1D` | повідомлення живе в черзі не довше доби |
| `dead_lettering_on_message_expiration` | `true` | прострочене повідомлення йде в DLQ (`TTLExpiredException`), а не зникає |

Невдача доставки — це будь-який виняток у `process_measurement`: host Functions відпускає блокування (`abandon`), лічильник `delivery_count` росте, повідомлення стає доступним знову. Повідомлення в DLQ не видаляються автоматично і не обробляються функцією: їх розбирає людина.

## Демонстрація

1. Запустити емулятор (нормальний потік).
2. Надіслати повідомлення, яке проходить перевірку схеми в приймачі, але не може бути оброблене — невідома одиниця температури `parsecs`:

   ```bash
   source scripts/env.sh
   scripts/send_poison.sh
   # HTTP/1.1 202 Accepted
   # {"message_id": "9d1c...", "status": "queued"}
   ```

   Приймач відповідає `202`: він перевіряє лише, що `unit` — рядок. Що температура в парсеках не має сенсу, знає тільки обробник.

3. У журналі функції — три спроби:

   ```kusto
   traces
   | where message has "cannot process"
   | project timestamp, message
   | order by timestamp asc
   ```

   ```text
   cannot process event=9d1c... sensor=temp-01 delivery=1: temperature: невідома одиниця 'parsecs'
   cannot process event=9d1c... sensor=temp-01 delivery=2: temperature: невідома одиниця 'parsecs'
   cannot process event=9d1c... sensor=temp-01 delivery=3: temperature: невідома одиниця 'parsecs'
   ```

4. Повідомлення в DLQ, а основна черга порожніє — обробка решти не зупинилась:

   ```bash
   az servicebus queue show -g lab3-rg --namespace-name "$(terraform -chdir=terraform output -raw servicebus_namespace)" \
     -n measurements --query "countDetails.{active:activeMessageCount, deadLetter:deadLetterMessageCount}"
   # { "active": 0, "deadLetter": 1 }
   ```

   ```bash
   pip install -r scripts/requirements.txt
   export SERVICEBUS_CONNECTION="$(az servicebus queue authorization-rule keys list -g lab3-rg \
     --namespace-name "$(terraform -chdir=terraform output -raw servicebus_namespace)" \
     --queue-name measurements --name functions --query primaryConnectionString -o tsv)"
   python scripts/dlq.py peek
   ```

   ```json
   {
     "delivery_count": 3,
     "dead_letter_reason": "MaxDeliveryCountExceeded",
     "dead_letter_error_description": "Message could not be consumed after 3 delivery attempts.",
     "body": {"event_id": "9d1c...", "measurement": {"sensor_id": "temp-01", "unit": "parsecs", "...": "..."}}
   }
   ```

   Тим часом `GET /sensors/temp-01/history?limit=5` показує нові вимірювання — потік іде далі.

Те саме відбувається зі знімком камери, якого немає в сховищі, і з повідомленням, покладеним у чергу в обхід приймача з невалідним JSON.

## Хто і як розбирає DLQ

DLQ — це не смітник, а список інцидентів. Повідомлення в ній означає або дефект датчика, або дефект обробника.

- **Хто:** черговий інженер команди, яка відповідає за конвеєр. Сигнал — алерт Azure Monitor на метрику `DeadletteredMessages` черги > 0 (у цій роботі не налаштований, щоб не плодити ресурси; додається одним `azurerm_monitor_metric_alert`).
- **Як:**
  1. `python scripts/dlq.py peek` — подивитися причину (`dead_letter_reason`, опис) і тіло.
  2. Класифікувати:
     - *дефект датчика* (невідома одиниця, неможливе значення) — повідомити власника датчика, повідомлення видалити: `python scripts/dlq.py purge <event_id>`;
     - *дефект обробника* (новий валідний формат, якого код ще не знає) — виправити функцію, розгорнути і повернути повідомлення в основну чергу: `python scripts/dlq.py resubmit <event_id>` (скрипт дозволяє виправити одиницю перед поверненням);
     - *тимчасовий збій* (база була недоступна довше трьох спроб, прострочення) — просто повернути в чергу.
  3. Повернення безпечне: `event_id` у конверті зберігається, тож якщо частина даних уже записана, ідемпотентний обробник не створить дубля.
- **Чого не робити:** автоматично і безумовно повертати все з DLQ в основну чергу — отруйне повідомлення крутиться по колу і з'їдає ресурси.
