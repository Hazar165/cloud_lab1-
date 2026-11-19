# Навантажувальний тест

Сценарій `script.js` для k6. Профіль «мало записів, багато читань»: у кожній ітерації один `POST /api/notes` і дев’ять читань (список, нотатка за id, автор).

## Встановлення

macOS:

```bash
brew install k6
```

## Запуск

Локально (після `docker compose -f docker_compose.yaml up --build`):

```bash
k6 run loadtest/script.js
```

Проти Azure (пароль той самий, що в `terraform.tfvars`):

```bash
k6 run \
  -e BASE_URL=http://$(terraform -chdir=terraform output -raw public_ip) \
  -e API_USERNAME=lab1 \
  -e API_PASSWORD="$API_PASSWORD" \
  -e VUS=30 \
  --summary-export loadtest/last-summary.json \
  loadtest/script.js
```

`VUS` — цільова кількість віртуальних користувачів на сталій фазі. Якщо екземпляри не додаються, підніміть до 40–50. Якщо одразу багато 5xx, зменшіть до 20.

Фази зафіксовані в скрипті: 2.5 хв наростання, 5 хв стале навантаження, 2 хв спад. Разом близько 10 хвилин.

Після тесту перевірте, що кількість реплік Container App повернулася до 1 (удень зачекайте cooldown ~5 хвилин).
