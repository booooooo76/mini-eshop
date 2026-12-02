# Метрики CloudWatch, Alarm і графіки (LocalStack)

Три екземпляри відгуків зі стеку [`loadbalancing`](../README.md) самі публікують свої метрики в Amazon CloudWatch, який емулює LocalStack. Два CloudWatch Alarm стежать за часткою помилок і часом відповіді й надсилають сповіщення в SNS, а з SNS вони потрапляють у чергу SQS, звідки їх можна прочитати. Скрипти в цій папці читають метрики через `GetMetricStatistics` і `GetMetricData`, рахують показники, генерують контрольоване навантаження зі збоями й малюють графіки.

## Як це працює

```mermaid
flowchart LR
    subgraph inst["app1 / app2 / app3"]
        mw["server.py: кожен запит → record(status, ms)"]
        pub["MetricsPublisher<br/>раз на 10 с: PutMetricData"]
        mw --> pub
    end
    subgraph ls["LocalStack :4567"]
        cw[("CloudWatch<br/>MiniEshop/Reviews")]
        al1["Alarm reviews-high-error-rate<br/>ErrorRate avg > 5%"]
        al2["Alarm reviews-high-latency<br/>Latency avg > 200 ms"]
        sns["SNS reviews-alarms"]
        sqs[("SQS reviews-alarms-inbox")]
    end
    pub -->|"PutMetricData"| cw
    cw --> al1
    cw --> al2
    al1 -->|"ALARM / OK"| sns
    al2 -->|"ALARM / OK"| sns
    sns --> sqs
    scripts["stats.py, plot.py, alarms.py<br/>(AWS CLI)"] -->|"GetMetricStatistics<br/>GetMetricData"| cw
```

- **Збір.** Кожен екземпляр рахує в пам'яті запити, помилки 5xx, помилки 4xx і час обробки. Раз на 10 с він надсилає підсумок одним викликом `PutMetricData` і обнуляє лічильники (`app/metrics.py`). Ендпоінти `/health`, `/whoami` і `/chaos` не рахуються.
- **Простір імен** `MiniEshop/Reviews`, кожна метрика публікується двічі:
  - з виміром `Service=reviews` — загальне по сервісу;
  - з виміром `Instance=app1|app2|app3` — окремо по кожному екземпляру.

| Метрика | Одиниця | Що це |
|---|---|---|
| `Requests` | Count | скільки запитів оброблено за 10 с |
| `Errors` | Count | скільки з них завершились 5xx |
| `ClientErrors` | Count | скільки 4xx (помилки клієнта, на Alarm не впливають) |
| `ErrorRate` | Percent | `100 × Errors / Requests` за ці 10 с (лише якщо були запити) |
| `Latency` | Milliseconds | час обробки; публікується як `StatisticValues` (SampleCount, Sum, Minimum, Maximum), тож CloudWatch рахує з нього Average, Maximum, SampleCount |

- **Збої для перевірки Alarm:** `POST /chaos {"failRate": 0.2, "delayMs": 300}` на екземпляр (порти 8091–8093). Тут `failRate` — частка запитів, на які екземпляр відповідає 500, а `delayMs` — штучна затримка кожного запиту. Через nginx `/chaos` закрито (403). `cloudwatch/chaos.sh 0.2 0` вмикає це на всіх трьох екземплярах, `chaos.sh 0 0` вимикає.

## Запуск

```bash
cd loadbalancing
docker compose up -d --build              # LocalStack (dynamodb, cloudwatch, sns, sqs) на :4567, app1–3, nginx
bash cloudwatch/setup-alarms.sh           # SNS-тема, SQS-черга, 2 Alarm (можна запускати повторно)
bash cloudwatch/scenario.sh               # ~8 хв контрольованого навантаження по фазах
python cloudwatch/plot.py                 # cloudwatch/out/metrics.png + таблиця по фазах
python cloudwatch/stats.py --minutes 10   # запити, req/s, частка помилок, середній час по хвилинах
python cloudwatch/alarms.py               # стан Alarm, історія переходів, сповіщення з SQS
```

Скриптам потрібні AWS CLI і Python з matplotlib. AWS CLI ходить у LocalStack через `AWS_ENDPOINT_URL=http://localhost:4567` (скрипти виставляють його самі, ключі фіктивні `test`/`test`).

Вручну:

```bash
export AWS_ENDPOINT_URL=http://localhost:4567 AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1
aws cloudwatch list-metrics --namespace MiniEshop/Reviews
aws cloudwatch get-metric-statistics --namespace MiniEshop/Reviews --metric-name Requests \
  --dimensions Name=Service,Value=reviews --start-time 2026-12-02T11:00:00Z --end-time 2026-12-02T12:00:00Z \
  --period 60 --statistics Sum
aws cloudwatch describe-alarms --alarm-name-prefix reviews-
```

## Сценарій навантаження (`scenario.sh`)

Генератор `traffic.py --rps` тримає заданий темп. Запускається він у мережі compose, на nginx, щоб на Windows не закінчувались локальні порти.

| Фаза | Темп | Збій | Тривалість |
|---|---|---|---|
| normal | 30 запитів/с | — | 90 с |
| high load | 120 запитів/с | — | 90 с |
| errors 20% | 30 запитів/с | `failRate 0.2` | 90 с |
| recovery | 30 запитів/с | — | 60 с |
| delay 300ms | 30 запитів/с | `delayMs 300` | 90 с |
| recovery 2 | 30 запитів/с | — | 60 с |

Межі фаз пишуться в `cloudwatch/out/phases.json`, з них `plot.py` підписує графік і рахує таблицю. `SCALE=2 bash cloudwatch/scenario.sh` подвоює тривалість кожної фази.

Результат прогону 2026-12-02 (з CloudWatch, 10-секундні точки всередині фази):

```text
phase          requests   req/s  errors  error %  avg ms  max ms
normal             2526    27.8       0      0.0     5.9    27.0
high load         10141   110.2       0      0.0     4.5    19.7
errors 20%         2669    29.3     561     21.0     4.7    13.1
recovery           1800    29.0       0      0.0     5.9    14.7
delay 300ms        2653    28.8       0      0.0   305.9   314.9
recovery 2         1764    28.5       0      0.0    13.8   308.5
reviews-high-error-rate: ALARM 13:31:20 - 13:33:00
reviews-high-latency: ALARM 13:34:01 - 13:35:41
```

- Помилки ввімкнено о 13:30:51 → Alarm у `ALARM` о 13:31:20 (через 29 с), вимкнено о 13:32:22 → `OK` о 13:33:00.
- Затримку ввімкнено о 13:33:24 → `ALARM` о 13:34:01 (через 37 с), вимкнено о 13:34:56 → `OK` о 13:35:41.
- Кожен перехід надіслано в SNS і отримано в SQS.
- Під навантаженням 120 запитів/с ані помилок, ані зростання затримки немає. На межах фаз число запитів у таблиці менше, ніж надіслав генератор, на один 10-секундний інтервал.

## Особливості LocalStack 4.14 (Community), знайдені під час роботи

- **Виміри збігаються частково.** Запит з `Service=reviews` повертає і метрики з набором `Service + Instance`, тож суми подвоювались (600 замість 300). У справжньому CloudWatch потрібен точний збіг. Тому набори вимірів не перетинаються: `Service` окремо, `Instance` окремо.
- **Метрикова математика не працює.** `GetMetricData` з `Expression` дає `InternalError`, а Alarm з виразом назавжди лишається в `INSUFFICIENT_DATA`. Тому частку помилок рахує сам екземпляр і публікує як метрику `ErrorRate`. Для звітів скрипти рахують її ще й із сум `Errors / Requests`.
- **Час в історії Alarm зсунутий.** У `describe-alarm-history` поле `Timestamp` містить час попереднього переходу. Справжній час лежить у `HistoryData.newState.stateReasonData.queryDate` і збігається з `StateChangeTime` у сповіщенні SNS. `alarms.py` і `plot.py` беруть саме його.
- **Alarm оцінюється періодично, а не миттєво.** Від початку проблеми до `ALARM` минає ~30–40 с: 10 с на публікацію метрики, 2 періоди по 10 с і крок перевірки.
- `GetMetricStatistics` із `--end-time`, що дорівнює «зараз», може повернути порожньо: беріть кінець вікна з запасом у майбутнє.
- `ErrorRate` сервісу — це середнє з часток трьох екземплярів. Воно дорівнює загальній частці, бо nginx ділить запити порівну.
